"""P2 部分退款与退货：售后单独立子状态机，不回退订单主状态。

状态流转：
    applied → approved → refunded（仅退款直接执行）
    applied → approved → received（退货退款确认收货）→ refunded
    applied → rejected / cancelled（终态）

金额纪律：
- 单笔售后金额不超过所属明细行实付小计；明细行累计售后不超过该行走款总额；
- 退款执行：余额支付原路退回钱包；其它通道记录退款流水（payment.status=refunded，
  raw_payload 记 partial_of 指向原支付流水）；
- 订单主状态与漏斗口径不回退，仅累计 `order.refunded_amount`。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update

from app.bootstrap.models import Order, OrderItem, Payment, Product
from app.modules.mall import states, wallet
from app.modules.mall.models import MallRefundOrder, MallRefundRequest, MallUserCoupon, ProductSku
from app.modules.mall.money import money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

AUTO_RULE_KEY = "mall_refund_auto"
DEFAULT_AUTO_RULE: dict[str, Any] = {"enabled": False, "max_amount": 50.0}


async def get_auto_rule() -> dict[str, Any]:
    """W3-6 退款自动审批规则（SystemConfig 存储，默认关闭）。"""
    import json as _json

    from app.bootstrap.models import SystemConfig

    rule = dict(DEFAULT_AUTO_RULE)
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, AUTO_RULE_KEY)
    if row and row.config_value:
        try:
            stored = _json.loads(row.config_value)
            if isinstance(stored, dict):
                rule["enabled"] = bool(stored.get("enabled", False))
                rule["max_amount"] = float(stored.get("max_amount", 50.0))
        except (ValueError, TypeError):
            import logging

            logging.getLogger("mall.refund").warning("auto rule config parse failed, fallback default")
    rule["max_amount"] = max(0.0, min(10000.0, rule["max_amount"]))
    return rule


async def save_auto_rule(payload: dict[str, Any], actor_id: str) -> dict[str, Any]:
    import json as _json

    from app.bootstrap.models import SystemConfig

    rule = {"enabled": bool(payload.get("enabled", False)), "max_amount": max(0.0, min(10000.0, float(payload.get("max_amount", 50.0))))}
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, AUTO_RULE_KEY)
            if row is None:
                row = SystemConfig(config_key=AUTO_RULE_KEY, config_value="", category="mall", description="退款自动审批规则（小额仅退款）")
                db.add(row)
            row.config_value = _json.dumps(rule, ensure_ascii=False)
            await db.flush()
    from app.platform.audit.service import audit

    await audit(actor_id, "admin", "mall.refund_auto_rule.update", "system_config", AUTO_RULE_KEY, after=rule)
    return rule


async def _get_order(order_id: str) -> Order | None:
    async with SessionLocal() as db:
        return await db.get(Order, order_id)

REFUND_TYPES = {"refund_only", "return_refund"}
# 售后单子状态机
TRANSITIONS: dict[str, set[str]] = {
    "applied": {"approved", "rejected", "cancelled"},
    "approved": {"received", "refunded", "rejected", "receipt_rejected"},
    "received": {"refunded"},
    "rejected": set(),
    "cancelled": set(),
    "receipt_rejected": set(),
    "refunded": set(),
}
#: 可再次申请的原始终态
REAPPLY_STATUSES = {"rejected", "cancelled", "receipt_rejected"}


def _assert(target: str, current: str) -> None:
    if target not in TRANSITIONS.get(current, set()):
        raise DomainError("MALL_REFUND_INVALID_TRANSITION", f"售后单状态不能从 {current} 变更为 {target}", 409, {"current": current, "target": target})


def _gen_refund_no() -> str:
    return f"RF{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}"


async def create_request(account_id: str, order_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """用户发起售后：仅退款 / 退货退款，按订单明细行。"""
    order_item_id = str(payload.get("order_item_id") or "").strip()
    rtype = str(payload.get("type") or "refund_only")
    reason = str(payload.get("reason") or "").strip()
    amount = money(payload.get("amount"))
    if rtype not in REFUND_TYPES:
        raise DomainError("VALIDATION_ERROR", "售后类型只能是 refund_only / return_refund", 422)
    if not reason:
        raise DomainError("VALIDATION_ERROR", "请填写售后原因", 422)
    if amount <= 0:
        raise DomainError("VALIDATION_ERROR", "退款金额必须大于 0", 422)
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or order.account_id != account_id:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.status not in {states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED}:
                raise DomainError("MALL_REFUND_NOT_ALLOWED", "当前订单状态不支持售后", 409)
            item = await db.get(OrderItem, order_item_id) if order_item_id else None
            if not item or item.order_id != order.id:
                raise DomainError("VALIDATION_ERROR", "订单明细不存在", 404)
            active = await db.scalar(
                select(MallRefundRequest.id).where(
                    MallRefundRequest.order_item_id == item.id,
                    MallRefundRequest.status.in_(["applied", "approved", "received"]),
                )
            )
            if active:
                raise DomainError("MALL_REFUND_ACTIVE_EXISTS", "该商品已有进行中的售后申请", 409)
            refunded_so_far = money(
                await db.scalar(
                    select(func.coalesce(func.sum(MallRefundRequest.amount), 0)).where(
                        MallRefundRequest.order_item_id == item.id,
                        MallRefundRequest.status != "cancelled",
                        MallRefundRequest.status != "rejected",
                    )
                )
            )
            if money(refunded_so_far + amount) > money(item.subtotal):
                raise DomainError("MALL_REFUND_AMOUNT_EXCEEDED", "退款金额超过该商品可退余额", 409)
            quantity = int(payload.get("quantity") or item.quantity or 1)
            if quantity < 1 or quantity > int(item.quantity or 1):
                raise DomainError("VALIDATION_ERROR", "退货数量超出订单明细数量", 422)
            evidence = payload.get("evidence_images")
            if evidence is not None:
                if not isinstance(evidence, list) or len(evidence) > 9:
                    raise DomainError("VALIDATION_ERROR", "凭证图片最多 9 张且需为数组", 422)
                evidence = [str(url)[:1024] for url in evidence if str(url).strip()]
            request = MallRefundRequest(
                id=gen_id("refd"),
                refund_no=_gen_refund_no(),
                order_id=order.id,
                order_item_id=item.id,
                account_id=account_id,
                type=rtype,
                amount=amount,
                reason=reason[:255],
                status="applied",
                quantity=quantity,
                evidence_images=evidence,
                logistics_no=str(payload.get("logistics_no") or payload.get("return_tracking_no") or "")[:64] if rtype == "return_refund" else "",
                return_company_code=str(payload.get("return_company_code") or payload.get("company_code") or "").upper()[:32] if rtype == "return_refund" else "",
                return_tracking_no=str(payload.get("return_tracking_no") or payload.get("logistics_no") or "")[:64] if rtype == "return_refund" else "",
            )
            db.add(request)
            await db.flush()
            from app.modules.mall import after_sale

            await after_sale.add_after_sale_log(db, request.id, "applied", note=reason, operator_id=account_id, operator_role="user", detail={"type": rtype, "amount": float(amount), "quantity": quantity})
            await db.flush()
            result = model_dict(request)
    # W3-6 退款自动化：满足规则的小额仅退款自动审批（不阻塞主链路，失败仅记录）
    try:
        rule = await get_auto_rule()
        if rule.get("enabled") and request.type == "refund_only" and money(request.amount) <= money(rule.get("max_amount", 0)):
            order = await _get_order(request.order_id)
            if order is not None and order.status == states.ORDER_PAID:
                approved = await review_request(request.id, "approve", "auto_approve:金额在自动审批阈值内")
                from app.platform.audit.service import audit
                from app.shared import outbox

                result = approved
                await audit("system", "system", "mall.refund_auto_approve", "mall_refund_request", request.id, after={"amount": str(request.amount), "order_no": order.order_no})
                await outbox.publish_safe("mall.refund_auto_approved", {"refund_no": request.refund_no, "amount": str(request.amount)}, dedup_key=f"refund-auto:{request.id}")
    except Exception as exc:  # noqa: BLE001 - 自动审批失败不回滚用户申请
        import logging

        logging.getLogger("mall.refund").warning("auto approve failed refund=%s: %s", request.id, exc)
    return result


async def cancel_request(account_id: str, request_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.get(MallRefundRequest, request_id)
            if not request or request.account_id != account_id:
                raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
            _assert("cancelled", request.status)
            request.status = "cancelled"
            from app.modules.mall import after_sale

            await after_sale.add_after_sale_log(db, request.id, "cancelled", note="用户取消售后申请", operator_id=account_id, operator_role="user")
            await db.flush()
            return model_dict(request)


async def my_requests(account_id: str, *, order_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallRefundRequest).where(MallRefundRequest.account_id == account_id)
        if order_id:
            stmt = stmt.where(MallRefundRequest.order_id == order_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(stmt.order_by(MallRefundRequest.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
        ).scalars().all()
        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def list_requests_admin(*, status: str = "", order_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    async with SessionLocal() as db:
        stmt = select(MallRefundRequest)
        if status:
            stmt = stmt.where(MallRefundRequest.status == status)
        if order_id:
            stmt = stmt.where(MallRefundRequest.order_id == order_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(stmt.order_by(MallRefundRequest.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
        ).scalars().all()
        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def _transition(db, request_id: str, target: str) -> MallRefundRequest:
    request = await db.get(MallRefundRequest, request_id)
    if not request:
        raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
    _assert(target, request.status)
    request.status = target
    return request


async def review_request(request_id: str, action: str, note: str = "", *, actor_id: str = "admin", actor_role: str = "admin") -> dict[str, Any]:
    """管理端审核：approve（仅退款直接执行退款，失败保留 approved 待重试）/ reject。"""
    if action not in {"approve", "reject"}:
        raise DomainError("VALIDATION_ERROR", "action 只能是 approve / reject", 422)
    from app.modules.mall import after_sale

    async with SessionLocal() as db:
        async with db.begin():
            request = await _transition(db, request_id, "approved" if action == "approve" else "rejected")
            request.operator_note = note[:255]
            if action == "approve":
                request.approved_at = utcnow()
                await after_sale.add_after_sale_log(db, request.id, "approved", note=note, operator_id=actor_id, operator_role=actor_role)
                if request.type == "refund_only":
                    await _attempt_refund(db, request, actor_id=actor_id, actor_role=actor_role)
            else:
                await after_sale.add_after_sale_log(db, request.id, "rejected", note=note, operator_id=actor_id, operator_role=actor_role)
            await db.flush()
            return model_dict(request)


async def confirm_receipt(request_id: str, note: str = "", *, actor_id: str = "admin", actor_role: str = "admin") -> dict[str, Any]:
    """退货退款：确认收到退货后执行退款（失败保留 received 并记录失败流水，可重试）。"""
    from app.modules.mall import after_sale

    async with SessionLocal() as db:
        async with db.begin():
            request = await _transition(db, request_id, "received")
            request.operator_note = note[:255] or request.operator_note
            await after_sale.add_after_sale_log(db, request.id, "received", note=note, operator_id=actor_id, operator_role=actor_role)
            await _attempt_refund(db, request, actor_id=actor_id, actor_role=actor_role)
            await db.flush()
            return model_dict(request)


async def _channel_refund(order: Order, payment: Payment | None, amount: Any, refund_no: str) -> dict[str, Any]:
    """渠道退款适配：余额已由钱包退回；真实微信支付提交原路退款；其余开发沙箱渠道走模拟成功。

    抛异常表示渠道退款失败，调用方记录 failed 流水后可重试，不会重复入账。
    """
    if order.pay_method == "wechat_pay" or (payment is not None and payment.channel == "wechat_pay"):
        from app.modules.mall import wechat_pay

        if payment is None or not payment.provider_txn_id:
            raise DomainError("MALL_PAYMENT_NOT_FOUND", "原微信支付流水不存在，无法退款", 409)
        result = await wechat_pay.get_client().create_refund(
            out_refund_no=refund_no,
            out_trade_no=order.order_no,
            refund_fen=wechat_pay.money_to_fen(amount),
            total_fen=wechat_pay.money_to_fen(payment.amount),
            reason="SaleBot售后退款",
        )
        status = str(result.get("status") or "").upper()
        refund_id = str(result.get("refund_id") or "")
        if status == "SUCCESS":
            return {"success": True, "channel_refund_no": refund_id or refund_no, "amount": str(money(amount)), "status": status}
        if status in {"PROCESSING", ""}:
            return {
                "success": True,
                "pending": True,
                "channel_refund_no": refund_id or refund_no,
                "amount": str(money(amount)),
                "status": status or "PROCESSING",
            }
        return {"success": False, "message": str(result.get("message") or f"微信退款状态异常：{status}")}
    return {"success": True, "channel_refund_no": f"SANDBOX-{refund_no}", "amount": str(money(amount)), "order_no": order.order_no}


async def _restore_returned_stock(db, order: Order, request: MallRefundRequest) -> None:
    """退货入库回补库存（仅 return_refund 收货后执行）：按明细/数量，来源活动订单不重复回补普通库存。"""
    from app.modules.mall import catalog

    if order.source in {"seckill", "team"}:
        return
    item = await db.get(OrderItem, request.order_item_id) if request.order_item_id else None
    if not item:
        return
    qty = max(1, min(int(request.quantity or item.quantity or 1), int(item.quantity or 1)))
    if item.sku_id:
        await db.execute(
            update(ProductSku).where(ProductSku.id == item.sku_id).values(stock=ProductSku.stock + qty, sold=ProductSku.sold - qty)
        )
    else:
        await db.execute(
            update(Product).where(Product.id == item.product_id).values(stock=Product.stock + qty, sales=Product.sales - qty)
        )
    await catalog.sync_product_aggregate(db, item.product_id)


async def _refresh_refund_projection(db, order: Order, request: MallRefundRequest) -> None:
    """维护订单退款投影；全部明细退完后订单置 refunded 并回补已用券/已抵扣积分。"""
    from app.modules.mall import points as points_engine

    items = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
    fully_refunded = bool(items)
    for item in items:
        refunded = money(
            await db.scalar(
                select(func.coalesce(func.sum(MallRefundRequest.amount), 0)).where(
                    MallRefundRequest.order_item_id == item.id,
                    MallRefundRequest.status == "refunded",
                )
            )
        )
        if refunded < money(item.subtotal):
            fully_refunded = False
            break
    if fully_refunded:
        order.refund_status = "full"
        if states.can_transition(order.status, states.ORDER_REFUNDED):
            order.status = states.ORDER_REFUNDED
            if order.user_coupon_id:
                original = await db.get(MallUserCoupon, order.user_coupon_id)
                now = utcnow()
                if original and (original.expire_at is None or original.expire_at > now):
                    result = await db.execute(
                        update(MallUserCoupon)
                        .where(MallUserCoupon.id == order.user_coupon_id, MallUserCoupon.status == "used")
                        .values(status="unused", order_id="", used_at=None)
                    )
                    if result.rowcount:
                        from app.modules.mall import after_sale as _after_sale

                        await _after_sale.add_after_sale_log(db, request.id, "coupon_restored", note="整单退完后回补优惠券", detail={"user_coupon_id": order.user_coupon_id})
            if int(order.points_used or 0) > 0:
                try:
                    await points_engine.grant(
                        order.account_id, int(order.points_used), reason="aftersale_restore", ref_id=f"aftersale_restore:{order.id}"
                    )
                except Exception:  # noqa: BLE001 - 积分回补失败不影响退款主链路，幂等键可重放
                    import logging

                    logging.getLogger("mall.refund").warning("points restore failed order=%s", order.id)
    elif money(order.refunded_amount or 0) > 0:
        order.refund_status = "partial"


async def _attempt_refund(db, request: MallRefundRequest, *, existing: MallRefundOrder | None = None, actor_id: str = "admin", actor_role: str = "admin") -> MallRefundOrder | None:
    """执行/重试一次退款：先建/复用退款流水，渠道失败只标记 failed 不抛错，成功才推进售后与订单金额。

    幂等：退款流水 request_id 幂等键唯一 + 钱包 ref_id 幂等 + 售后单状态已 refunded 时直接返回。
    """
    from app.modules.mall import after_sale

    order = await db.get(Order, request.order_id)
    if not order:
        raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
    refund_order = existing or await db.scalar(select(MallRefundOrder).where(MallRefundOrder.request_id == request.id))
    if request.status == "refunded":
        if refund_order and refund_order.status != "success":
            refund_order.status = "success"
        return refund_order
    if request.status not in {"approved", "received"}:
        raise DomainError("MALL_REFUND_INVALID_TRANSITION", f"售后单状态 {request.status} 不可退款", 409)
    amount = money(request.amount)
    payment = None
    if refund_order and refund_order.payment_id:
        payment = await db.get(Payment, refund_order.payment_id)
    if payment is None:
        payment = await db.scalar(
            select(Payment).where(Payment.order_id == order.id, Payment.status == "success", Payment.channel != "refund").order_by(Payment.paid_at.desc()).limit(1)
        )
    if refund_order is None:
        refund_order = MallRefundOrder(
            refund_no=_gen_refund_no(), request_id=request.id, order_id=order.id,
            payment_id=payment.id if payment else "", account_id=order.account_id, amount=amount,
            channel=order.pay_method or (payment.method if payment else "") or "mock",
            status="processing", idempotency_key=f"refund:{request.id}",
        )
        db.add(refund_order)
        await db.flush()
    refund_order.attempts = int(refund_order.attempts or 0) + 1
    refund_order.status = "processing"
    refund_order.failure_reason = ""
    try:
        if order.pay_method == "balance" and amount > 0:
            await wallet.apply_balance_change(
                db, order.account_id, amount, reason="refund", ref_id=f"refund:{request.id}",
            )
        channel_result = await _channel_refund(order, payment, amount, refund_order.refund_no)
        if channel_result.get("pending"):
            refund_order.status = "processing"
            refund_order.channel_refund_no = str(channel_result.get("channel_refund_no") or "")[:128]
            refund_order.next_retry_at = utcnow() + timedelta(minutes=2)
            refund_order.raw_payload = {
                "order_no": order.order_no,
                "amount": str(amount),
                "channel": channel_result.get("status") or "PROCESSING",
            }
            await after_sale.add_after_sale_log(
                db,
                request.id,
                "refund_processing",
                note="微信退款已提交，等待渠道结果",
                operator_id=actor_id,
                operator_role=actor_role,
                detail={"refund_order_id": refund_order.id},
            )
            await db.flush()
            return refund_order
        if not channel_result.get("success", True):
            raise RuntimeError(str(channel_result.get("message") or "渠道退款失败"))
    except Exception as exc:  # noqa: BLE001 - 渠道失败保留售后状态并记录流水等待重试
        refund_order.status = "failed"
        refund_order.failure_reason = str(exc)[:255] or "渠道退款失败"
        refund_order.next_retry_at = utcnow() + timedelta(minutes=5)
        await after_sale.add_after_sale_log(db, request.id, "refund_failed", note=refund_order.failure_reason, operator_id=actor_id, operator_role=actor_role, detail={"refund_order_id": refund_order.id})
        await db.flush()
        return refund_order
    return await _finalize_refund(
        db,
        order=order,
        payment=payment,
        request=request,
        refund_order=refund_order,
        amount=amount,
        actor_id=actor_id,
        actor_role=actor_role,
        channel_result=channel_result,
        was_received=request.status == "received",
    )


async def _finalize_refund(
    db: Any,
    *,
    order: Order,
    payment: Payment | None,
    request: MallRefundRequest,
    refund_order: MallRefundOrder,
    amount: Any,
    actor_id: str,
    actor_role: str,
    channel_result: dict[str, Any],
    was_received: bool,
) -> MallRefundOrder:
    """渠道确认退款成功后，原子推进售后、订单金额与退款流水投影。"""
    from app.modules.mall import after_sale, distribution, fulfillment

    refund_order.status = "success"
    refund_order.channel_refund_no = str(channel_result.get("channel_refund_no") or "")[:128]
    refund_order.next_retry_at = None
    refund_order.raw_payload = {"order_no": order.order_no, "amount": str(amount)}
    request.status = "refunded"
    request.refunded_at = utcnow()
    order.refunded_amount = money(money(order.refunded_amount or 0) + amount)
    if payment:
        payment.status = "refunded"
        payment.refunded_at = utcnow()
    legacy = await db.scalar(select(Payment.id).where(Payment.idempotency_key == f"refund:{request.id}"))
    if legacy is None:
        db.add(
            Payment(
                id=gen_id("pay"), payment_no=f"RF{request.refund_no}", order_id=order.id,
                order_no=order.order_no, account_id=order.account_id, amount=amount,
                method=order.pay_method or "mock", channel="refund", status="refunded",
                idempotency_key=f"refund:{request.id}", paid_at=utcnow(), refunded_at=utcnow(),
                raw_payload={"partial_of": payment.id if payment else "", "refund_no": request.refund_no},
            )
        )
    if request.type == "return_refund" and was_received:
        await _restore_returned_stock(db, order, request)
    await distribution.on_order_refunded(db, order, request)
    await _refresh_refund_projection(db, order, request)
    fulfillment.add_order_log(
        db, order.id, "refunded", f"售后退款成功：{amount}", actor_id=actor_id, actor_role=actor_role,
        detail={"request_id": request.id, "refund_no": refund_order.refund_no, "amount": float(amount)},
    )
    await after_sale.add_after_sale_log(db, request.id, "refunded", note=f"退款成功 {amount}", operator_id=actor_id, operator_role=actor_role, detail={"refund_order_id": refund_order.id, "amount": float(amount)})
    await db.flush()
    return refund_order


async def settle_wechat_refund_callback(
    out_refund_no: str,
    refund_status: str,
    *,
    channel_refund_no: str = "",
    amount: Any = None,
) -> dict[str, Any]:
    """处理微信退款异步结果；仅渠道 SUCCESS 才推进售后为已退款。"""
    from app.modules.mall import after_sale

    status = str(refund_status or "").upper()
    async with SessionLocal() as db:
        async with db.begin():
            refund_order = await db.scalar(
                select(MallRefundOrder).where(MallRefundOrder.refund_no == out_refund_no).with_for_update()
            )
            if refund_order is None:
                return {"ignored": True, "refund_no": out_refund_no}
            if refund_order.status == "success":
                return {"idempotent": True, "refund_no": out_refund_no, "status": "success"}
            request = await db.get(MallRefundRequest, refund_order.request_id)
            order = await db.get(Order, refund_order.order_id)
            if request is None or order is None:
                raise DomainError("MALL_REFUND_NOT_FOUND", "退款单或订单不存在", 404)
            if amount is not None and money(amount) != money(refund_order.amount):
                raise DomainError("MALL_REFUND_AMOUNT_MISMATCH", "退款回调金额与退款单不一致", 409)
            if status == "SUCCESS":
                if refund_order.status != "processing":
                    raise DomainError("MALL_REFUND_INVALID", f"退款流水状态为 {refund_order.status}，不可确认", 409)
                payment = await db.get(Payment, refund_order.payment_id) if refund_order.payment_id else None
                completed = await _finalize_refund(
                    db,
                    order=order,
                    payment=payment,
                    request=request,
                    refund_order=refund_order,
                    amount=money(refund_order.amount),
                    actor_id="system",
                    actor_role="system",
                    channel_result={"channel_refund_no": channel_refund_no or refund_order.channel_refund_no},
                    was_received=request.status == "received",
                )
                return {"refund_no": out_refund_no, "status": completed.status, "idempotent": False}
            if status in {"ABNORMAL", "CLOSED"}:
                refund_order.status = "failed"
                refund_order.failure_reason = f"微信退款状态：{status}"
                refund_order.next_retry_at = utcnow() + timedelta(minutes=5)
                await after_sale.add_after_sale_log(
                    db,
                    request.id,
                    "refund_failed",
                    note=refund_order.failure_reason,
                    operator_id="system",
                    operator_role="system",
                    detail={"refund_order_id": refund_order.id, "refund_status": status},
                )
                return {"refund_no": out_refund_no, "status": "failed"}
            return {"refund_no": out_refund_no, "status": status.lower()}


async def _execute_refund(db, request: MallRefundRequest) -> None:
    """兼容团队失败自动退款等既有调用：执行退款（失败只记录流水，不抛错）。"""
    await _attempt_refund(db, request, actor_id="system", actor_role="system")


__all__ = [
    "REFUND_TYPES",
    "REAPPLY_STATUSES",
    "TRANSITIONS",
    "_attempt_refund",
    "cancel_request",
    "confirm_receipt",
    "create_request",
    "list_requests_admin",
    "my_requests",
    "review_request",
]
