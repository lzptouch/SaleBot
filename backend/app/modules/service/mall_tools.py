"""客服域商城工具：售后会话中查询用户自己的订单 / 退款进度，产出只读卡片。

跨域边界纪律：本模块只**读取**商城域快照（订单、支付流水），绝不写商城表；
卡片返回前统一走 `json_value` 兜底（Decimal / datetime 不可 JSON 序列化，
教训见商城域文档 §5.4——跨域读对方域字段时，类型转换责任在读取方）。

查不到数据返回空列表（机器人走通用兜底话术），不抛错打断会话。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.bootstrap.models import Order
from app.modules.mall import states
from app.modules.mall.models import Payment
from app.shared.db import SessionLocal
from app.shared.serialization import json_value

# 触发订单工具查询的客服意图
ORDER_INTENTS = {"shipping", "refund", "complaint", "order"}
# 触发订单工具查询的关键词（意图之外再兜一层，意图分类可能漏判）
ORDER_WORDS = ("订单", "物流", "快递", "发货", "退款", "退货", "到哪", "什么时候到", "收到货")


def _order_card(order: Order, payments: list[Payment]) -> dict[str, Any]:
    latest = payments[0] if payments else None
    # 物流状态（mock / 快递 100 同一口径），客服回答物流问题的事实来源
    logistics_status = ""
    if order.shipped_at or order.status == states.ORDER_COMPLETED:
        from app.modules.mall import logistics

        logistics_status = logistics.current_status(order)
    return {
        "kind": "order",
        "order_id": order.id,
        "order_no": order.order_no,
        "status": order.status,
        "status_label": states.ORDER_STATUS_LABELS.get(order.status, order.status),
        "pay_amount": float(order.pay_amount or order.total_amount or 0),
        "pay_method": order.pay_method or "",
        "logistics_no": order.logistics_no or "",
        "logistics_status": logistics_status,
        "shipped_at": order.shipped_at,
        "paid_at": order.paid_at,
        "created_at": order.created_at,
        "refund_status": ("refunded" if order.status == states.ORDER_REFUNDED else (latest.status if latest else "")),
        "items": [],
    }


async def order_status_card(account_id: str, order_no: str = "") -> dict[str, Any] | None:
    """查当前用户指定订单或最近一单，产出订单状态卡；查不到返回 None。"""
    async with SessionLocal() as db:
        stmt = select(Order).where(Order.account_id == account_id)
        if order_no.strip():
            stmt = stmt.where(Order.order_no == order_no.strip())
        stmt = stmt.order_by(Order.created_at.desc()).limit(1)
        order = (await db.execute(stmt)).scalars().first()
        if not order:
            return None
        payments = (
            await db.execute(select(Payment).where(Payment.order_id == order.id).order_by(Payment.created_at.desc()).limit(3))
        ).scalars().all()
        card = _order_card(order, payments)
        return json_value(card)


async def refund_progress_card(account_id: str, order_no: str = "") -> dict[str, Any] | None:
    """退款进度卡：仅当存在已退款流水或订单已退款时产出。"""
    async with SessionLocal() as db:
        stmt = select(Order).where(Order.account_id == account_id)
        if order_no.strip():
            stmt = stmt.where(Order.order_no == order_no.strip())
        stmt = stmt.order_by(Order.created_at.desc()).limit(5)
        orders = (await db.execute(stmt)).scalars().all()
        for order in orders:
            if order.status != states.ORDER_REFUNDED:
                continue
            refunded_payment = await db.scalar(
                select(Payment).where(Payment.order_id == order.id, Payment.status == "refunded").order_by(Payment.refunded_at.desc())
            )
            card = _order_card(order, [refunded_payment] if refunded_payment else [])
            card["kind"] = "refund"
            card["refunded_at"] = refunded_payment.refunded_at if refunded_payment else None
            return json_value(card)
        return None


def wants_order_lookup(text: str, intent: str) -> bool:
    """判断本轮是否值得查订单：意图命中或文本含订单类关键词。"""
    if intent in ORDER_INTENTS:
        return True
    return any(word in text for word in ORDER_WORDS)


__all__ = ["wants_order_lookup", "order_status_card", "refund_progress_card"]
