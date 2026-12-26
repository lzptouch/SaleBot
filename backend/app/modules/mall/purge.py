"""商城隐私擦除处理器。

与其它域不同：**保留订单主记录与金额** —— 订单是财务凭证，不因个人数据删除而消失。
擦除范围为购物车行、收货信息（receiver_* 置空）、钱包余额与推送给该用户的系统消息。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import update

from app.bootstrap.models import CartItem, MallAddress, MallUserCoupon, Order
from app.modules.mall.models import AccountBalance, MallReview, Payment, UserMessage
from app.shared.db import SessionLocal


async def purge_account_data(account_id: str) -> dict[str, Any]:
    """隐私擦除处理器：清理购物车、收货地址、优惠券与钱包，保留订单主记录与金额。"""
    async with SessionLocal() as db:
        cart_deleted = await db.execute(
            CartItem.__table__.delete().where(CartItem.account_id == account_id)
        )
        await db.execute(MallAddress.__table__.delete().where(MallAddress.account_id == account_id))
        await db.execute(MallUserCoupon.__table__.delete().where(MallUserCoupon.account_id == account_id))
        # 收货信息置空（订单主记录与金额保留）
        await db.execute(
            update(Order)
            .where(Order.account_id == account_id)
            .values(
                receiver_name="",
                receiver_phone="",
                receiver_address="",
                address_snapshot="",
                remark="",
            )
        )
        # 支付流水保留金额，但抹去渠道交易号
        await db.execute(
            update(Payment)
            .where(Payment.account_id == account_id)
            .values(provider_txn_id="", raw_payload=None)
        )
        await db.execute(
            AccountBalance.__table__.delete().where(AccountBalance.account_id == account_id)
        )
        # 推送给该用户的系统消息属于个人数据，一并删除
        messages_deleted = await db.execute(
            UserMessage.__table__.delete().where(UserMessage.account_id == account_id)
        )
        # 用户评价含自由文本，属于个人数据；订单与商品聚合列保留（评价计数不回退，
        # 与「订单主记录保留」同一口径：财务与商品统计不回滚）。
        reviews_deleted = await db.execute(
            MallReview.__table__.delete().where(MallReview.account_id == account_id)
        )
        await db.commit()
    return {
        "cart_items": cart_deleted.rowcount,
        "orders_retained": True,
        "balance_removed": True,
        "user_messages": messages_deleted.rowcount,
        "reviews": reviews_deleted.rowcount,
    }
