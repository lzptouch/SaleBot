"""阶段 5 售后增强：日志、退货物流、取消、再次申请、拒绝收货与退款流水查询/重试。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Order, OrderItem
from app.modules.mall import states
from app.modules.mall.models import MallAfterSaleLog, MallRefundOrder, MallRefundRequest
from app.modules.mall.money import money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

TERMINAL_REAPPLY_STATUSES = {"rejected", "cancelled", "receipt_rejected"}


_PUSH_TEXT: dict[str, tuple[str, str]] = {
    "approved": ("售后申请已批准", "点击查看后续处理"),
    "rejected": ("售后申请被拒绝", "点击查看商家说明"),
    "received": ("退货已签收", "商家已确认收到退货，正在处理退款"),
    "receipt_rejected": ("退货被拒绝签收", "点击查看商家说明"),
    "refunded": ("退款已完成", "点击查看退款详情"),
}


async def add_after_sale_log(db, request_id: str, action: str, *, note: str = "", operator_id: str = "", operator_role: str = "system", detail: dict[str, Any] | None = None) -> MallAfterSaleLog:
    row_id = gen_id("maslog")
    row = MallAfterSaleLog(
        id=row_id, request_id=request_id, action=action[:32], note=note[:255],
        operator_id=operator_id[:64], operator_role=operator_role[:16], detail=detail,
    )
    db.add(row)
    if action in _PUSH_TEXT and operator_role != "user":
        request = await db.get(MallRefundRequest, request_id)
        if request is not None:
            from app.platform.push import service as mobile_push

            title, body = _PUSH_TEXT[action]
            await mobile_push.enqueue_push(
                account_id=request.account_id,
                category="after_sale",
                title=title,
                body=body,
                deep_link=f"/after-sales/{request.id}",
                dedup_key=f"after-sale:{row_id}",
                db=db,
            )
    return row


async def list_logs(request_id: str) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(select(MallAfterSaleLog).where(MallAfterSaleLog.request_id == request_id).order_by(MallAfterSaleLog.created_at, MallAfterSaleLog.id))
        ).scalars().all()
        return [model_dict(row) for row in rows]


async def get_request_detail(request_id: str, *, account_id: str = "", admin: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        request = await db.get(MallRefundRequest, request_id)
        if not request or (not admin and request.account_id != account_id):
            raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
        order = await db.get(Order, request.order_id)
        logs = (await db.execute(select(MallAfterSaleLog).where(MallAfterSaleLog.request_id == request.id).order_by(MallAfterSaleLog.created_at, MallAfterSaleLog.id))).scalars().all()
        refund_orders = (await db.execute(select(MallRefundOrder).where(MallRefundOrder.request_id == request.id))).scalars().all()
        data = model_dict(request)
        data["amount"] = float(request.amount or 0)
        data["logs"] = [model_dict(row) for row in logs]
        data["refund_orders"] = [model_dict(row) for row in refund_orders]
        if admin and order:
            data["order"] = {
                "id": order.id, "order_no": order.order_no, "status": order.status,
                "pay_amount": float(order.pay_amount or 0), "refunded_amount": float(order.refunded_amount or 0),
                "account_id": order.account_id, "delivery_type": order.delivery_type,
            }
        return data


async def submit_return_logistics(account_id: str, request_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    company = str(payload.get("company_code") or payload.get("return_company_code") or "").strip().upper()[:32]
    tracking = str(payload.get("tracking_no") or payload.get("logistics_no") or "").strip()[:64]
    if not tracking:
        raise DomainError("VALIDATION_ERROR", "请填写退货物流单号", 422)
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.get(MallRefundRequest, request_id)
            if not request or request.account_id != account_id:
                raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
            if request.type != "return_refund":
                raise DomainError("MALL_REFUND_NOT_RETURN", "仅退货退款需要填写退货物流", 409)
            if request.status != "approved":
                raise DomainError("MALL_REFUND_INVALID_TRANSITION", f"当前状态 {request.status} 不能填写退货物流", 409)
            resolved_name = ""
            if company:
                from app.modules.mall.models import MallExpressCompany

                row = await db.scalar(select(MallExpressCompany).where(MallExpressCompany.code == company))
                if row:
                    resolved_name = row.name
                    if row.status != "on":
                        raise DomainError("MALL_EXPRESS_COMPANY_DISABLED", "快递公司已停用", 409)
                else:
                    from app.modules.mall import logistics

                    if company not in logistics.COMPANIES:
                        raise DomainError("MALL_EXPRESS_COMPANY_NOT_FOUND", "快递公司编码不存在", 422)
                    resolved_name = logistics.COMPANIES[company]
            request.return_company_code = company
            request.return_tracking_no = tracking
            request.logistics_no = tracking
            await add_after_sale_log(db, request.id, "return_logistics", note=f"填写退货物流：{resolved_name or company} {tracking}", operator_id=account_id, operator_role="user", detail={"company_code": company, "company_name": resolved_name, "tracking_no": tracking})
            await db.flush()
            return model_dict(request)


async def reject_receipt(request_id: str, note: str = "", actor_id: str = "admin", actor_role: str = "admin") -> dict[str, Any]:
    """管理端拒绝退货收货：approved → receipt_rejected（终态，可再次申请）。"""
    from app.modules.mall import refund

    async with SessionLocal() as db:
        async with db.begin():
            request = await db.get(MallRefundRequest, request_id)
            if not request:
                raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
            if request.type != "return_refund":
                raise DomainError("MALL_REFUND_NOT_RETURN", "仅退货退款可拒绝收货", 409)
            refund._assert("receipt_rejected", request.status)
            request.status = "receipt_rejected"
            request.operator_note = note[:255] or request.operator_note
            await add_after_sale_log(db, request.id, "receipt_rejected", note=note or "拒绝收货", operator_id=actor_id, operator_role=actor_role)
            await db.flush()
            return model_dict(request)


async def reapply_request(account_id: str, request_id: str) -> dict[str, Any]:
    """再次申请：从已拒绝/已取消/拒绝收货的售后单复制出一张新申请单。"""
    from app.modules.mall import refund

    async with SessionLocal() as db:
        async with db.begin():
            old = await db.get(MallRefundRequest, request_id)
            if not old or old.account_id != account_id:
                raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
            if old.status not in TERMINAL_REAPPLY_STATUSES:
                raise DomainError("MALL_REFUND_REAPPLY_NOT_ALLOWED", "仅已拒绝/已取消/拒绝收货的售后单可再次申请", 409)
            order = await db.get(Order, old.order_id)
            if not order or order.account_id != account_id:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.status not in {states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED}:
                raise DomainError("MALL_REFUND_NOT_ALLOWED", "当前订单状态不支持售后", 409)
            active = await db.scalar(
                select(MallRefundRequest.id).where(
                    MallRefundRequest.order_item_id == old.order_item_id,
                    MallRefundRequest.status.in_(["applied", "approved", "received"]),
                )
            )
            if active:
                raise DomainError("MALL_REFUND_ACTIVE_EXISTS", "该商品已有进行中的售后申请", 409)
            refunded_so_far = money(
                await db.scalar(
                    select(func.coalesce(func.sum(MallRefundRequest.amount), 0)).where(
                        MallRefundRequest.order_item_id == old.order_item_id,
                        MallRefundRequest.status == "refunded",
                    )
                )
            )
            item = await db.get(OrderItem, old.order_item_id)
            if not item:
                raise DomainError("VALIDATION_ERROR", "订单明细不存在", 404)
            if money(refunded_so_far + money(old.amount)) > money(item.subtotal):
                raise DomainError("MALL_REFUND_AMOUNT_EXCEEDED", "退款金额超过该商品可退余额", 409)
            new = MallRefundRequest(
                refund_no=refund._gen_refund_no(), order_id=old.order_id, order_item_id=old.order_item_id,
                account_id=account_id, type=old.type, amount=money(old.amount), reason=old.reason,
                status="applied", quantity=old.quantity or 1, evidence_images=old.evidence_images,
                reapplied_from=old.id,
            )
            db.add(new)
            await db.flush()
            await add_after_sale_log(db, new.id, "applied", note=f"再次申请，来源 {old.refund_no}", operator_id=account_id, operator_role="user", detail={"reapplied_from": old.id})
            return model_dict(new)


async def list_refund_orders(*, status: str = "", order_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallRefundOrder)
        if status:
            stmt = stmt.where(MallRefundOrder.status == status)
        if order_id:
            stmt = stmt.where(MallRefundOrder.order_id == order_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(MallRefundOrder.created_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            data["amount"] = float(row.amount or 0)
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def fail_refund_order(refund_order_id: str, reason: str, actor_id: str = "admin", actor_role: str = "admin") -> dict[str, Any]:
    """人工标记退款失败（仅处理中/待处理的流水），供出款/渠道失败处置。"""
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallRefundOrder, refund_order_id)
            if not row:
                raise DomainError("MALL_REFUND_ORDER_NOT_FOUND", "退款流水不存在", 404)
            if row.status == "success":
                raise DomainError("MALL_REFUND_ORDER_INVALID", "已成功的退款流水不能标记失败", 409)
            row.status = "failed"
            row.failure_reason = (reason or "渠道退款失败")[:255]
            await add_after_sale_log(db, row.request_id, "refund_failed", note=row.failure_reason, operator_id=actor_id, operator_role=actor_role, detail={"refund_order_id": row.id})
            await db.flush()
            data = model_dict(row)
            data["amount"] = float(row.amount or 0)
            return data


async def retry_refund_order(refund_order_id: str, actor_id: str = "admin", actor_role: str = "admin") -> dict[str, Any]:
    """重试失败/待处理退款流水：重新走渠道退款，失败流水幂等重放不重复入账。"""
    from app.modules.mall import refund

    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallRefundOrder, refund_order_id)
            if not row:
                raise DomainError("MALL_REFUND_ORDER_NOT_FOUND", "退款流水不存在", 404)
            if row.status == "success":
                data = model_dict(row)
                data["amount"] = float(row.amount or 0)
                return data
            request = await db.get(MallRefundRequest, row.request_id)
            if not request:
                raise DomainError("MALL_REFUND_NOT_FOUND", "售后单不存在", 404)
            if request.status == "refunded":
                row.status = "success"
                await db.flush()
                return model_dict(row)
            await refund._attempt_refund(db, request, existing=row, actor_id=actor_id, actor_role=actor_role)
            await db.flush()
            data = model_dict(row)
            data["amount"] = float(row.amount or 0)
            return data


async def retry_pending_refunds(limit: int = 20) -> dict[str, Any]:
    """任务：重试到期的失败/待处理退款流水。"""
    from app.modules.mall import refund

    now = utcnow()
    retried = succeeded = failed = 0
    async with SessionLocal() as db:
        async with db.begin():
            rows = (
                await db.execute(
                    select(MallRefundOrder).where(
                        MallRefundOrder.status.in_(["pending", "failed", "processing"]),
                        (MallRefundOrder.next_retry_at.is_(None)) | (MallRefundOrder.next_retry_at <= now),
                    ).limit(limit)
                )
            ).scalars().all()
            for row in rows:
                request = await db.get(MallRefundRequest, row.request_id)
                if not request:
                    continue
                retried += 1
                await refund._attempt_refund(db, request, existing=row, actor_id="system", actor_role="system")
                if row.status == "success":
                    succeeded += 1
                else:
                    failed += 1
    return {"retried": retried, "succeeded": succeeded, "failed": failed}


__all__ = [
    "add_after_sale_log", "fail_refund_order", "get_request_detail", "list_logs", "list_refund_orders",
    "reapply_request", "reject_receipt", "retry_pending_refunds", "retry_refund_order",
    "submit_return_logistics",
]
