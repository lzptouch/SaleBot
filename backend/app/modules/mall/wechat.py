"""阶段 6 微信/小程序/公众号适配：mock 与真实凭据读取、绑定、订阅消息与降级。

- 未配置凭据且未显式 mock 时返回明确不可用错误，不阻塞商城主链路；
- 小程序登录用 code→openid 绑定当前登录账号（不在本模块签发登录态）；
- 发货信息同步真实接口需要支付单 transaction_id 与商户资质，本期对非 mock 返回明确未接入。
"""

from __future__ import annotations

import hashlib
import time
import xml.etree.ElementTree as ET
from typing import Any

from sqlalchemy import or_, select

from app.bootstrap.models import Order, OrderItem, Payment
from app.modules.mall import settings as mall_settings
from app.modules.mall import wechat_shipping
from app.modules.mall.models import MallDelivery, MallUserAuth
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client


async def _cfg() -> dict[str, Any]:
    return (await mall_settings.get_group_settings("wechat"))["values"]


async def status() -> dict[str, Any]:
    cfg = await _cfg()
    return {
        "wechat": {"configured": bool(cfg.get("wechat.appid") and cfg.get("wechat.secret")), "mock": bool(cfg.get("wechat.mock"))},
        "miniapp": {"configured": bool(cfg.get("mnp.appid") and cfg.get("mnp.secret")), "mock": bool(cfg.get("mnp.mock"))},
        "ship_sync": {"enabled": bool(cfg.get("mnp.ship_sync_enabled")), "configured": bool(cfg.get("mnp.appid") and cfg.get("mnp.secret"))},
    }


async def _get_json(url: str, params: dict[str, Any]) -> dict[str, Any]:
    import httpx

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.get(url, params=params)
            return resp.json()
    except Exception as exc:  # noqa: BLE001
        raise DomainError("WECHAT_UNAVAILABLE", f"微信接口请求失败: {str(exc)[:120]}", 502) from None


async def miniapp_code_to_session(code: str) -> dict[str, Any]:
    code = (code or "").strip()
    if not code:
        raise DomainError("VALIDATION_ERROR", "缺少小程序登录 code", 422)
    cfg = await _cfg()
    if settings.env == "prod" and cfg.get("mnp.mock"):
        raise DomainError("WECHAT_MINI_MOCK_FORBIDDEN", "生产环境禁止使用 mock 小程序登录", 503)
    if cfg.get("mnp.mock"):
        return {"openid": "mock_" + hashlib.sha1(code.encode()).hexdigest()[:24], "session_key": "", "mock": True}
    appid, secret = str(cfg.get("mnp.appid") or ""), str(cfg.get("mnp.secret") or "")
    if not appid or not secret:
        raise DomainError("WECHAT_MINI_NOT_CONFIGURED", "小程序 AppID/Secret 未配置", 503)
    data = await _get_json("https://api.weixin.qq.com/sns/jscode2session", {"appid": appid, "secret": secret, "js_code": code, "grant_type": "authorization_code"})
    if data.get("errcode"):
        raise DomainError("WECHAT_MINI_LOGIN_FAILED", f"小程序登录失败: {data.get('errmsg') or data.get('errcode')}", 502)
    if not data.get("openid"):
        raise DomainError("WECHAT_MINI_LOGIN_FAILED", "小程序登录返回缺少 openid", 502)
    return {"openid": str(data["openid"]), "unionid": str(data.get("unionid") or ""), "session_key": "", "mock": False}


async def bind_mini(account_id: str, code: str) -> dict[str, Any]:
    session = await miniapp_code_to_session(code)
    openid = session["openid"]
    async with SessionLocal() as db:
        async with db.begin():
            other = await db.scalar(select(MallUserAuth).where(MallUserAuth.provider == "wechat_mini", MallUserAuth.openid == openid))
            if other and other.account_id != account_id:
                raise DomainError("WECHAT_ALREADY_BOUND", "该微信已绑定其他账号", 409)
            row = await db.scalar(select(MallUserAuth).where(MallUserAuth.account_id == account_id, MallUserAuth.provider == "wechat_mini"))
            if row is None:
                row = MallUserAuth(account_id=account_id, provider="wechat_mini", openid=openid, unionid=session.get("unionid", ""))
                db.add(row)
            else:
                row.openid = openid
                row.status = "on"
            await db.flush()
            return {"id": row.id, "account_id": account_id, "provider": "wechat_mini", "openid": openid[:6] + "****" + openid[-4:] if len(openid) > 10 else openid, "mock": session["mock"]}


async def unbind_mini(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(select(MallUserAuth).where(MallUserAuth.account_id == account_id, MallUserAuth.provider == "wechat_mini"))
            if row:
                await db.delete(row)
            return {"unbound": True}


async def mini_binding(account_id: str) -> dict[str, Any] | None:
    async with SessionLocal() as db:
        row = await db.scalar(select(MallUserAuth).where(MallUserAuth.account_id == account_id, MallUserAuth.provider == "wechat_mini"))
        if not row:
            return None
        return {"id": row.id, "provider": row.provider, "openid": row.openid[:6] + "****" + row.openid[-4:] if len(row.openid) > 10 else row.openid, "status": row.status}


async def _access_token(cfg: dict[str, Any]) -> str:
    cached = await redis_client.get("mall:wechat:mnp:access_token")
    if cached:
        return str(cached)
    data = await _get_json("https://api.weixin.qq.com/cgi-bin/token", {"grant_type": "client_credential", "appid": cfg.get("mnp.appid", ""), "secret": cfg.get("mnp.secret", "")})
    token = str(data.get("access_token") or "")
    if not token:
        raise DomainError("WECHAT_MINI_TOKEN_FAILED", f"获取小程序 access_token 失败: {data.get('errmsg') or data.get('errcode')}", 502)
    await redis_client.set("mall:wechat:mnp:access_token", token, ex=max(60, int(data.get("expires_in") or 7200) - 300))
    return token


async def miniapp_access_token(cfg: dict[str, Any] | None = None) -> str:
    """公开的小程序 access_token 入口，供内容安全等新服务复用同一缓存与凭证逻辑。"""
    return await _access_token(cfg or await _cfg())


async def _post_json(url: str, token: str, payload: dict[str, Any], *, timeout: float = 8.0) -> dict[str, Any]:
    """调用需要 access_token 的微信 POST 接口；错误信息不携带 token 或请求正文。"""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            resp = await client.post(url, params={"access_token": token}, json=payload)
    except Exception as exc:  # noqa: BLE001
        raise DomainError("WECHAT_UNAVAILABLE", f"微信接口请求失败: {type(exc).__name__}", 502) from None
    if resp.status_code >= 400:
        raise DomainError("WECHAT_UNAVAILABLE", f"微信接口返回 HTTP {resp.status_code}", 502)
    try:
        return resp.json()
    except ValueError:
        raise DomainError("WECHAT_RESPONSE_INVALID", "微信接口返回了无法解析的响应", 502) from None


class _SafeDict(dict):
    def __missing__(self, key: str) -> str:
        return ""


def _render_template_value(value: str, params: dict[str, Any]) -> str:
    return str(value or "").format_map(_SafeDict(params))


def _limit_template_value(field: str, value: str) -> str:
    """按微信订阅消息字段类型做保守截断，避免超长导致整条发送失败。"""
    limits = (
        ("character_string", 32),
        ("phone_number", 17),
        ("phrase", 5),
        ("thing", 20),
        ("name", 10),
        ("amount", 10),
        ("date", 24),
        ("time", 24),
        ("number", 32),
    )
    limit = next((size for prefix, size in limits if field.startswith(prefix)), 32)
    return str(value or "")[:limit]


def _scene_template(raw: Any) -> dict[str, Any] | None:
    if isinstance(raw, str) and raw.strip():
        return {"template_id": raw.strip(), "page": "", "fields": {}}
    if not isinstance(raw, dict):
        return None
    template_id = str(raw.get("template_id") or "").strip()
    if not template_id:
        return None
    fields = raw.get("fields")
    if not isinstance(fields, dict):
        fields = {}
    return {
        "template_id": template_id,
        "page": str(raw.get("page") or "").strip(),
        "fields": {str(key): str(value) for key, value in fields.items() if str(key).strip() and str(value).strip()},
    }


async def list_subscribe_templates() -> dict[str, dict[str, str]]:
    """返回已配置的场景模板（只暴露客户端调用 requestSubscribeMessage 所需的 ID 与落地页）。"""
    cfg = await _cfg()
    raw = cfg.get("mnp.subscribe_templates")
    if not isinstance(raw, dict):
        return {}
    result: dict[str, dict[str, str]] = {}
    for scene, entry in raw.items():
        normalized = _scene_template(entry)
        if normalized:
            result[str(scene)] = {"template_id": normalized["template_id"], "page": normalized["page"]}
    return result


async def record_subscribe_authorization(account_id: str, results: Any) -> dict[str, Any]:
    """记录用户对订阅模板的一次性授权结果，仅用于观测与后续引导。

    微信侧实际授权/发送配额仍以 ``requestSubscribeMessage`` 与发送接口返回为准；
    本记录不改变发送资格，也不保存聊天内容、订单号等业务正文。
    """
    if not isinstance(results, dict) or not results:
        raise DomainError("VALIDATION_ERROR", "results 必须是非空对象", 422)
    cleaned: dict[str, str] = {}
    for template_id, status in list(results.items())[:20]:
        key = str(template_id or "").strip()[:128]
        value = str(status or "").strip().lower()
        if not key or value not in {"accept", "reject", "ban"}:
            raise DomainError("VALIDATION_ERROR", "订阅授权结果只能是 accept / reject / ban", 422)
        cleaned[key] = value
    if not cleaned:
        raise DomainError("VALIDATION_ERROR", "没有可记录的订阅授权结果", 422)
    from app.modules.mall.models import MallNotifyLog
    from app.shared.db import gen_id
    from app.shared.serialization import model_dict

    async with SessionLocal() as db:
        async with db.begin():
            row = MallNotifyLog(
                scene="wechat_subscribe_authorization",
                channel="wechat_auth",
                account_id=account_id,
                target=f"wechat:{account_id}",
                title="订阅消息用户授权结果",
                content="一次性订阅授权结果已记录",
                status="recorded",
                idempotency_key=f"subauth:{gen_id('')}",
                payload={"results": cleaned, "recorded_at": utcnow().isoformat()},
            )
            db.add(row)
            await db.flush()
            return model_dict(row)


async def send_subscribe_message(
    account_id: str,
    *,
    title: str,
    content: str,
    page: str = "",
    scene: str = "",
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """发送小程序订阅消息。

    生产环境必须使用按场景配置的模板与字段；非生产环境仍兼容旧的单模板
    ``thing1/thing2`` 配置，便于现有联调。客户端上报的授权结果不在此接口中，
    实际能否发送以微信接口返回为准。
    """
    cfg = await _cfg()
    async with SessionLocal() as db:
        auth = await db.scalar(select(MallUserAuth).where(MallUserAuth.account_id == account_id, MallUserAuth.provider == "wechat_mini", MallUserAuth.status == "on"))
    if not auth:
        raise DomainError("WECHAT_NOT_BOUND", "账号未绑定小程序 openid", 409)
    if settings.env == "prod" and cfg.get("mnp.mock"):
        raise DomainError("WECHAT_MINI_MOCK_FORBIDDEN", "生产环境禁止使用 mock 订阅消息", 503)
    templates = cfg.get("mnp.subscribe_templates")
    scene_entry = _scene_template((templates or {}).get(scene)) if scene and isinstance(templates, dict) else None
    render_params = {**({"title": title, "content": content}), **(params or {})}
    if scene_entry:
        template_id = scene_entry["template_id"]
        page = _render_template_value(page or scene_entry["page"], render_params)
        fields = scene_entry["fields"] or {"thing1": "{title}", "thing2": "{content}"}
        data = {
            field: {"value": _limit_template_value(field, _render_template_value(template, render_params))}
            for field, template in fields.items()
        }
    else:
        if settings.env == "prod":
            raise DomainError("WECHAT_MINI_TEMPLATE_NOT_CONFIGURED", "微信小程序订阅消息未配置业务场景模板", 503)
        template_id = str(cfg.get("mnp.subscribe_template_id") or "")
        if not template_id:
            raise DomainError("WECHAT_MINI_TEMPLATE_NOT_CONFIGURED", "未配置小程序订阅消息模板", 503)
        data = {
            "thing1": {"value": _limit_template_value("thing1", title)},
            "thing2": {"value": _limit_template_value("thing2", content)},
        }
    page = page or "pages/index/index"
    if cfg.get("mnp.mock"):
        return {
            "provider_msg_id": f"mock-wx-{int(time.time())}",
            "mock": True,
            "template_id": template_id,
            "page": page,
            "data": data,
        }
    if not cfg.get("mnp.appid") or not cfg.get("mnp.secret"):
        raise DomainError("WECHAT_MINI_NOT_CONFIGURED", "小程序 AppID/Secret 未配置", 503)
    if not template_id:
        raise DomainError("WECHAT_MINI_NOT_CONFIGURED", "未配置订阅消息模板 ID", 503)
    token = await _access_token(cfg)
    payload = {
        "touser": auth.openid,
        "template_id": template_id,
        "page": page,
        "data": data,
    }
    import httpx

    try:
        async with httpx.AsyncClient(timeout=8) as client:
            resp = await client.post(f"https://api.weixin.qq.com/cgi-bin/message/subscribe/send?access_token={token}", json=payload)
            data = resp.json()
    except Exception as exc:  # noqa: BLE001
        raise DomainError("WECHAT_UNAVAILABLE", f"订阅消息请求失败: {str(exc)[:120]}", 502) from None
    if int(data.get("errcode") or 0) != 0:
        raise DomainError("WECHAT_SEND_FAILED", f"订阅消息发送失败: {data.get('errmsg') or data.get('errcode')}", 502)
    return {"provider_msg_id": str(data.get("msgid") or ""), "mock": False}


async def sync_shipping_info(order: Order) -> dict[str, Any]:
    """小程序发货信息同步：真实模式使用支付成功流水的 transaction_id 调用官方接口。

    保持 ``sync_shipping_info(order)`` 调用契约供 jobs 使用；生产环境禁止 mock，
    真实模式缺少 AppID/Secret、交易号、openid 或物流信息时明确失败，由调用方记录并重试。
    """
    if not await mall_settings.feature_enabled("wechat_ship_sync"):
        raise DomainError("MALL_FEATURE_DISABLED", "小程序发货信息同步未开启", 409)
    cfg = await _cfg()
    if settings.env == "prod" and cfg.get("mnp.mock"):
        raise DomainError("WECHAT_MINI_MOCK_FORBIDDEN", "生产环境禁止使用 mock 发货信息同步", 503)
    if not cfg.get("mnp.ship_sync_enabled"):
        raise DomainError("WECHAT_SHIP_SYNC_DISABLED", "小程序发货信息同步未启用", 409)
    if cfg.get("mnp.mock"):
        return {"provider_msg_id": f"mock-ship-{order.order_no}", "mock": True, "tracking_no": order.logistics_no or ""}
    if not cfg.get("mnp.appid") or not cfg.get("mnp.secret"):
        raise DomainError("WECHAT_MINI_NOT_CONFIGURED", "小程序 AppID/Secret 未配置", 503)

    order_no = str(getattr(order, "order_no", "") or "").strip()
    order_id = str(getattr(order, "id", "") or "").strip()
    if not order_no or not order_id:
        raise DomainError("MALL_ORDER_NOT_FOUND", "订单信息不完整，无法同步发货信息", 409)
    if str(getattr(order, "status", "") or "") not in {"shipped", "completed"}:
        raise DomainError("WECHAT_SHIP_ORDER_NOT_SHIPPED", "订单尚未发货，不能同步发货信息", 409)

    async with SessionLocal() as db:
        payment = await db.scalar(
            select(Payment)
            .where(
                Payment.order_id == order_id,
                Payment.status == "success",
                or_(Payment.method == "wechat_pay", Payment.channel == "wechat_pay"),
            )
            .order_by(Payment.created_at.desc(), Payment.id.desc())
            .limit(1)
        )
        delivery = await db.scalar(
            select(MallDelivery)
            .where(MallDelivery.order_id == order_id, MallDelivery.status != "cancelled")
            .order_by(MallDelivery.created_at.desc())
            .limit(1)
        )
        items = list(
            (
                await db.execute(
                    select(OrderItem).where(OrderItem.order_id == order_id).order_by(OrderItem.created_at)
                )
            )
            .scalars()
            .all()
        )
        auth = await db.scalar(
            select(MallUserAuth).where(
                MallUserAuth.account_id == order.account_id,
                MallUserAuth.provider == "wechat_mini",
                MallUserAuth.status == "on",
            )
        )

    if payment is None:
        raise DomainError("WECHAT_SHIP_PAYMENT_NOT_FOUND", "未找到微信支付成功流水，无法同步发货信息", 409)
    transaction_id = str(payment.provider_txn_id or "").strip()
    if not transaction_id:
        raise DomainError("WECHAT_SHIP_TRANSACTION_MISSING", "支付流水缺少微信支付 transaction_id", 409)
    raw_payload = payment.raw_payload if isinstance(payment.raw_payload, dict) else {}
    if str(raw_payload.get("prepay_id") or "") and transaction_id == str(raw_payload.get("prepay_id")):
        raise DomainError("WECHAT_SHIP_TRANSACTION_INVALID", "支付流水仍为预支付单号，缺少真实 transaction_id", 409)

    tracking_no = str((delivery.tracking_no if delivery else "") or getattr(order, "logistics_no", "") or "").strip()
    if not tracking_no:
        raise DomainError("WECHAT_SHIP_LOGISTICS_MISSING", "缺少物流单号，无法同步发货信息", 409)
    express_company = str((delivery.company_code if delivery else "") or "").strip()
    if not express_company:
        from app.modules.mall.logistics import detect_company

        express_company = detect_company(tracking_no)
    openid = str(auth.openid if auth else "").strip()
    if not openid:
        raise DomainError("WECHAT_MINI_NOT_BOUND", "账号未绑定小程序 openid，无法同步发货信息", 409)
    titles = [str(item.title or "").strip() for item in items if str(item.title or "").strip()]
    item_desc = "、".join(dict.fromkeys(titles))[:120] or f"订单 {order_no} 商品"
    payload = wechat_shipping.build_upload_shipping_info_payload(
        transaction_id=transaction_id,
        openid=openid,
        tracking_no=tracking_no,
        express_company=express_company,
        item_desc=item_desc,
    )
    try:
        token = await _access_token(cfg)
    except DomainError as exc:
        raise DomainError("WECHAT_SHIP_SYNC_UNAVAILABLE", f"获取小程序 access_token 失败: {exc.message}", 502) from None
    data = await _post_json(wechat_shipping.WECHAT_SHIPPING_UPLOAD_PATH, token, payload)
    normalized = wechat_shipping.validate_upload_shipping_info_response(data)
    return {
        "provider_msg_id": "",
        "mock": False,
        **normalized,
        "transaction_id": transaction_id,
        "tracking_no": tracking_no,
        "express_company": express_company,
    }


def oa_signature(token: str, timestamp: str, nonce: str) -> str:
    return hashlib.sha1("".join(sorted([token, timestamp, nonce])).encode()).hexdigest()


async def oa_handle(xml_body: str, *, signature: str, timestamp: str, nonce: str) -> dict[str, Any]:
    """公众号回调：验签 + 关键词自动回复（明文模式）。未配置时明确拒绝。"""
    cfg = await _cfg()
    token = str(cfg.get("wechat.token") or "")
    if not token and not cfg.get("wechat.mock"):
        raise DomainError("WECHAT_OA_NOT_CONFIGURED", "公众号 Token 未配置", 503)
    if token and signature and oa_signature(token, timestamp, nonce) != signature:
        raise DomainError("WECHAT_OA_SIGNATURE_INVALID", "公众号回调签名校验失败", 403)
    try:
        root = ET.fromstring(xml_body)
    except ET.ParseError:
        raise DomainError("VALIDATION_ERROR", "公众号回调 XML 不合法", 422) from None
    msg_type = (root.findtext("MsgType") or "").strip()
    event = (root.findtext("Event") or "").strip().lower()
    content = (root.findtext("Content") or "").strip()
    from_user = root.findtext("FromUserName") or ""
    to_user = root.findtext("ToUserName") or ""
    reply = ""
    if event == "subscribe":
        reply = str(cfg.get("oa.welcome") or "欢迎关注")
    elif msg_type == "text":
        rules = cfg.get("oa.auto_reply") or []
        for rule in rules if isinstance(rules, list) else []:
            if isinstance(rule, dict) and str(rule.get("keyword") or "") and str(rule.get("keyword")) in content:
                reply = str(rule.get("reply") or "")
                break
    if not reply:
        rules = cfg.get("oa.auto_reply") or []
        for rule in rules if isinstance(rules, list) else []:
            if isinstance(rule, dict) and str(rule.get("keyword") or "") in {"*", "default", "默认"}:
                reply = str(rule.get("reply") or "")
                break
    return {
        "reply": reply,
        "xml": (
            "<xml><ToUserName><![CDATA[" + from_user + "]]></ToUserName>"
            "<FromUserName><![CDATA[" + to_user + "]]></FromUserName>"
            f"<CreateTime>{int(time.time())}</CreateTime><MsgType><![CDATA[text]]></MsgType>"
            "<Content><![CDATA[" + reply + "]]></Content></xml>"
        ) if reply else "",
    }


__all__ = [
    "bind_mini", "list_subscribe_templates", "mini_binding", "miniapp_code_to_session", "oa_handle", "oa_signature",
    "miniapp_access_token", "record_subscribe_authorization", "send_subscribe_message", "status", "sync_shipping_info", "unbind_mini",
]
