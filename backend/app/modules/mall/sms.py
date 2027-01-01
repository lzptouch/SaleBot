"""阶段 6 短信：阿里云/腾讯云/mock 适配、验证码限频/一次性/过期与发送日志。

设计：
- 验证码只存 Redis，值为 `sha256(purpose:mobile:code)`，TTL 到期自动失效；校验成功即删除（一次性）；
- mock 通道显式选择，非生产环境返回 debug_code 便于联调/测试；生产环境不返回验证码；
- 同手机号冷却 + 每日上限 + 最多 5 次校验失败；未配置真实凭据时明确报错，不静默假成功。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import urllib.parse
import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select

from app.modules.mall import settings as mall_settings
from app.modules.mall.models import MallSmsLog
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client

# reset_password 用于账号找回（只发绑定手机号），其余用途保持商城/登录原契约。
PURPOSES = {"login", "register", "pay_password", "withdraw", "bind", "notify", "reset_password"}
MAX_VERIFY_ATTEMPTS = 5
_cooldown_key = "mall:sms:cooldown:{mobile}"
_daily_key = "mall:sms:daily:{mobile}:{date}"
_code_key = "mall:sms:code:{purpose}:{mobile}"
_try_key = "mall:sms:try:{purpose}:{mobile}"


def _code_digest(purpose: str, mobile: str, code: str) -> str:
    return hashlib.sha256(f"{purpose}:{mobile}:{code}".encode()).hexdigest()


def _cache_key(template: str, purpose: str, mobile: str) -> str:
    if template:
        return template.format(purpose=purpose, mobile=mobile)
    return _code_key.format(purpose=purpose, mobile=mobile)


async def _cfg() -> dict[str, Any]:
    return (await mall_settings.get_group_settings("sms"))["values"]


def _percent_encode(value: str) -> str:
    return urllib.parse.quote(str(value), safe="~")


async def _send_aliyun(cfg: dict[str, Any], mobile: str, template_code: str, params: dict[str, Any]) -> dict[str, Any]:
    import httpx

    access_id = str(cfg.get("sms.access_key_id") or "")
    access_secret = str(cfg.get("sms.access_key_secret") or "")
    sign_name = str(cfg.get("sms.sign_name") or "")
    if not access_id or not access_secret or not sign_name or not template_code:
        raise DomainError("MALL_SMS_NOT_CONFIGURED", "阿里云短信未配置 AccessKey/签名/模板", 503)
    endpoint = str(cfg.get("sms.endpoint") or "https://dysmsapi.aliyuncs.com/")
    query: dict[str, str] = {
        "AccessKeyId": access_id,
        "Action": "SendSms",
        "Format": "JSON",
        "PhoneNumbers": mobile,
        "RegionId": str(cfg.get("sms.region") or "cn-hangzhou"),
        "SignName": sign_name,
        "SignatureMethod": "HMAC-SHA1",
        "SignatureNonce": str(uuid.uuid4()),
        "SignatureVersion": "1.0",
        "TemplateCode": template_code,
        "TemplateParam": json.dumps(params, ensure_ascii=False, separators=(",", ":")),
        "Timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "Version": "2017-05-25",
    }
    canonical = "&".join(f"{_percent_encode(k)}={_percent_encode(v)}" for k, v in sorted(query.items()))
    string_to_sign = "GET&%2F&" + _percent_encode(canonical)
    digest = hmac.new((access_secret + "&").encode(), string_to_sign.encode(), hashlib.sha1).digest()
    query["Signature"] = base64.b64encode(digest).decode()
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(endpoint, params=query)
            data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise DomainError("MALL_SMS_SEND_FAILED", f"阿里云短信请求失败: {str(exc)[:120]}", 502) from None
    if str(data.get("Code")) != "OK":
        raise DomainError("MALL_SMS_SEND_FAILED", f"阿里云短信发送失败: {data.get('Message') or data.get('Code')}", 502)
    return {"provider_msg_id": str(data.get("BizId") or ""), "raw": data}


async def _send_tencent(cfg: dict[str, Any], mobile: str, template_code: str, params: dict[str, Any]) -> dict[str, Any]:
    import httpx

    secret_id = str(cfg.get("sms.access_key_id") or "")
    secret_key = str(cfg.get("sms.access_key_secret") or "")
    sdk_app_id = str(cfg.get("sms.sdk_app_id") or "")
    sign_name = str(cfg.get("sms.sign_name") or "")
    if not secret_id or not secret_key or not sdk_app_id or not sign_name or not template_code:
        raise DomainError("MALL_SMS_NOT_CONFIGURED", "腾讯云短信未配置 SecretId/SecretKey/SdkAppId/签名/模板", 503)
    host = "sms.tencentcloudapi.com"
    endpoint = str(cfg.get("sms.endpoint") or f"https://{host}")
    region = str(cfg.get("sms.region") or "ap-guangzhou")
    timestamp = int(time.time())
    date = datetime.fromtimestamp(timestamp, tz=timezone.utc).strftime("%Y-%m-%d")
    payload = {
        "PhoneNumberSet": [f"+86{mobile}"],
        "SmsSdkAppId": sdk_app_id,
        "SignName": sign_name,
        "TemplateId": template_code,
        "TemplateParamSet": [str(params[k]) for k in sorted(params)],
    }
    body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False)
    content_type = "application/json; charset=utf-8"
    signed_headers = "content-type;host"
    canonical_headers = f"content-type:{content_type}\nhost:{host}\n"
    hashed_payload = hashlib.sha256(body.encode()).hexdigest()
    canonical_request = f"POST\n/\n\n{canonical_headers}\n{signed_headers}\n{hashed_payload}"
    scope = f"{date}/sms/tc3_request"
    string_to_sign = f"TC3-HMAC-SHA256\n{timestamp}\n{scope}\n{hashlib.sha256(canonical_request.encode()).hexdigest()}"

    def _sign(key: bytes, msg: str) -> bytes:
        return hmac.new(key, msg.encode(), hashlib.sha256).digest()

    secret_date = _sign(("TC3" + secret_key).encode(), date)
    secret_service = _sign(secret_date, "sms")
    signing_key = _sign(secret_service, "tc3_request")
    signature = hmac.new(signing_key, string_to_sign.encode(), hashlib.sha256).hexdigest()
    authorization = f"TC3-HMAC-SHA256 Credential={secret_id}/{scope}, SignedHeaders={signed_headers}, Signature={signature}"
    headers = {
        "Authorization": authorization, "Content-Type": content_type, "Host": host,
        "X-TC-Action": "SendSms", "X-TC-Timestamp": str(timestamp), "X-TC-Version": "2021-01-11", "X-TC-Region": region,
    }
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(endpoint, content=body, headers=headers)
            data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise DomainError("MALL_SMS_SEND_FAILED", f"腾讯云短信请求失败: {str(exc)[:120]}", 502) from None
    response = data.get("Response") or {}
    statuses = response.get("SendStatusSet") or []
    if response.get("Error") or not statuses or statuses[0].get("Code") != "Ok":
        message = (response.get("Error") or {}).get("Message") or (statuses[0].get("Message") if statuses else "empty response")
        raise DomainError("MALL_SMS_SEND_FAILED", f"腾讯云短信发送失败: {message}", 502)
    return {"provider_msg_id": str(statuses[0].get("SerialNo") or ""), "raw": response}


async def _dispatch(cfg: dict[str, Any], mobile: str, template_code: str, params: dict[str, Any]) -> dict[str, Any]:
    provider = str(cfg.get("sms.provider") or "mock")
    if provider == "mock":
        return {"provider_msg_id": f"mock-{uuid.uuid4().hex[:16]}", "raw": {"provider": "mock"}}
    if provider == "aliyun":
        return await _send_aliyun(cfg, mobile, template_code, params)
    if provider == "tencent":
        return await _send_tencent(cfg, mobile, template_code, params)
    raise DomainError("MALL_SMS_NOT_CONFIGURED", f"不支持的短信服务商 {provider}", 503)


async def _write_log(**fields: Any) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = MallSmsLog(**fields)
            db.add(row)
            await db.flush()
            return {"id": row.id, "status": row.status, "provider_msg_id": row.provider_msg_id}


async def send_code(account_id: str, purpose: str, mobile: str, *, ip: str = "") -> dict[str, Any]:
    if purpose not in PURPOSES - {"notify"}:
        raise DomainError("VALIDATION_ERROR", "验证码用途不正确", 422)
    mobile = "".join(ch for ch in str(mobile or "") if ch.isdigit())
    if len(mobile) < 6 or len(mobile) > 20:
        raise DomainError("VALIDATION_ERROR", "请输入正确的手机号", 422)
    cfg = await _cfg()
    if not bool(cfg.get("sms.enabled")):
        raise DomainError("MALL_SMS_DISABLED", "短信服务未启用，请在后台短信配置中开启", 409)
    provider = str(cfg.get("sms.provider") or "mock")
    rate = int(cfg.get("sms.rate_limit_seconds") or 60)
    daily_limit = int(cfg.get("sms.daily_limit") or 10)
    ttl = int(cfg.get("sms.code_ttl_seconds") or 300)
    daily = _daily_key.format(mobile=mobile, date=utcnow().strftime("%Y%m%d"))
    try:
        acquired = await redis_client.set(_cooldown_key.format(mobile=mobile), "1", ex=rate, nx=True)
        if not acquired:
            raise DomainError("MALL_SMS_RATE_LIMITED", f"验证码发送过于频繁，请 {rate} 秒后再试", 429)
        used = await redis_client.incr(daily)
        if int(used) == 1:
            await redis_client.expire(daily, 86400)
        if int(used) > daily_limit:
            raise DomainError("MALL_SMS_DAILY_LIMITED", "今日该手机号验证码发送次数已达上限", 429)
    except DomainError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DomainError("MALL_SMS_UNAVAILABLE", f"短信限流服务不可用: {str(exc)[:80]}", 503) from None
    code = f"{secrets.randbelow(1_000_000):06d}"
    template_code = str(cfg.get("sms.template_code") or "")
    param_name = "code"
    params = {param_name: code}
    code_hash = _code_digest(purpose, mobile, code)
    try:
        result = await _dispatch(cfg, mobile, template_code, params)
    except DomainError as exc:
        await redis_client.delete(_cooldown_key.format(mobile=mobile), _code_key.format(purpose=purpose, mobile=mobile))
        await _write_log(mobile=mobile, purpose=purpose, template_code=template_code, provider=provider, status="failed", error=exc.message[:255], code_hash=code_hash, ip=ip[:64], scene="code")
        raise
    await redis_client.set(_cache_key(template_code, purpose, mobile), code_hash, ex=ttl)
    await redis_client.delete(_try_key.format(purpose=purpose, mobile=mobile))
    log = await _write_log(mobile=mobile, purpose=purpose, template_code=template_code, provider=provider, status="sent", provider_msg_id=str(result.get("provider_msg_id") or "")[:128], code_hash=code_hash, ip=ip[:64], scene="code")
    response: dict[str, Any] = {"sent": True, "provider": provider, "expires_in": ttl, "log_id": log["id"], "mock": provider == "mock"}
    if provider == "mock" and getattr(settings, "env", "dev") != "prod":
        response["debug_code"] = code
    return response


async def verify_code(purpose: str, mobile: str, code: str, *, consume: bool = True) -> dict[str, Any]:
    if purpose not in PURPOSES - {"notify"}:
        raise DomainError("VALIDATION_ERROR", "验证码用途不正确", 422)
    mobile = "".join(ch for ch in str(mobile or "") if ch.isdigit())
    code = str(code or "").strip()
    if not mobile or not code:
        raise DomainError("VALIDATION_ERROR", "请输入手机号与验证码", 422)
    cfg = await _cfg()
    template_code = str(cfg.get("sms.template_code") or "")
    key = _cache_key(template_code, purpose, mobile)
    try:
        stored = await redis_client.get(key)
        if not stored:
            raise DomainError("MALL_SMS_CODE_EXPIRED", "验证码已过期，请重新获取", 409)
        tries = await redis_client.incr(_try_key.format(purpose=purpose, mobile=mobile))
        if int(tries) == 1:
            await redis_client.expire(_try_key.format(purpose=purpose, mobile=mobile), int(cfg.get("sms.code_ttl_seconds") or 300))
        if int(tries) > MAX_VERIFY_ATTEMPTS:
            await redis_client.delete(key)
            raise DomainError("MALL_SMS_CODE_TOO_MANY", "验证码尝试次数过多，请重新获取", 429)
        if not secrets.compare_digest(str(stored), _code_digest(purpose, mobile, code)):
            raise DomainError("MALL_SMS_CODE_INVALID", "验证码不正确", 409)
        if consume:
            await redis_client.delete(key, _try_key.format(purpose=purpose, mobile=mobile))
    except DomainError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DomainError("MALL_SMS_UNAVAILABLE", f"验证码服务不可用: {str(exc)[:80]}", 503) from None
    return {"verified": True}


async def send_notice(mobile: str, template_code: str, params: dict[str, Any], *, scene: str = "notify", purpose: str = "notify") -> dict[str, Any]:
    """通知类短信（不走验证码缓存/冷却，由消息模板幂等键控制重复）。"""
    mobile = "".join(ch for ch in str(mobile or "") if ch.isdigit())
    if not mobile:
        raise DomainError("VALIDATION_ERROR", "通知短信缺少手机号", 422)
    cfg = await _cfg()
    if not bool(cfg.get("sms.enabled")):
        raise DomainError("MALL_SMS_DISABLED", "短信服务未启用", 409)
    provider = str(cfg.get("sms.provider") or "mock")
    try:
        result = await _dispatch(cfg, mobile, template_code or str(cfg.get("sms.template_code") or ""), params)
    except DomainError as exc:
        await _write_log(mobile=mobile, purpose=purpose, template_code=template_code, provider=provider, status="failed", error=exc.message[:255], scene="notice")
        raise
    log = await _write_log(mobile=mobile, purpose=purpose, template_code=template_code, provider=provider, status="sent", provider_msg_id=str(result.get("provider_msg_id") or "")[:128], scene="notice")
    return {"provider_msg_id": log["provider_msg_id"], "log_id": log["id"]}


async def list_logs(*, mobile: str = "", status: str = "", scene: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallSmsLog)
        if mobile:
            stmt = stmt.where(MallSmsLog.mobile == mobile)
        if status:
            stmt = stmt.where(MallSmsLog.status == status)
        if scene:
            stmt = stmt.where(MallSmsLog.scene == scene)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(MallSmsLog.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        items = []
        for row in rows:
            data = {k: v for k, v in row.__dict__.items() if not k.startswith("_")}
            data["mobile"] = row.mobile[:3] + "****" + row.mobile[-4:] if len(row.mobile) >= 7 else "***"
            data.pop("code_hash", None)
            data["created_at"] = row.created_at.isoformat() if row.created_at else None
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def test_send(account_id: str, mobile: str, ip: str = "") -> dict[str, Any]:
    """管理端测试发送：使用验证码模板并返回 mock 调试码（仅非生产）。"""
    cfg = await _cfg()
    if not bool(cfg.get("sms.enabled")):
        raise DomainError("MALL_SMS_DISABLED", "短信服务未启用", 409)
    return await send_code(account_id, "bind", mobile, ip=ip)


async def admin_config() -> dict[str, Any]:
    return await mall_settings.get_group_settings("sms")


__all__ = [
    "PURPOSES", "admin_config", "list_logs", "send_code", "send_notice", "test_send", "verify_code",
]
