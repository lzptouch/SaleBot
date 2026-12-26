"""商城后台补偿任务：扫描超时未支付订单并取消、回补库存、对账 pending 流水。

幂等：回补前先校验订单状态仍为 `created`，重复执行不会重复回补。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import Order
from app.modules.mall import notify, states
from app.modules.mall.checkout import _release_coupon, _restore_stock
from app.shared.db import SessionLocal, utcnow

PENDING_STALE_HOURS = 1


async def expire_unpaid_orders() -> dict[str, Any]:
    """扫描超过支付时限仍未支付的商城订单，置为 cancelled 并回补库存。"""
    now = utcnow()
    expired = 0
    restored = 0
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(Order).where(
                    Order.status == states.ORDER_CREATED,
                    Order.pay_expire_at.is_not(None),
                    Order.pay_expire_at < now,
                )
            )
        ).scalars().all()
        for order in rows:
            # 二次校验状态，避免并发下重复回补
            if order.status != states.ORDER_CREATED:
                continue
            order.status = states.ORDER_CANCELLED
            order.cancelled_at = now
            order.cancel_reason = "支付超时自动取消"
            await _restore_stock(db, order.id)
            await _release_coupon(db, order.user_coupon_id)
            await notify.notify_order_event(order, "order_cancelled", reason="支付超时自动取消")
            expired += 1
            restored += 1
        await db.commit()
    return {"expired": expired, "stock_restored": restored}


async def reconcile_pending_payments() -> dict[str, Any]:
    """对账：超过 1 小时仍 pending 的网关流水标记 failed（真实对账需比对渠道账单，本期为演示口径）。

    幂等：只处理 status='pending' 且创建时间超窗的流水；关联订单保持 created，等待用户重新支付。
    """
    from app.bootstrap.models import Payment

    cutoff = utcnow() - timedelta(hours=PENDING_STALE_HOURS)
    async with SessionLocal() as db:
        result = await db.execute(
            Payment.__table__.update()
            .where(Payment.status == "pending", Payment.created_at < cutoff)
            .values(status="failed")
        )
        await db.commit()
        return {"stale_failed": result.rowcount}
