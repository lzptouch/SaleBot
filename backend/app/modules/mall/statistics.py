"""阶段 6 运营统计：会员、商品、交易、履约售后、访问代理指标（时间窗）。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Account, Order, Product
from app.modules.mall import states
from app.modules.mall.models import (
    AccountBalance,
    MallDistributionOrderGoods,
    MallMemberLevel,
    MallMemberProfile,
    MallPointAccount,
    MallRefundOrder,
    MallRefundRequest,
    MallReview,
    MallVerification,
    ProductSku,
)
from app.modules.mall.money import money
from app.shared.db import SessionLocal, utcnow, utcnow_iso


async def overview(days: int = 30) -> dict[str, Any]:
    days = max(1, min(int(days or 30), 365))
    now = utcnow()
    since = now - timedelta(days=days)
    async with SessionLocal() as db:
        user_total = await db.scalar(select(func.count()).select_from(Account).where(Account.primary_role == "user"))
        user_new = await db.scalar(select(func.count()).select_from(Account).where(Account.primary_role == "user", Account.created_at >= since))
        buyers = await db.scalar(
            select(func.count(func.distinct(Order.account_id))).where(
                Order.paid_at.is_not(None), Order.paid_at >= since,
                Order.status.in_([states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED, states.ORDER_REFUNDED]),
            )
        )
        level_rows = (
            await db.execute(
                select(MallMemberLevel.name, func.count(MallMemberProfile.id))
                .outerjoin(MallMemberProfile, MallMemberProfile.level_id == MallMemberLevel.id)
                .group_by(MallMemberLevel.name)
            )
        ).all()
        balance_sum = await db.scalar(select(func.coalesce(func.sum(AccountBalance.balance), 0)))
        points_sum = await db.scalar(select(func.coalesce(func.sum(MallPointAccount.balance), 0)))

        product_total = await db.scalar(select(func.count()).select_from(Product).where(Product.deleted_at.is_(None)))
        product_on = await db.scalar(select(func.count()).select_from(Product).where(Product.deleted_at.is_(None), Product.status == "on"))
        product_sales = await db.scalar(select(func.coalesce(func.sum(Product.sales), 0)))
        product_views = await db.scalar(select(func.coalesce(func.sum(Product.views), 0)))
        product_favorites = await db.scalar(select(func.coalesce(func.sum(Product.favorite_count), 0)))
        low_stock = await db.scalar(select(func.count()).select_from(ProductSku).where(ProductSku.stock <= 5, ProductSku.status == "on"))
        review_total = await db.scalar(select(func.count()).select_from(MallReview).where(MallReview.status == "visible"))
        review_avg = await db.scalar(select(func.coalesce(func.avg(MallReview.rating), 0)).where(MallReview.status == "visible"))

        order_total = await db.scalar(select(func.count()).select_from(Order).where(Order.deleted_at.is_(None)))
        status_rows = (
            await db.execute(select(Order.status, func.count(Order.id)).where(Order.deleted_at.is_(None)).group_by(Order.status))
        ).all()
        period_orders = await db.scalar(select(func.count()).select_from(Order).where(Order.created_at >= since, Order.deleted_at.is_(None)))
        period_paid = await db.scalar(select(func.count()).select_from(Order).where(Order.paid_at.is_not(None), Order.paid_at >= since, Order.status.in_([states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED, states.ORDER_REFUNDED])))
        gmv = await db.scalar(select(func.coalesce(func.sum(Order.pay_amount), 0)).where(Order.paid_at.is_not(None), Order.paid_at >= since, Order.status.in_([states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED, states.ORDER_REFUNDED])))
        refund_total = await db.scalar(select(func.coalesce(func.sum(MallRefundOrder.amount), 0)).where(MallRefundOrder.status == "success", MallRefundOrder.created_at >= since))
        refund_count = await db.scalar(select(func.count()).select_from(MallRefundOrder).where(MallRefundOrder.status == "success", MallRefundOrder.created_at >= since))
        after_sale_active = await db.scalar(select(func.count()).select_from(MallRefundRequest).where(MallRefundRequest.status.in_(["applied", "approved", "received"])))
        channel_rows = (
            await db.execute(
                select(Order.pay_method, func.count(Order.id), func.coalesce(func.sum(Order.pay_amount), 0))
                .where(Order.paid_at.is_not(None), Order.paid_at >= since, Order.status.in_([states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED, states.ORDER_REFUNDED]))
                .group_by(Order.pay_method)
            )
        ).all()
        selffetch_orders = await db.scalar(select(func.count()).select_from(Order).where(Order.delivery_type == "selffetch", Order.created_at >= since))
        verification_count = await db.scalar(select(func.count()).select_from(MallVerification).where(MallVerification.verified_at >= since))
        commission_pending = await db.scalar(select(func.coalesce(func.sum(MallDistributionOrderGoods.commission_amount), 0)).where(MallDistributionOrderGoods.status == "pending"))
        commission_settled = await db.scalar(select(func.coalesce(func.sum(MallDistributionOrderGoods.commission_amount), 0)).where(MallDistributionOrderGoods.status == "settled"))

    gmv_value = money(gmv or 0)
    paid_count = int(period_paid or 0)
    return {
        "range_days": days,
        "since": since.isoformat(),
        "generated_at": utcnow_iso(),
        "members": {
            "total_users": int(user_total or 0), "new_users": int(user_new or 0),
            "active_buyers": int(buyers or 0), "level_distribution": [{"name": name, "count": int(count or 0)} for name, count in level_rows],
            "balance_total": float(money(balance_sum or 0)), "points_total": int(points_sum or 0),
        },
        "products": {
            "total": int(product_total or 0), "on_sale": int(product_on or 0), "total_sales": int(product_sales or 0),
            "total_views": int(product_views or 0), "favorites": int(product_favorites or 0),
            "low_stock_skus": int(low_stock or 0), "reviews": int(review_total or 0),
            "avg_rating": round(float(review_avg or 0), 2),
        },
        "trade": {
            "total_orders": int(order_total or 0), "status_distribution": {str(status): int(count or 0) for status, count in status_rows},
            "period_orders": int(period_orders or 0), "period_paid_orders": paid_count,
            "gmv": float(gmv_value), "avg_order_amount": float(money(gmv_value / paid_count)) if paid_count else 0.0,
            "refund_amount": float(money(refund_total or 0)), "refund_count": int(refund_count or 0),
            "after_sale_active": int(after_sale_active or 0),
            "channels": [{"method": method or "未支付", "orders": int(count or 0), "amount": float(money(amount or 0))} for method, count, amount in channel_rows],
            "selffetch_orders": int(selffetch_orders or 0), "verifications": int(verification_count or 0),
            "commission_pending": float(money(commission_pending or 0)), "commission_settled": float(money(commission_settled or 0)),
        },
        "visits": {"pv": int(product_views or 0), "uv": None, "source": "product_views", "note": "访问明细未单独采集，PV 以商品浏览量汇总"},
    }


__all__ = ["overview"]
