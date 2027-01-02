"""阶段 3 营销测试公用夹具：造账号/商品，并在用例结束后清理自造数据。"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import delete, select

from app.bootstrap.models import (
    Account,
    MallAccountLog,
    MallActivityArea,
    MallCoupon,
    MallMemberProfile,
    MallUserCoupon,
    Order,
    OrderItem,
    Payment,
    Product,
)
from app.modules.mall.models import (
    AccountBalance,
    MallBargain,
    MallBargainKnife,
    MallBargainLaunch,
    MallDistributionApply,
    MallDistributionGoods,
    MallDistributionLevel,
    MallDistributionMember,
    MallDistributionOrderGoods,
    MallDistributionRelation,
    MallLuckdrawPrize,
    MallLuckdrawRecord,
    MallPointAccount,
    MallPointFlow,
    MallRefundRequest,
    MallSignRecord,
    MallSignRule,
    MallTeamActivity,
    MallTeamFollow,
    MallTeamFound,
    MallWithdrawAccount,
    MallWithdrawLog,
    MallWithdrawRequest,
    ProductSku,
    UserMessage,
)
from app.shared.db import SessionLocal


def tag(prefix: str = "P3MKT") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10].upper()}"


async def make_account(prefix: str = "p3", username: str = "u") -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"{prefix}_3_{username}_{uuid.uuid4().hex[:10]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name=f"阶段3测试-{username}",
            )
            db.add(account)
            await db.flush()
            return account


async def make_product(
    title: str,
    price: str = "100.00",
    stock: int = 10,
    delivery_type: str = "virtual",
    category_id: str = "",
) -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=tag("SKU"),
                title=title,
                price=Decimal(price),
                min_price=Decimal(price),
                stock=stock,
                status="on",
                delivery_type=delivery_type,
                category_id=category_id,
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(
                product_id=product.id,
                code=tag("CODE"),
                spec_text="标准版",
                price=Decimal(price),
                stock=stock,
                status="on",
            )
            db.add(sku)
            await db.flush()
            return product.id, sku.id


async def cleanup(
    *account_ids: str,
    product_ids: list[str] | None = None,
    coupon_ids: list[str] | None = None,
    team_activity_ids: list[str] | None = None,
    bargain_ids: list[str] | None = None,
    sign_rule_ids: list[str] | None = None,
    prize_ids: list[str] | None = None,
    area_ids: list[str] | None = None,
    distribution_level_ids: list[str] | None = None,
    distribution_goods_ids: list[str] | None = None,
) -> None:
    accounts = [x for x in account_ids if x]
    products = [x for x in product_ids or [] if x]
    async with SessionLocal() as db:
        async with db.begin():
            follow_found_ids: set[str] = set()
            launch_ids: set[str] = set()
            if accounts:
                follow_found_ids.update(
                    (
                        await db.execute(
                            select(MallTeamFollow.found_id).where(MallTeamFollow.account_id.in_(accounts))
                        )
                    )
                    .scalars()
                    .all()
                )
                for fid in (
                    await db.execute(select(MallTeamFound.id).where(MallTeamFound.leader_account_id.in_(accounts)))
                ).scalars().all():
                    follow_found_ids.add(fid)
                launch_ids.update(
                    (
                        await db.execute(
                            select(MallBargainLaunch.id).where(MallBargainLaunch.account_id.in_(accounts))
                        )
                    )
                    .scalars()
                    .all()
                )
            activity_ids = [x for x in team_activity_ids or [] if x]
            if activity_ids:
                follow_found_ids.update(
                    (
                        await db.execute(select(MallTeamFound.id).where(MallTeamFound.activity_id.in_(activity_ids)))
                    )
                    .scalars()
                    .all()
                )
            bargain_id_list = [x for x in bargain_ids or [] if x]
            if bargain_id_list:
                launch_ids.update(
                    (
                        await db.execute(select(MallBargainLaunch.id).where(MallBargainLaunch.bargain_id.in_(bargain_id_list)))
                    )
                    .scalars()
                    .all()
                )
            if follow_found_ids:
                await db.execute(delete(MallTeamFollow).where(MallTeamFollow.found_id.in_(list(follow_found_ids))))
                await db.execute(delete(MallTeamFound).where(MallTeamFound.id.in_(list(follow_found_ids))))
            if activity_ids:
                await db.execute(delete(MallTeamActivity).where(MallTeamActivity.id.in_(activity_ids)))
            if launch_ids:
                await db.execute(delete(MallBargainKnife).where(MallBargainKnife.launch_id.in_(list(launch_ids))))
                await db.execute(delete(MallBargainLaunch).where(MallBargainLaunch.id.in_(list(launch_ids))))
            if bargain_id_list:
                await db.execute(delete(MallBargain).where(MallBargain.id.in_(bargain_id_list)))
            if sign_rule_ids:
                await db.execute(delete(MallSignRule).where(MallSignRule.id.in_(sign_rule_ids)))
            if prize_ids:
                await db.execute(delete(MallLuckdrawPrize).where(MallLuckdrawPrize.id.in_(prize_ids)))
            if accounts:
                withdraw_ids = (
                    await db.execute(
                        select(MallWithdrawRequest.id).where(MallWithdrawRequest.account_id.in_(accounts))
                    )
                ).scalars().all()
                if withdraw_ids:
                    await db.execute(delete(MallWithdrawLog).where(MallWithdrawLog.request_id.in_(withdraw_ids)))
                    await db.execute(delete(MallWithdrawRequest).where(MallWithdrawRequest.id.in_(withdraw_ids)))
                await db.execute(delete(MallWithdrawAccount).where(MallWithdrawAccount.account_id.in_(accounts)))
                await db.execute(
                    delete(MallDistributionOrderGoods).where(MallDistributionOrderGoods.account_id.in_(accounts))
                )
                await db.execute(
                    delete(MallDistributionRelation).where(
                        (MallDistributionRelation.account_id.in_(accounts))
                        | (MallDistributionRelation.ancestor_account_id.in_(accounts))
                    )
                )
                await db.execute(
                    delete(MallDistributionMember).where(MallDistributionMember.account_id.in_(accounts))
                )
                await db.execute(
                    delete(MallDistributionApply).where(MallDistributionApply.account_id.in_(accounts))
                )
                await db.execute(delete(MallSignRecord).where(MallSignRecord.account_id.in_(accounts)))
                await db.execute(delete(MallLuckdrawRecord).where(MallLuckdrawRecord.account_id.in_(accounts)))
                orders = (await db.execute(select(Order.id).where(Order.account_id.in_(accounts)))).scalars().all()
                if orders:
                    await db.execute(delete(MallRefundRequest).where(MallRefundRequest.order_id.in_(orders)))
                    await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(orders)))
                    await db.execute(delete(Payment).where(Payment.order_id.in_(orders)))
                    await db.execute(delete(Order).where(Order.id.in_(orders)))
                await db.execute(delete(MallUserCoupon).where(MallUserCoupon.account_id.in_(accounts)))
                await db.execute(delete(UserMessage).where(UserMessage.account_id.in_(accounts)))
                await db.execute(delete(MallPointFlow).where(MallPointFlow.account_id.in_(accounts)))
                await db.execute(delete(MallPointAccount).where(MallPointAccount.account_id.in_(accounts)))
                await db.execute(delete(MallAccountLog).where(MallAccountLog.account_id.in_(accounts)))
                await db.execute(delete(AccountBalance).where(AccountBalance.account_id.in_(accounts)))
                await db.execute(delete(MallMemberProfile).where(MallMemberProfile.account_id.in_(accounts)))
                await db.execute(delete(Account).where(Account.id.in_(accounts)))
            if coupon_ids:
                await db.execute(delete(MallUserCoupon).where(MallUserCoupon.coupon_id.in_(coupon_ids)))
                await db.execute(delete(MallCoupon).where(MallCoupon.id.in_(coupon_ids)))
            if area_ids:
                await db.execute(delete(MallActivityArea).where(MallActivityArea.id.in_(area_ids)))
            if distribution_level_ids:
                await db.execute(
                    delete(MallDistributionLevel).where(MallDistributionLevel.id.in_(distribution_level_ids))
                )
            if distribution_goods_ids:
                await db.execute(
                    delete(MallDistributionGoods).where(MallDistributionGoods.id.in_(distribution_goods_ids))
                )
            if products:
                sku_ids = (
                    await db.execute(select(ProductSku.id).where(ProductSku.product_id.in_(products)))
                ).scalars().all()
                if sku_ids:
                    from app.modules.mall.models import MallSeckillItem

                    await db.execute(delete(MallSeckillItem).where(MallSeckillItem.sku_id.in_(sku_ids)))
                await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(products)))
                await db.execute(delete(Product).where(Product.id.in_(products)))
