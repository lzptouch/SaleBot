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

from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Order, OrderItem, Payment
from app.modules.mall import states
from app.modules.mall.models import AccountBalance, MallRefundRequest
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
    "approved": {"received", "refunded", "rejected"},
    "received": {"refunded"},
    "rejected": set(),
    "cancelled": set(),
    "refunded": set(),
}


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
                logistics_no=str(payload.get("logistics_no") or "")[:64] if rtype == "return_refund" else "",
            )
            db.add(request)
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


async def review_request(request_id: str, action: str, note: str = "") -> dict[str, Any]:
    """管理端审核：approve（仅退款可直接执行退款）/ reject。"""
    if action not in {"approve", "reject"}:
        raise DomainError("VALIDATION_ERROR", "action 只能是 approve / reject", 422)
    async with SessionLocal() as db:
        async with db.begin():
            request = await _transition(db, request_id, "approved" if action == "approve" else "rejected")
            request.operator_note = note[:255]
            if action == "approve":
                request.approved_at = utcnow()
                if request.type == "refund_only":
                    await _execute_refund(db, request)
            await db.flush()
            return model_dict(request)


async def confirm_receipt(request_id: str, note: str = "") -> dict[str, Any]:
    """退货退款：确认收到退货后执行退款。"""
    async with SessionLocal() as db:
        async with db.begin():
            request = await _transition(db, request_id, "received")
            request.operator_note = note[:255] or request.operator_note
            await _execute_refund(db, request)
            await db.flush()
            return model_dict(request)


async def _execute_refund(db, request: MallRefundRequest) -> None:
    order = await db.get(Order, request.order_id)
    if not order:
        raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
    request.status = "refunded"
    request.refunded_at = utcnow()
    amount = money(request.amount)
    order.refunded_amount = money(money(order.refunded_amount or 0) + amount)

    payment = await db.scalar(
        select(Payment).where(Payment.order_id == order.id, Payment.status == "success").order_by(Payment.paid_at.desc()).limit(1)
    )
    if order.pay_method == "balance" and payment:
        balance = await db.scalar(select(AccountBalance).where(AccountBalance.account_id == order.account_id))
        if not balance:
            balance = AccountBalance(account_id=order.account_id)
            db.add(balance)
            await db.flush()
        balance.balance = money(balance.balance) + amount
        # 原路退回：原支付流水标记 refunded，另记一条退款流水留痕
        payment.status = "refunded"
        payment.refunded_at = utcnow()
    db.add(
        Payment(
            id=gen_id("pay"),
            payment_no=f"RF{request.refund_no}",
            order_id=order.id,
            order_no=order.order_no,
            account_id=order.account_id,
            amount=amount,
            method=order.pay_method or "mock",
            channel="refund",
            status="refunded",
            idempotency_key=f"refund:{request.id}",
            paid_at=utcnow(),
            refunded_at=utcnow(),
            raw_payload={"partial_of": payment.id if payment else "", "refund_no": request.refund_no},
        )
    )
    await db.flush()


__all__ = [
    "REFUND_TYPES",
    "create_request",
    "cancel_request",
    "my_requests",
    "list_requests_admin",
    "review_request",
    "confirm_receipt",
]
