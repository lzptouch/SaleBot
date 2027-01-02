"""商城后台补偿任务：扫描超时未支付订单并取消、回补库存、对账 pending 流水。

幂等：回补前先校验订单状态仍为 `created`，重复执行不会重复回补。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import Order
from app.modules.mall import notify, promotion, states
from app.modules.mall.checkout import _after_order_cancelled, _release_coupon, _restore_stock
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
            await _after_order_cancelled(db, order)
            await notify.notify_order_event(order, "order_cancelled", reason="支付超时自动取消")
            expired += 1
            restored += 1
        await db.commit()
    return {"expired": expired, "stock_restored": restored}


async def expire_marketing_activities() -> dict[str, Any]:
    """营销过期补偿：拼团过期失败退款、砍价过期关闭、用户券过期。各步内部幂等。"""
    from app.modules.mall import bargain, team

    result: dict[str, Any] = {}
    result["team"] = await team.expire_founds()
    result["bargain"] = await bargain.expire_launches()
    result["coupon"] = await promotion.expire_coupons()
    return result


async def run_distribution_jobs() -> dict[str, Any]:
    """阶段 4 分销补偿：补生成支付订单佣金 + 条件满足的待结算佣金入账。"""
    from app.modules.mall import distribution

    settled = await distribution.settle_pending()
    generated = await distribution.reconcile_recent_orders()
    return {"settle": settled, "reconcile": generated}


async def run_fulfillment_jobs() -> dict[str, Any]:
    """阶段 5 补偿：自动确认收货、失败退款重试、小程序发货信息同步。"""
    from app.modules.mall import after_sale, fulfillment

    result: dict[str, Any] = {}
    result["auto_complete"] = await fulfillment.auto_complete_orders()
    result["refunds"] = await after_sale.retry_pending_refunds()
    result["wechat_ship"] = await sync_wechat_shipping()
    return result


async def sync_wechat_shipping() -> dict[str, Any]:
    """小程序发货信息同步（默认关闭；按订单幂等，失败记录日志不重试主链路）。"""
    from app.modules.mall import settings as mall_settings
    from app.modules.mall import wechat
    from app.modules.mall.models import MallNotifyLog

    if not await mall_settings.feature_enabled("wechat_ship_sync"):
        return {"skipped": "feature_disabled", "synced": 0}
    cfg = await mall_settings.get_group_settings("wechat")
    if not cfg["values"].get("mnp.ship_sync_enabled"):
        return {"skipped": "disabled", "synced": 0}
    synced = failed = 0
    async with SessionLocal() as db:
        orders = (
            await db.execute(
                select(Order).where(Order.status == states.ORDER_SHIPPED, Order.deleted_at.is_(None), Order.logistics_no != "").order_by(Order.shipped_at.desc()).limit(50)
            )
        ).scalars().all()
    for order in orders:
        key = f"wechat_ship:{order.id}"
        async with SessionLocal() as db:
            existing = await db.scalar(select(MallNotifyLog).where(MallNotifyLog.idempotency_key == key))
        if existing is not None and existing.status == "sent":
            continue
        attempts = int((existing.payload or {}).get("attempts") or 0) + 1 if existing else 1
        result: dict[str, Any] = {}
        try:
            result = await wechat.sync_shipping_info(order)
            status, error, msg_id = "sent", "", str(result.get("provider_msg_id") or "")
            synced += 1
        except Exception as exc:  # noqa: BLE001
            status, error, msg_id = "failed", str(exc)[:255], ""
            failed += 1
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.scalar(select(MallNotifyLog).where(MallNotifyLog.idempotency_key == key).with_for_update())
                if row is None:
                    row = MallNotifyLog(
                        scene="wechat_ship_sync",
                        channel="wechat_ship",
                        account_id=order.account_id,
                        target=f"wechat:{order.account_id}",
                        title="发货信息同步",
                        content=f"订单 {order.order_no} 发货信息同步",
                        idempotency_key=key,
                    )
                    db.add(row)
                row.status = status
                row.provider_msg_id = msg_id
                row.error = error
                row.payload = {"attempts": attempts, "mock": bool(result.get("mock"))}
    return {"synced": synced, "failed": failed}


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
