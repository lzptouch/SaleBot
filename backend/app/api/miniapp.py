"""微信小程序渠道接口：启动配置、真实微信支付与支付结果查询。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import select

from app.bootstrap.models import Account, Order, Payment
from app.modules.mall import checkout, content_security, refund, wechat, wechat_pay
from app.modules.mall import settings as mall_settings
from app.platform.identity import wechat_mini
from app.platform.identity.auth import current_account
from app.shared.config import settings
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/miniapp", tags=["微信小程序"])


def _require_mobile_session(request: Request) -> dict[str, Any]:
    session = getattr(request.state, "session", None) or {}
    if session.get("kind") != "mobile_access":
        raise DomainError("AUTH_REQUIRED", "请先登录小程序", 401)
    return session


def _require_user(account: Account) -> None:
    if account.primary_role != "user":
        raise DomainError("MOBILE_USER_ONLY", "该账号不能登录用户小程序", 403)


@router.get("/bootstrap")
async def bootstrap() -> dict[str, Any]:
    """小程序启动配置；不返回任何商户密钥或敏感绑定信息。"""
    methods = await mall_settings.get_pay_methods(scene="order", enabled_only=True)
    if settings.env == "prod":
        methods = [item for item in methods if item.get("code") not in {"mock", "wechat", "alipay"}]
    payment_items = []
    for item in methods:
        if item.get("code") == "wechat_pay" and not wechat_pay.is_configured():
            continue
        payment_items.append(item)
    mini_status = await wechat.status()
    login_mock = bool(mini_status["miniapp"].get("mock")) and settings.env != "prod"
    return ok(
        {
            "channel": "wechat_mini",
            "wechat_login": {
                "enabled": login_mock or bool(mini_status["miniapp"].get("configured")),
                "mock": login_mock,
            },
            "wechat_pay": {
                "available": wechat_pay.is_configured(),
                "method": "wechat_pay",
            },
            "pay_methods": payment_items,
            "subscribe_templates": await wechat.list_subscribe_templates(),
            "open_registration": False,
        }
    )


@router.get("/subscribe/templates")
async def subscribe_templates(scene: str = "", account: Account = Depends(current_account)) -> dict[str, Any]:
    """当前账号可请求的订阅消息场景模板。

    模板 ID 由服务端统一下发，客户端不硬编码；客户端在用户完成相关动作后，
    仅在用户点击事件中调用 ``wx.requestSubscribeMessage``。
    """
    templates = await wechat.list_subscribe_templates()
    if scene:
        templates = {scene: templates[scene]} if scene in templates else {}
    return ok({"items": templates})


@router.post("/subscribe/authorizations")
async def subscribe_authorization(payload: dict[str, Any], account: Account = Depends(current_account)) -> dict[str, Any]:
    """记录客户端 ``requestSubscribeMessage`` 的一次性授权结果（仅用于观测）。"""
    return ok(await wechat.record_subscribe_authorization(account.id, payload.get("results")))


@router.get("/security/notify")
async def content_security_verify_url(
    signature: str = "",
    timestamp: str = "",
    nonce: str = "",
    echostr: str = "",
) -> PlainTextResponse:
    """小程序消息推送服务器配置 URL 校验；未通过签名/时间窗校验时拒绝。"""
    await content_security.verify_callback_url(signature, timestamp, nonce)
    return PlainTextResponse(echostr or "")


@router.post("/security/notify")
async def content_security_notify(
    request: Request,
    signature: str = "",
    timestamp: str = "",
    nonce: str = "",
    msg_signature: str = "",
    encrypt_type: str = "",
) -> PlainTextResponse:
    """微信图片内容安全异步结果。验签/时间窗通过后幂等更新，失败返回非 2xx 由微信重试。"""
    body = (await request.body()).decode("utf-8", "replace")
    await content_security.handle_media_check_callback(
        body,
        signature=signature,
        timestamp=timestamp,
        nonce=nonce,
        msg_signature=msg_signature,
        encrypt_type=encrypt_type,
    )
    return PlainTextResponse("success")


@router.get("/security/checks/{check_id}")
async def content_security_check(
    check_id: str,
    account: Account = Depends(current_account),
) -> dict[str, Any]:
    """查询本人图片/文本安全检查状态，不返回待投递上下文中的正文。"""
    return ok(await content_security.get_check_for_account(check_id, account.id))


@router.post("/orders/{order_id}/pay")
async def pay_order(
    order_id: str,
    request: Request,
    account: Account = Depends(current_account),
) -> dict[str, Any]:
    """当前账号的小程序订单发起微信支付；openid 只取服务端绑定，不接受客户端入参。"""
    _require_mobile_session(request)
    _require_user(account)
    openid = await wechat_mini.active_openid(account.id)
    result = await checkout.pay_order(
        account.id,
        order_id,
        method="wechat_pay",
        payer_openid=openid,
    )
    return ok(result)


async def _order_for_account(order_id: str, account_id: str) -> Order:
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
    if order is None or order.account_id != account_id:
        raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
    return order


async def _validate_transaction(transaction: dict[str, Any]) -> None:
    config = wechat_pay.config_from_settings()
    if str(transaction.get("appid") or "") != config.appid:
        raise DomainError("WECHAT_PAY_APPID_MISMATCH", "微信支付 AppID 不匹配", 409)
    if str(transaction.get("mchid") or "") != config.mchid:
        raise DomainError("WECHAT_PAY_MCHID_MISMATCH", "微信支付商户号不匹配", 409)


@router.post("/orders/{order_id}/pay/sync")
async def sync_order_payment(
    order_id: str,
    request: Request,
    account: Account = Depends(current_account),
) -> dict[str, Any]:
    """客户端支付后主动查询微信支付结果；不信任 requestPayment 成功回调。"""
    _require_mobile_session(request)
    _require_user(account)
    order = await _order_for_account(order_id, account.id)
    async with SessionLocal() as db:
        current = await db.get(Order, order_id)
        payment = await db.scalar(
            select(Payment).where(
                Payment.order_id == order_id,
                Payment.method == "wechat_pay",
            ).order_by(Payment.created_at.desc())
        )
    if current and current.status in {"paid", "completed"}:
        return ok({"paid": True, "order": {"id": current.id, "status": current.status}})
    if payment is None:
        raise DomainError("MALL_PAYMENT_NOT_FOUND", "尚未发起微信支付", 404)
    client = wechat_pay.get_client()
    transaction = await client.query_transaction(order.order_no)
    await _validate_transaction(transaction)
    trade_state = str(transaction.get("trade_state") or "").upper()
    if trade_state != "SUCCESS":
        return ok({"paid": False, "trade_state": trade_state, "order_id": order_id})
    amount = transaction.get("amount") or {}
    settled = await checkout.settle_gateway_callback(
        order.order_no,
        "wechat_pay",
        str(transaction.get("transaction_id") or ""),
        amount=wechat_pay.fen_to_yuan(int(amount.get("total") or 0)),
    )
    return ok({"paid": True, "trade_state": trade_state, **settled})


@router.post("/wechat/pay/notify")
async def wechat_pay_notify(request: Request) -> JSONResponse:
    """微信支付 v3 回调：独立验签/解密，成功推进订单并幂等应答。"""
    raw_body = await request.body()
    try:
        client = wechat_pay.get_client()
        event = client.verify_and_decrypt(request.headers, raw_body)
        resource = event.get("resource") or {}
        if str(event.get("event_type") or "") != "TRANSACTION.SUCCESS":
            return JSONResponse({"code": "SUCCESS", "message": "成功"})
        if str(resource.get("trade_state") or "").upper() != "SUCCESS":
            return JSONResponse({"code": "SUCCESS", "message": "成功"})
        await _validate_transaction(resource)
        amount = resource.get("amount") or {}
        await checkout.settle_gateway_callback(
            str(resource.get("out_trade_no") or ""),
            "wechat_pay",
            str(resource.get("transaction_id") or ""),
            amount=wechat_pay.fen_to_yuan(int(amount.get("total") or 0)),
        )
    except DomainError as exc:
        status = exc.status if 400 <= exc.status < 500 else 500
        return JSONResponse({"code": "FAIL", "message": exc.message[:256]}, status_code=status)
    return JSONResponse({"code": "SUCCESS", "message": "成功"})


@router.post("/wechat/refund/notify")
async def wechat_refund_notify(request: Request) -> JSONResponse:
    """微信退款异步结果：仅在渠道确认 SUCCESS 后推进售后退款状态。"""
    raw_body = await request.body()
    try:
        client = wechat_pay.get_client()
        event = client.verify_and_decrypt(request.headers, raw_body)
        resource = event.get("resource") or {}
        if str(event.get("event_type") or "") not in {"REFUND.SUCCESS", "REFUND.ABNORMAL", "REFUND.CLOSED"}:
            return JSONResponse({"code": "SUCCESS", "message": "成功"})
        config = wechat_pay.config_from_settings()
        if str(resource.get("mchid") or "") != config.mchid:
            raise DomainError("WECHAT_PAY_MCHID_MISMATCH", "微信退款商户号不匹配", 409)
        amounts = resource.get("amount") or {}
        await refund.settle_wechat_refund_callback(
            str(resource.get("out_refund_no") or ""),
            str(resource.get("refund_status") or ""),
            channel_refund_no=str(resource.get("refund_id") or ""),
            amount=wechat_pay.fen_to_yuan(int(amounts.get("refund") or 0)),
        )
    except DomainError as exc:
        status_code = exc.status if 400 <= exc.status < 500 else 500
        return JSONResponse({"code": "FAIL", "message": exc.message[:256]}, status_code=status_code)
    return JSONResponse({"code": "SUCCESS", "message": "成功"})
