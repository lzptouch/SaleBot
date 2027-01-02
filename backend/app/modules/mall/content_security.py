"""微信小程序内容安全服务（msgSecCheck 2.0 / mediaCheckAsync）。

职责：

- 文本同步检查：用户会话、工单、评价等 UGC 在写入/展示前调用；
- 图片异步检查：提交 ``mediaCheckAsync``，回调验签后更新状态；聊天图片在审核
  通过前不写入消息表，评价图片在全部通过前保持 pending；
- 审计记录保存 ``content_hash`` 与微信返回的建议/标签，不保存正文，不把正文或
  请求体写入日志。

保守失败：生产环境禁止 mock；配置缺失、接口超时、响应不合法或回调验签失败都
不会被视为通过。测试环境可通过 ``mnp.mock`` 使用本地替身；HTTP 测试替身仍走
真实请求/响应解析路径。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import time
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import urlparse

import httpx
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from sqlalchemy import select

from app.modules.mall import settings as mall_settings
from app.modules.mall import wechat
from app.modules.mall.models import MallContentSecurityCheck, MallReview
from app.platform import compliance as compliance_engine
from app.shared import outbox
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

FEATURE_KEY = "wechat_content_security"
MSG_SEC_CHECK_URL = "https://api.weixin.qq.com/wxa/msg_sec_check"
MEDIA_CHECK_ASYNC_URL = "https://api.weixin.qq.com/wxa/media_check_async"
CONTENT_CHECK_TIMEOUT_SECONDS = 8.0
CALLBACK_MAX_SKEW_SECONDS = 300
OUTBOX_EVENT_IMAGE_PASSED = "wechat.content_security.image_passed"
EVENT_WXA_MEDIA_CHECK = "wxa_media_check"
MSG_SEC_CHECK_MAX_BYTES = 2500

STATUS_PENDING = "pending"
STATUS_PASS = "pass"
STATUS_REVIEW = "review"
STATUS_RISKY = "risky"
STATUS_ERROR = "error"

_SUGGESTION_RANK = {STATUS_PASS: 0, STATUS_REVIEW: 1, STATUS_RISKY: 2}
_CHAT_BUSINESS_TYPES = {"service_message", "sales_message"}


def _worse(current: str, incoming: str) -> str:
    return current if _SUGGESTION_RANK.get(current, 0) >= _SUGGESTION_RANK.get(incoming, 0) else incoming


def _scene(business_type: str, scene: int | None) -> int:
    if scene is not None:
        return int(scene)
    mapping = {
        "review": 2,
        "review_image": 2,
        "ticket": 3,
        "ticket_comment": 3,
        "service_message": 4,
        "sales_message": 4,
    }
    return mapping.get(business_type, 4)


def _content_hash(value: Any) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _local_suggestion(report: dict[str, Any] | None) -> str:
    if not report:
        return STATUS_PASS
    if report.get("blocked"):
        return STATUS_RISKY
    if report.get("needs_review"):
        return STATUS_REVIEW
    return STATUS_PASS


async def _cfg() -> dict[str, Any]:
    return (await mall_settings.get_group_settings("wechat"))["values"]


async def enabled() -> bool:
    """内容安全检查是否在业务入口启用。"""
    if await mall_settings.feature_enabled(FEATURE_KEY):
        return True
    cfg = await _cfg()
    return bool(cfg.get("mnp.content_security_enabled"))


def _is_prod() -> bool:
    # 复用 wechat 模块的 settings 引用，兼容既有测试对 wechat.settings 的替换；
    # 两者正常情况下指向同一个配置对象。
    wechat_settings = getattr(wechat, "settings", settings)
    return getattr(settings, "env", "") == "prod" or getattr(wechat_settings, "env", "") == "prod"


async def _runtime() -> tuple[dict[str, Any], bool]:
    cfg = await _cfg()
    if _is_prod() and cfg.get("mnp.mock"):
        raise DomainError("WECHAT_CONTENT_MOCK_FORBIDDEN", "生产环境禁止使用 mock 微信内容安全", 503)
    mock = bool(cfg.get("mnp.mock"))
    if not mock and (not cfg.get("mnp.appid") or not cfg.get("mnp.secret")):
        raise DomainError(
            "WECHAT_CONTENT_NOT_CONFIGURED",
            "小程序 AppID/Secret 未配置，无法进行内容安全检查",
            503,
        )
    return cfg, mock


async def _account_openid(account_id: str) -> str:
    from app.modules.mall.models import MallUserAuth

    async with SessionLocal() as db:
        openid = await db.scalar(
            select(MallUserAuth.openid).where(
                MallUserAuth.account_id == account_id,
                MallUserAuth.provider == "wechat_mini",
                MallUserAuth.status == "on",
            )
        )
    return str(openid or "")


async def _create_check(**values: Any) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = MallContentSecurityCheck(**values)
            db.add(row)
            await db.flush()
            return model_dict(row)


async def _safe_record_error(
    *,
    account_id: str,
    business_type: str,
    business_id: str,
    media_type: str,
    content_hash: str,
    error: str,
) -> dict[str, Any]:
    try:
        return await _create_check(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type=media_type,
            status=STATUS_ERROR,
            error=str(error or "")[:255],
            content_hash=content_hash,
            resolved_at=utcnow(),
        )
    except Exception:  # noqa: BLE001 - 审计失败不能掩盖原始业务错误
        return {}


async def _post_json(url: str, token: str, payload: dict[str, Any]) -> dict[str, Any]:
    """调用微信内容安全接口；错误信息不包含 access_token、正文或图片 URL。"""
    try:
        async with httpx.AsyncClient(timeout=CONTENT_CHECK_TIMEOUT_SECONDS) as client:
            response = await client.post(url, params={"access_token": token}, json=payload)
    except Exception as exc:  # noqa: BLE001
        raise DomainError("WECHAT_CONTENT_UNAVAILABLE", f"微信内容安全接口请求失败: {type(exc).__name__}", 502) from None
    if response.status_code >= 400:
        raise DomainError("WECHAT_CONTENT_UNAVAILABLE", f"微信内容安全接口返回 HTTP {response.status_code}", 502)
    try:
        return response.json()
    except ValueError:
        raise DomainError("WECHAT_CONTENT_RESPONSE_INVALID", "微信内容安全接口返回了无法解析的响应", 502) from None


def _split_utf8(text: str, max_bytes: int = MSG_SEC_CHECK_MAX_BYTES) -> list[str]:
    chunks: list[str] = []
    current = ""
    size = 0
    for char in text:
        char_size = len(char.encode("utf-8"))
        if current and size + char_size > max_bytes:
            chunks.append(current)
            current = ""
            size = 0
        current += char
        size += char_size
    if current:
        chunks.append(current)
    return chunks or [""]


async def check_text(
    account_id: str,
    text: str,
    *,
    business_type: str,
    business_id: str = "",
    scene: int | None = None,
    local_rules: bool = True,
) -> dict[str, Any]:
    """文本同步检查。返回 ``suggestion``（pass/review/risky）与 ``allowed``。

    ``local_rules=False`` 供评价等已经单独执行本地规则、并需要保留待审语义的
    调用方使用；默认会把本地规则与微信结论取更严格者。网络/配置错误抛出
    DomainError，由调用方在写入前失败关闭。
    """
    content = str(text or "")
    if not content.strip():
        return {
            "allowed": True,
            "suggestion": STATUS_PASS,
            "label": "",
            "trace_id": "",
            "mock": False,
            "local": None,
            "check_id": "",
            "errcode": 0,
        }
    local = compliance_engine.classify(content) if local_rules else None
    local_suggestion = _local_suggestion(local)
    content_hash = _content_hash(content)
    try:
        cfg, mock = await _runtime()
    except DomainError as exc:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="text",
            content_hash=content_hash,
            error=exc.code,
        )
        raise

    # 本地规则已确定拦截/需复核时无需再消耗微信配额；结论仍是保守失败。
    if local_rules and local_suggestion != STATUS_PASS:
        row = await _create_check(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="text",
            status=local_suggestion,
            suggestion=local_suggestion,
            content_hash=content_hash,
            provider_payload={"local": local, "mock": mock},
            resolved_at=utcnow(),
        )
        return {
            "allowed": False,
            "suggestion": local_suggestion,
            "label": "",
            "trace_id": "",
            "mock": mock,
            "local": local,
            "check_id": row["id"],
            "errcode": 0,
        }

    if mock:
        row = await _create_check(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="text",
            status=STATUS_PASS,
            suggestion=STATUS_PASS,
            content_hash=content_hash,
            provider_payload={"mock": True, "local": local},
            resolved_at=utcnow(),
        )
        return {
            "allowed": True,
            "suggestion": STATUS_PASS,
            "label": "",
            "trace_id": "",
            "mock": True,
            "local": local,
            "check_id": row["id"],
            "errcode": 0,
        }

    try:
        token = await wechat.miniapp_access_token(cfg)
    except DomainError as exc:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="text",
            content_hash=content_hash,
            error="WECHAT_CONTENT_UNAVAILABLE",
        )
        raise DomainError("WECHAT_CONTENT_UNAVAILABLE", f"微信内容安全服务不可用: {exc.message}", 502) from None

    openid = await _account_openid(account_id)
    scene_value = _scene(business_type, scene)
    worst = STATUS_PASS
    labels: list[str] = []
    trace_ids: list[str] = []
    results: list[dict[str, Any]] = []
    for chunk in _split_utf8(content):
        payload: dict[str, Any] = {"content": chunk, "version": 2, "scene": scene_value}
        if openid:
            payload["openid"] = openid
        try:
            data = await _post_json(MSG_SEC_CHECK_URL, token, payload)
        except DomainError as exc:
            await _safe_record_error(
                account_id=account_id,
                business_type=business_type,
                business_id=business_id,
                media_type="text",
                content_hash=content_hash,
                error=exc.code,
            )
            raise
        try:
            errcode = int(data.get("errcode") or 0)
        except (TypeError, ValueError):
            errcode = -1
        label = ""
        if errcode == 87014:
            suggestion = STATUS_RISKY
        elif errcode != 0:
            detail = str(data.get("errmsg") or errcode)[:120]
            await _safe_record_error(
                account_id=account_id,
                business_type=business_type,
                business_id=business_id,
                media_type="text",
                content_hash=content_hash,
                error="WECHAT_CONTENT_CHECK_FAILED",
            )
            raise DomainError("WECHAT_CONTENT_CHECK_FAILED", f"微信内容安全检查失败: {detail}", 502)
        else:
            result = data.get("result")
            result = result if isinstance(result, dict) else {}
            suggestion = str(result.get("suggest") or "").lower()
            label = str(result.get("label") or "")
            if suggestion not in _SUGGESTION_RANK:
                await _safe_record_error(
                    account_id=account_id,
                    business_type=business_type,
                    business_id=business_id,
                    media_type="text",
                    content_hash=content_hash,
                    error="WECHAT_CONTENT_RESPONSE_INVALID",
                )
                raise DomainError("WECHAT_CONTENT_RESPONSE_INVALID", "微信内容安全检查返回结果不合法", 502)
        trace_id = str(data.get("trace_id") or "")
        if trace_id:
            trace_ids.append(trace_id)
        labels.append(label)
        results.append({"suggestion": suggestion, "label": label, "errcode": errcode})
        worst = _worse(worst, suggestion)
        if worst == STATUS_RISKY:
            break
    suggestion = _worse(worst, local_suggestion)
    row = await _create_check(
        account_id=account_id,
        business_type=business_type,
        business_id=business_id,
        media_type="text",
        status=suggestion,
        suggestion=suggestion,
        label=labels[-1] if labels else "",
        content_hash=content_hash,
        provider_payload={"results": results, "trace_ids": trace_ids, "local": local, "mock": False},
        resolved_at=utcnow(),
    )
    return {
        "allowed": suggestion == STATUS_PASS,
        "suggestion": suggestion,
        "label": labels[-1] if labels else "",
        "trace_id": trace_ids[0] if trace_ids else "",
        "mock": False,
        "local": local,
        "check_id": row["id"],
        "errcode": 0,
    }


async def require_text(
    account_id: str,
    text: str,
    *,
    business_type: str,
    business_id: str = "",
    scene: int | None = None,
    local_rules: bool = True,
) -> dict[str, Any]:
    """发送/创建前调用：非 pass 一律阻断，不向用户泄露检测标签。"""
    result = await check_text(
        account_id,
        text,
        business_type=business_type,
        business_id=business_id,
        scene=scene,
        local_rules=local_rules,
    )
    if result["suggestion"] == STATUS_PASS:
        return result
    data = {"check_id": result.get("check_id", "")}
    if result["suggestion"] == STATUS_RISKY:
        raise DomainError(
            "WECHAT_CONTENT_REJECTED",
            "内容未通过安全校验，请修改后重试；如有疑问请联系客服",
            422,
            data,
        )
    raise DomainError(
        "WECHAT_CONTENT_REVIEW_REQUIRED",
        "内容需要人工复核，暂时无法发送；如有疑问请联系客服",
        409,
        data,
    )


def _validate_media_url(media_url: str) -> None:
    parsed = urlparse(media_url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme not in {"http", "https"} or not host:
        raise DomainError("WECHAT_CONTENT_MEDIA_URL_INVALID", "图片地址必须是微信服务器可访问的公网 URL", 422)
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".localhost"):
        raise DomainError("WECHAT_CONTENT_MEDIA_URL_INVALID", "图片地址不能使用本机或内网地址", 422)
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return
    if address.is_private or address.is_loopback or address.is_link_local or address.is_reserved:
        raise DomainError("WECHAT_CONTENT_MEDIA_URL_INVALID", "图片地址不能使用内网地址", 422)


def _mock_media_suggestion(media_url: str) -> str:
    """仅非生产 mock 使用：URL 中的标记词用于本地演示拒绝/复核/待定分支。"""
    lowered = media_url.lower()
    if any(marker in lowered for marker in ("reject", "risky", "violation", "违规")):
        return STATUS_RISKY
    if any(marker in lowered for marker in ("review", "manual", "复核")):
        return STATUS_REVIEW
    if any(marker in lowered for marker in ("pending", "waiting", "审核中")):
        return STATUS_PENDING
    return STATUS_PASS


async def submit_image_check(
    account_id: str,
    media_url: str,
    *,
    business_type: str,
    business_id: str = "",
    scene: int | None = None,
    context: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """发起图片异步检查；真实模式返回 pending，结果只由验签回调推进。"""
    url = str(media_url or "").strip()
    if not url:
        raise DomainError("VALIDATION_ERROR", "图片地址不能为空", 422)
    content_hash = _content_hash(url)
    try:
        cfg, mock = await _runtime()
    except DomainError as exc:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            content_hash=content_hash,
            error=exc.code,
        )
        raise
    if mock:
        suggestion = _mock_media_suggestion(url)
        status = suggestion if suggestion in _SUGGESTION_RANK else STATUS_PENDING
        trace_id = f"mock-media-{gen_id('')}" if status == STATUS_PENDING else None
        row = await _create_check(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            status=status,
            suggestion=suggestion if status != STATUS_PENDING else "",
            trace_id=trace_id,
            content_hash=content_hash,
            provider_payload={"mock": True, "media_type": 2, "scene": _scene(business_type, scene)},
            payload=context or None,
            resolved_at=utcnow() if status != STATUS_PENDING else None,
        )
        return {
            "id": row["id"],
            "status": status,
            "suggestion": suggestion if status != STATUS_PENDING else "",
            "trace_id": trace_id or "",
            "mock": True,
            "allowed": status == STATUS_PASS,
        }

    try:
        _validate_media_url(url)
    except DomainError as exc:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            content_hash=content_hash,
            error=exc.code,
        )
        raise
    openid = await _account_openid(account_id)
    if not openid:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            content_hash=content_hash,
            error="WECHAT_CONTENT_OPENID_MISSING",
        )
        raise DomainError(
            "WECHAT_CONTENT_OPENID_MISSING",
            "当前账号未绑定小程序 openid，无法进行图片安全检查",
            409,
        )
    try:
        token = await wechat.miniapp_access_token(cfg)
    except DomainError as exc:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            content_hash=content_hash,
            error="WECHAT_CONTENT_UNAVAILABLE",
        )
        raise DomainError("WECHAT_CONTENT_UNAVAILABLE", f"微信内容安全服务不可用: {exc.message}", 502) from None
    payload = {
        "media_url": url,
        "media_type": 2,
        "version": 2,
        "scene": _scene(business_type, scene),
        "openid": openid,
    }
    try:
        data = await _post_json(MEDIA_CHECK_ASYNC_URL, token, payload)
    except DomainError as exc:
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            content_hash=content_hash,
            error=exc.code,
        )
        raise
    try:
        errcode = int(data.get("errcode") or 0)
    except (TypeError, ValueError):
        errcode = -1
    trace_id = str(data.get("trace_id") or "")
    if errcode != 0 or not trace_id:
        detail = str(data.get("errmsg") or errcode)[:120]
        await _safe_record_error(
            account_id=account_id,
            business_type=business_type,
            business_id=business_id,
            media_type="image",
            content_hash=content_hash,
            error="WECHAT_CONTENT_MEDIA_CHECK_FAILED",
        )
        raise DomainError("WECHAT_CONTENT_MEDIA_CHECK_FAILED", f"图片内容安全检查提交失败: {detail}", 502)
    row = await _create_check(
        account_id=account_id,
        business_type=business_type,
        business_id=business_id,
        media_type="image",
        status=STATUS_PENDING,
        trace_id=trace_id,
        content_hash=content_hash,
        provider_payload={"errcode": 0, "trace_id": trace_id, "media_type": 2, "scene": _scene(business_type, scene)},
        payload=context or None,
    )
    return {
        "id": row["id"],
        "status": STATUS_PENDING,
        "suggestion": "",
        "trace_id": trace_id,
        "mock": False,
        "allowed": False,
    }


def _callback_token(cfg: dict[str, Any]) -> str:
    token = str(cfg.get("mnp.security_token") or cfg.get("wechat.token") or "")
    if not token:
        raise DomainError("WECHAT_CONTENT_CALLBACK_NOT_CONFIGURED", "内容安全回调 Token 未配置", 503)
    return token


def _check_timestamp(timestamp: str) -> None:
    try:
        value = int(timestamp)
    except (TypeError, ValueError):
        raise DomainError("WECHAT_CONTENT_CALLBACK_INVALID", "内容安全回调时间戳无效", 401) from None
    if abs(int(time.time()) - value) > CALLBACK_MAX_SKEW_SECONDS:
        raise DomainError("WECHAT_CONTENT_CALLBACK_EXPIRED", "内容安全回调已过期", 401)


def _token_signature(token: str, timestamp: str, nonce: str) -> str:
    return hashlib.sha1("".join(sorted([token, timestamp, nonce])).encode("utf-8")).hexdigest()


def _verify_token_signature(token: str, signature: str, timestamp: str, nonce: str) -> None:
    _check_timestamp(timestamp)
    expected = _token_signature(token, timestamp, nonce)
    if not signature or not hmac.compare_digest(expected, signature):
        raise DomainError("WECHAT_CONTENT_SIGNATURE_INVALID", "内容安全回调签名校验失败", 403)


def _decrypt_callback(encrypted: str, aes_key: str, expected_appid: str) -> str:
    try:
        key = base64.b64decode(aes_key + "=")
        if len(key) != 32:
            raise ValueError("aes key length")
        data = base64.b64decode(encrypted)
        decryptor = Cipher(algorithms.AES(key), modes.CBC(key[:16])).decryptor()
        plain = decryptor.update(data) + decryptor.finalize()
        padding = plain[-1]
        if padding < 1 or padding > 32:
            raise ValueError("padding")
        plain = plain[:-padding]
        message_length = int.from_bytes(plain[16:20], "big")
        message = plain[20 : 20 + message_length]
        appid = plain[20 + message_length :].decode("utf-8")
        if expected_appid and appid != expected_appid:
            raise ValueError("appid")
        return message.decode("utf-8")
    except Exception:  # noqa: BLE001
        raise DomainError("WECHAT_CONTENT_CALLBACK_INVALID", "内容安全回调解密失败", 400) from None


def _parse_xml(body: str) -> ET.Element:
    try:
        return ET.fromstring(body)
    except ET.ParseError:
        raise DomainError("WECHAT_CONTENT_CALLBACK_INVALID", "内容安全回调 XML 不合法", 400) from None


def _callback_result(root: ET.Element) -> tuple[str, str, int]:
    try:
        errcode = int(root.findtext("errcode") or 0)
    except (TypeError, ValueError):
        errcode = -1
    raw_result = root.findtext("result") or ""
    result: Any = {}
    if raw_result.strip():
        try:
            result = json.loads(raw_result)
        except ValueError:
            text = raw_result.strip()
            result = {"suggest": text} if text in _SUGGESTION_RANK else {}
    if not result:
        node = root.find("result")
        if node is not None:
            result = {"suggest": node.findtext("suggest") or "", "label": node.findtext("label") or ""}
    result = result if isinstance(result, dict) else {}
    return str(result.get("suggest") or "").lower(), str(result.get("label") or ""), errcode


def _merge_status(old: str, new: str) -> str:
    if old == new:
        return old
    if old == STATUS_PENDING:
        return new
    if old == STATUS_ERROR:
        return new
    if new == STATUS_ERROR:
        return old
    if old == STATUS_RISKY:
        return old
    if new == STATUS_RISKY:
        return new
    if old == STATUS_REVIEW:
        return old
    if old == STATUS_PASS:
        return new if new == STATUS_REVIEW else old
    return new


async def verify_callback_url(signature: str, timestamp: str, nonce: str) -> None:
    """小程序消息推送服务器配置的 URL 校验（GET 请求）。"""
    cfg = await _cfg()
    _verify_token_signature(_callback_token(cfg), signature, timestamp, nonce)


async def handle_media_check_callback(
    xml_body: str,
    *,
    signature: str = "",
    timestamp: str = "",
    nonce: str = "",
    msg_signature: str = "",
    encrypt_type: str = "",
) -> dict[str, Any]:
    """处理媒体内容安全检查异步结果。

    明文模式校验 ``signature``（token+timestamp+nonce），安全模式额外校验
    ``msg_signature`` 并 AES 解密；两种模式都校验 5 分钟时间窗和应用身份。
    """
    cfg = await _cfg()
    token = _callback_token(cfg)
    root = _parse_xml(xml_body)
    encrypted = (root.findtext("Encrypt") or "").strip()
    if encrypt_type == "aes" or encrypted:
        aes_key = str(cfg.get("mnp.security_aes_key") or cfg.get("wechat.aes_key") or "")
        if not msg_signature or not aes_key:
            raise DomainError("WECHAT_CONTENT_CALLBACK_INVALID", "内容安全回调缺少安全模式签名或密钥", 401)
        _check_timestamp(timestamp)
        expected = hashlib.sha1(
            "".join(sorted([token, timestamp, nonce, encrypted])).encode("utf-8")
        ).hexdigest()
        if not hmac.compare_digest(expected, msg_signature):
            raise DomainError("WECHAT_CONTENT_SIGNATURE_INVALID", "内容安全回调签名校验失败", 403)
        root = _parse_xml(_decrypt_callback(encrypted, aes_key, str(cfg.get("mnp.appid") or "")))
    else:
        _verify_token_signature(token, signature, timestamp, nonce)
    appid = str(root.findtext("appid") or "").strip()
    if appid and cfg.get("mnp.appid") and appid != str(cfg.get("mnp.appid")):
        raise DomainError("WECHAT_CONTENT_CALLBACK_INVALID", "内容安全回调 AppID 不匹配", 403)
    event = str(root.findtext("Event") or "").strip()
    if event != EVENT_WXA_MEDIA_CHECK:
        return {"ignored": True, "updated": False, "event": event}
    trace_id = str(root.findtext("trace_id") or "").strip()
    if not trace_id:
        raise DomainError("WECHAT_CONTENT_CALLBACK_INVALID", "内容安全回调缺少 trace_id", 400)
    suggestion, label, errcode = _callback_result(root)
    if errcode != 0:
        new_status = STATUS_ERROR
        error = f"微信内容安全回调错误 {errcode}"[:255]
    elif suggestion in _SUGGESTION_RANK:
        new_status = suggestion
        error = ""
    else:
        new_status = STATUS_ERROR
        error = "WECHAT_CONTENT_RESPONSE_INVALID"

    changed = False
    effective = ""
    business_type = ""
    business_id = ""
    check_id = ""
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(
                select(MallContentSecurityCheck).where(MallContentSecurityCheck.trace_id == trace_id).with_for_update()
            )
            if row is None:
                return {"updated": False, "unknown": True}
            check_id = row.id
            business_type = row.business_type
            business_id = row.business_id
            effective = _merge_status(row.status, new_status)
            if effective != row.status:
                row.status = effective
                if suggestion in _SUGGESTION_RANK and effective == suggestion:
                    row.suggestion = suggestion
                    row.label = label
                if effective == STATUS_ERROR:
                    row.error = error
                elif effective in _SUGGESTION_RANK:
                    row.error = ""
                row.attempts = int(row.attempts or 0) + 1
                row.provider_payload = {
                    **(row.provider_payload or {}),
                    "callback": {
                        "trace_id": trace_id,
                        "suggest": suggestion,
                        "label": label,
                        "errcode": errcode,
                    },
                }
                if effective != STATUS_PENDING:
                    row.resolved_at = utcnow()
                changed = True

    if changed and business_type == "review_image":
        await resolve_review_status(business_id)
    if effective == STATUS_PASS and business_type in _CHAT_BUSINESS_TYPES:
        # 即使状态已是 pass（例如上次回调后 outbox 发布失败导致微信重试），也必须
        # 再发布一次；dedup_key 保证不会生成第二条投递事件。
        await outbox.publish(
            OUTBOX_EVENT_IMAGE_PASSED,
            {"check_id": check_id},
            dedup_key=f"wechat-content-delivery:{check_id}",
        )
    return {
        "updated": changed,
        "check_id": check_id,
        "status": effective,
        "business_type": business_type,
        "business_id": business_id,
    }


def review_status_from_checks(rows: list[MallContentSecurityCheck]) -> str:
    """由同一评价的全部图片检查推导目标状态：违规 hidden，其余未通过 pending。"""
    if not rows:
        return STATUS_PENDING
    latest: dict[str, MallContentSecurityCheck] = {}
    for row in rows:
        latest[row.content_hash or row.id] = row
    payload = (rows[-1].payload or {}) if rows else {}
    text_ok = bool(payload.get("text_ok", False))
    local_ok = bool(payload.get("local_ok", True))
    statuses = [row.status for row in latest.values()]
    if any(status == STATUS_RISKY for status in statuses):
        return REVIEW_HIDDEN
    if any(status != STATUS_PASS for status in statuses) or not text_ok or not local_ok:
        return REVIEW_PENDING
    return REVIEW_VISIBLE


# 与 review 模块共享的状态常量（延迟导入会形成循环，这里直接声明保持模块独立）。
REVIEW_VISIBLE = "visible"
REVIEW_PENDING = "pending"
REVIEW_HIDDEN = "hidden"


async def resolve_review_status(review_id: str) -> str | None:
    """图片回调后重新计算评价可见性；人工已隐藏的评价不会被自动重新公开。"""
    if not review_id:
        return None
    async with SessionLocal() as db:
        async with db.begin():
            review = await db.get(MallReview, review_id)
            if review is None:
                return None
            rows = list(
                (
                    await db.execute(
                        select(MallContentSecurityCheck)
                        .where(
                            MallContentSecurityCheck.business_type == "review_image",
                            MallContentSecurityCheck.business_id == review_id,
                        )
                        .order_by(MallContentSecurityCheck.created_at, MallContentSecurityCheck.id)
                    )
                )
                .scalars()
                .all()
            )
            target = review_status_from_checks(rows)
            previous = review.status
            if previous == REVIEW_PENDING and target == REVIEW_VISIBLE:
                review.status = REVIEW_VISIBLE
            elif target in {REVIEW_PENDING, REVIEW_HIDDEN} and previous == REVIEW_VISIBLE:
                review.status = target
            elif target == REVIEW_HIDDEN and previous != REVIEW_HIDDEN:
                review.status = REVIEW_HIDDEN
            if review.status != previous:
                from app.modules.mall.review import _sync_product_rating

                await db.flush()
                await _sync_product_rating(db, review.product_id)
            return review.status


async def deliver_approved_image(check_id: str) -> dict[str, Any]:
    """Outbox 消费：图片审核通过后恢复原本被暂存的聊天消息。"""
    async with SessionLocal() as db:
        row = await db.get(MallContentSecurityCheck, check_id)
        if row is None or row.media_type != "image" or row.status != STATUS_PASS:
            return {"delivered": False, "reason": "not_approved"}
        payload = dict(row.payload or {})
        if payload.get("delivery_status") == "done":
            return {"delivered": False, "reason": "already_delivered"}
        business_type = row.business_type
        account_id = row.account_id
    from app.bootstrap.models import Account

    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
    if account is None:
        raise DomainError("ACCOUNT_NOT_FOUND", "内容审核通过但消息账号已不存在", 404)
    if business_type == "service_message":
        from app.modules.service import service as service_module

        await service_module.request_service_message(
            account,
            str(payload.get("session_id") or ""),
            str(payload.get("text") or ""),
            image=payload.get("image"),
            request_message_id=str(payload.get("request_message_id") or ""),
            content_security_verified=True,
        )
    elif business_type == "sales_message":
        from app.modules.sales import service as sales_service

        await sales_service.send_sales_message(
            account,
            str(payload.get("text") or ""),
            str(payload.get("request_message_id") or ""),
            image=payload.get("image"),
            content_security_verified=True,
        )
    else:
        return {"delivered": False, "reason": "not_deliverable"}
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallContentSecurityCheck, check_id)
            if row is not None:
                row.payload = {**(row.payload or {}), "delivery_status": "done"}
    return {"delivered": True, "check_id": check_id}


async def _handle_image_passed(payload: dict[str, Any]) -> None:
    check_id = str(payload.get("check_id") or "")
    if check_id:
        await deliver_approved_image(check_id)


async def get_check_for_account(check_id: str, account_id: str) -> dict[str, Any]:
    """查询检查状态（仅所有者），不返回待投递上下文中的正文/OCR。"""
    async with SessionLocal() as db:
        row = await db.get(MallContentSecurityCheck, check_id)
    if row is None:
        raise DomainError("WECHAT_CONTENT_CHECK_NOT_FOUND", "内容安全检查不存在", 404)
    if row.account_id != account_id:
        raise DomainError("FORBIDDEN", "无权查看该内容安全检查", 403)
    data = model_dict(row)
    data.pop("payload", None)
    data["allowed"] = row.status == STATUS_PASS
    return data


async def discard_checks(business_type: str, business_id: str) -> int:
    """创建评价失败时丢弃本次预提交的图片检查，避免留下无归属的 pending 记录。"""
    if not business_type or not business_id:
        return 0
    from sqlalchemy import delete

    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                delete(MallContentSecurityCheck).where(
                    MallContentSecurityCheck.business_type == business_type,
                    MallContentSecurityCheck.business_id == business_id,
                )
            )
            return int(result.rowcount or 0)


outbox.register_handler(OUTBOX_EVENT_IMAGE_PASSED, _handle_image_passed)


__all__ = [
    "CALLBACK_MAX_SKEW_SECONDS",
    "CONTENT_CHECK_TIMEOUT_SECONDS",
    "EVENT_WXA_MEDIA_CHECK",
    "FEATURE_KEY",
    "MEDIA_CHECK_ASYNC_URL",
    "MSG_SEC_CHECK_URL",
    "OUTBOX_EVENT_IMAGE_PASSED",
    "check_text",
    "deliver_approved_image",
    "discard_checks",
    "enabled",
    "get_check_for_account",
    "handle_media_check_callback",
    "require_text",
    "resolve_review_status",
    "review_status_from_checks",
    "submit_image_check",
    "verify_callback_url",
]
