"""商城统一计价：结算预览与正式下单共用同一套金额计算逻辑。

金额恒等式：`pay_amount = total_amount - discount_amount`（实付不小于 0.01）。
所有中间计算使用 Decimal + ROUND_HALF_UP，禁止 float 参与运算。
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from app.bootstrap.models import MallCoupon, MallUserCoupon
from app.modules.mall import member
from app.modules.mall.money import ZERO, money, money_sum
from app.shared.db import utcnow
from app.shared.errors import DomainError


def _in_window(starts_at: datetime | None, ends_at: datetime | None, now: datetime) -> bool:
    if starts_at and starts_at > now:
        return False
    return not (ends_at and ends_at <= now)


def _eligible_subtotal(resolved: list[dict[str, Any]], coupon: MallCoupon) -> Decimal:
    scope_type = coupon.scope_type or "all"
    scope_ids = set(coupon.scope_ids or [])
    if scope_type == "all" or not scope_ids:
        return money_sum([entry["subtotal"] for entry in resolved])
    total = money_sum([entry["subtotal"] for entry in resolved])
    if scope_type == "exclude":
        excluded = money_sum(
            [
                entry["subtotal"]
                for entry in resolved
                if entry["product"].id in scope_ids
                or entry["product"].category_id in scope_ids
                or entry["product"].category in scope_ids
            ]
        )
        return max(ZERO, total - excluded)
    eligible: list[Decimal] = []
    for entry in resolved:
        product = entry["product"]
        if scope_type == "product" and product.id in scope_ids:
            eligible.append(entry["subtotal"])
        elif scope_type == "category" and (product.category_id in scope_ids or product.category in scope_ids):
            eligible.append(entry["subtotal"])
    return money_sum(eligible)


async def quote_order(
    db,
    account_id: str,
    resolved: list[dict[str, Any]],
    *,
    user_coupon_id: str = "",
    now: datetime | None = None,
    use_member_discount: bool = True,
) -> dict[str, Any]:
    """计算订单总额、会员折扣、优惠券抵扣额与实付金额。

    顺序：先算会员折扣，再用券；优惠券门槛仍按商品原价小计判断。
    返回 `{total_amount, member_discount, coupon_discount, discount_amount, pay_amount, coupon}`。
    """
    moment = now or utcnow()
    total = money_sum([entry["subtotal"] for entry in resolved])
    member_rate = (
        await member.get_discount_rate(db, account_id)
        if use_member_discount
        else Decimal("1")
    )
    member_discount = min(money(total * (Decimal("1") - member_rate)), max(ZERO, total - Decimal("0.01")))
    coupon_discount = ZERO
    coupon_info: dict[str, Any] | None = None

    if user_coupon_id:
        user_coupon = await db.get(MallUserCoupon, user_coupon_id)
        if not user_coupon or user_coupon.account_id != account_id:
            raise DomainError("MALL_COUPON_NOT_FOUND", "优惠券不存在", 404)
        if user_coupon.status != "unused":
            raise DomainError("MALL_COUPON_INVALID", "优惠券已使用或已被锁定", 409)
        if user_coupon.expire_at and user_coupon.expire_at <= moment:
            raise DomainError("MALL_COUPON_EXPIRED", "优惠券已过期", 409)
        coupon = await db.get(MallCoupon, user_coupon.coupon_id)
        if not coupon or coupon.status != "on" or not _in_window(coupon.starts_at, coupon.ends_at, moment):
            raise DomainError("MALL_COUPON_INVALID", "优惠券活动未开始或已结束", 409)

        eligible_total = _eligible_subtotal(resolved, coupon)
        threshold = money(coupon.threshold_amount)
        if eligible_total <= 0 or eligible_total < threshold:
            raise DomainError(
                "MALL_COUPON_THRESHOLD_NOT_MET",
                f"未达到优惠券使用门槛（满 {threshold:.2f} 元可用）",
                409,
            )
        if coupon.type == "cash":
            coupon_discount = min(money(coupon.discount_amount), eligible_total)
        elif coupon.type == "discount":
            rate = Decimal(coupon.discount_rate or Decimal("1"))
            coupon_discount = money(eligible_total * (Decimal("1") - rate))
        else:
            raise DomainError("MALL_COUPON_INVALID", "不支持的优惠券类型", 422)

        # 券与会员折扣叠加后，最多把实付降到 0.01，避免 0 元单绕过支付状态机
        max_coupon = max(ZERO, total - member_discount - Decimal("0.01"))
        coupon_discount = min(coupon_discount, max_coupon)
        coupon_info = {
            "user_coupon_id": user_coupon.id,
            "coupon_id": coupon.id,
            "title": coupon.title,
            "type": coupon.type,
            "discount_amount": money(coupon_discount),
        }

    discount = money(member_discount + coupon_discount)
    pay_amount = money(total - discount)
    return {
        "total_amount": total,
        "discount_amount": discount,
        "member_discount": money(member_discount),
        "coupon_discount": money(coupon_discount),
        "pay_amount": pay_amount,
        "coupon": coupon_info,
    }


__all__ = ["quote_order"]
