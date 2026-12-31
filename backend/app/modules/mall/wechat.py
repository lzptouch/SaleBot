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

from sqlalchemy import select

from app.bootstrap.models import Order
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import MallUserAuth
from app.shared.db import SessionLocal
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


async def send_subscribe_message(account_id: str, *, title: str, content: str, page: str = "") -> dict[str, Any]:
    """订阅消息：需先绑定小程序 openid；未配置/未绑定由调用方降级记录。"""
    cfg = await _cfg()
    async with SessionLocal() as db:
        auth = await db.scalar(select(MallUserAuth).where(MallUserAuth.account_id == account_id, MallUserAuth.provider == "wechat_mini", MallUserAuth.status == "on"))
    if not auth:
        raise DomainError("WECHAT_NOT_BOUND", "账号未绑定小程序 openid", 409)
    template_id = str(cfg.get("mnp.subscribe_template_id") or "")
    if cfg.get("mnp.mock"):
        return {"provider_msg_id": f"mock-wx-{int(time.time())}", "mock": True}
    if not cfg.get("mnp.appid") or not cfg.get("mnp.secret"):
        raise DomainError("WECHAT_MINI_NOT_CONFIGURED", "小程序 AppID/Secret 未配置", 503)
    if not template_id:
        raise DomainError("WECHAT_MINI_NOT_CONFIGURED", "未配置订阅消息模板 ID", 503)
    token = await _access_token(cfg)
    payload = {
        "touser": auth.openid, "template_id": template_id, "page": page or "pages/index/index",
        "data": {"thing1": {"value": title[:20]}, "thing2": {"value": content[:20]}},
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
    """小程序发货信息同步：仅在显式开启且配置为 mock 时成功，其余给出明确未接入错误。"""
    if not await mall_settings.feature_enabled("wechat_ship_sync"):
        raise DomainError("MALL_FEATURE_DISABLED", "小程序发货信息同步未开启", 409)
    cfg = await _cfg()
    if not cfg.get("mnp.ship_sync_enabled"):
        raise DomainError("WECHAT_SHIP_SYNC_DISABLED", "小程序发货信息同步未启用", 409)
    if not cfg.get("mnp.mock"):
        raise DomainError("WECHAT_SHIP_SYNC_NOT_IMPLEMENTED", "真实小程序发货信息同步需要支付 transaction_id，当前未接入", 503)
    return {"provider_msg_id": f"mock-ship-{order.order_no}", "mock": True, "tracking_no": order.logistics_no or ""}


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
    "bind_mini", "mini_binding", "miniapp_code_to_session", "oa_handle", "oa_signature",
    "send_subscribe_message", "status", "sync_shipping_info", "unbind_mini",
]
