"""阶段 3 营销奖励配置与活动专区接入集成测试。"""

from __future__ import annotations

import copy
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.bootstrap.models import MallActivityArea, MallUserCoupon
from app.modules.mall import checkout, content, marketing, member, points, promotion, team
from app.modules.mall.models import MallMemberProfile
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError
from tests.mall_phase3_helpers import cleanup, make_account, make_product, tag


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _restore_marketing_config():
    original = copy.deepcopy(await marketing.get_config())
    yield
    await marketing.save_config(original)


def _default_off() -> dict:
    return {
        "register": {"enabled": False, "points": 0, "growth": 0, "coupon_ids": []},
        "order": {"enabled": False, "points_fixed": 0, "points_per_yuan": 0, "growth_fixed": 0, "growth_per_yuan": 0},
        "invite": {
            "enabled": False,
            "inviter_points": 0,
            "invitee_points": 0,
            "inviter_growth": 0,
            "invitee_growth": 0,
            "inviter_coupon_ids": [],
            "invitee_coupon_ids": [],
        },
    }


async def test_marketing_config_save_merge_and_validation():
    coupon_ids: list[str] = []
    try:
        coupon = await promotion.create_coupon(
            {"title": "注册赠券", "type": "cash", "threshold_amount": 0, "discount_amount": 5,
             "valid_type": "relative", "valid_days": 7, "get_type": "system"}
        )
        coupon_ids.append(coupon["id"])
        saved = await marketing.save_config(
            {
                "enabled": True,
                "team_enabled": True,
                "register": {"enabled": True, "points": 50, "growth": 10, "coupon_ids": [coupon["id"]]},
                "order": {"enabled": True, "points_fixed": 5, "points_per_yuan": 2, "growth_fixed": 1, "growth_per_yuan": 1},
                "invite": {"enabled": True, "inviter_points": 30, "invitee_points": 10, "inviter_growth": 3, "invitee_growth": 5},
            }
        )
        assert saved["register"]["points"] == 50 and saved["register"]["coupon_ids"] == [coupon["id"]]
        config = await marketing.get_config()
        assert config["order"]["points_fixed"] == 5 and config["order"]["points_per_yuan"] == 2
        assert config["invite"]["inviter_points"] == 30
        # 部分更新不清空其他分组
        patched = await marketing.save_config({"order": {"points_fixed": 8}})
        assert patched["order"]["points_fixed"] == 8 and patched["order"]["points_per_yuan"] == 2
        assert patched["register"]["points"] == 50
        with pytest.raises(DomainError) as exc:
            await marketing.save_config({"register": {"points": -1}})
        assert exc.value.status == 422
        with pytest.raises(DomainError) as exc:
            await marketing.save_config({"register": {"coupon_ids": ["cpn_missing"]}})
        assert exc.value.status == 422
        overview = await marketing.public_reward_overview("acc_x")
        assert overview["activities"]["team"] is True and overview["register"]["points"] == 50
    finally:
        await marketing.save_config(_default_off())
        await cleanup(coupon_ids=coupon_ids)


async def test_register_reward_and_coupon_idempotent():
    a = await make_account("mr", "a")
    coupon_ids: list[str] = []
    try:
        coupon = await promotion.create_coupon(
            {"title": "注册券", "type": "cash", "threshold_amount": 0, "discount_amount": 5,
             "valid_type": "relative", "valid_days": 7, "get_type": "system"}
        )
        coupon_ids.append(coupon["id"])
        await marketing.save_config(_default_off())
        await marketing.save_config(
            {"register": {"enabled": True, "points": 50, "growth": 10, "coupon_ids": [coupon["id"]]}}
        )
        first = await marketing.on_registered(a.id)
        assert first["register"] == {"points": 50, "growth": 10, "coupon_ids": [coupon["id"]]}
        assert (await points.get_account(a.id))["balance"] == 50
        assert (await member.get_profile(a.id))["growth_value"] == 10
        async with SessionLocal() as db:
            coupons = (
                await db.execute(select(MallUserCoupon).where(MallUserCoupon.account_id == a.id))
            ).scalars().all()
            assert len(coupons) == 1 and coupons[0].source == "register"
        # 重复触发幂等
        second = await marketing.on_registered(a.id)
        assert second["register"]["points"] == 50
        assert (await points.get_account(a.id))["balance"] == 50
        assert (await member.get_profile(a.id))["growth_value"] == 10
        async with SessionLocal() as db:
            coupons = (
                await db.execute(select(MallUserCoupon).where(MallUserCoupon.account_id == a.id))
            ).scalars().all()
            assert len(coupons) == 1
    finally:
        await marketing.save_config(_default_off())
        await cleanup(a.id, coupon_ids=coupon_ids)


async def test_order_reward_points_and_growth():
    a = await make_account("mo", "a")
    pid, sku_id = await make_product("下单奖励商品", price="100.00", stock=5)
    try:
        await marketing.save_config(_default_off())
        await marketing.save_config(
            {"order": {"enabled": True, "points_fixed": 5, "points_per_yuan": 2, "growth_fixed": 1, "growth_per_yuan": 1}}
        )
        created = await checkout.create_order(a.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"mo-{tag()}")
        await checkout.pay_order(a.id, created["order"]["id"], method="mock")
        # 基础返积分 100 + 下单奖励（5 + 2*100）= 305；成长值基础 100 +（1 + 1*100）= 201
        assert (await points.get_account(a.id))["balance"] == 305
        assert (await member.get_profile(a.id))["growth_value"] == 201
        # 重放支付不重复奖励
        again = await checkout.pay_order(a.id, created["order"]["id"], method="mock")
        assert again["idempotent"] is True
        assert (await points.get_account(a.id))["balance"] == 305
        assert (await member.get_profile(a.id))["growth_value"] == 201
    finally:
        await marketing.save_config(_default_off())
        await cleanup(a.id, product_ids=[pid])


async def test_invite_reward_binding_and_idempotency():
    inviter = await make_account("mi", "inviter")
    invitee = await make_account("mi", "invitee")
    other = await make_account("mi", "other")
    coupon_ids: list[str] = []
    try:
        coupon = await promotion.create_coupon(
            {"title": "邀请券", "type": "cash", "threshold_amount": 0, "discount_amount": 3,
             "valid_type": "relative", "valid_days": 7, "get_type": "system"}
        )
        coupon_ids.append(coupon["id"])
        await marketing.save_config(_default_off())
        await marketing.save_config(
            {
                "invite": {
                    "enabled": True,
                    "inviter_points": 30,
                    "invitee_points": 10,
                    "inviter_growth": 3,
                    "invitee_growth": 5,
                    "inviter_coupon_ids": [coupon["id"]],
                    "invitee_coupon_ids": [],
                }
            }
        )
        with pytest.raises(DomainError) as exc:
            await marketing.bind_invite(invitee.id, invitee.id)
        assert exc.value.code == "MALL_INVITE_SELF"
        result = await marketing.bind_invite(invitee.id, inviter.id)
        assert result["idempotent"] is False
        assert (await points.get_account(inviter.id))["balance"] == 30
        assert (await points.get_account(invitee.id))["balance"] == 10
        assert (await member.get_profile(inviter.id))["growth_value"] == 3
        assert (await member.get_profile(invitee.id))["growth_value"] == 5
        async with SessionLocal() as db:
            coupons = (
                await db.execute(select(MallUserCoupon).where(MallUserCoupon.account_id == inviter.id))
            ).scalars().all()
            assert len(coupons) == 1 and coupons[0].source == "invite"
            profile = await db.scalar(select(MallMemberProfile).where(MallMemberProfile.account_id == invitee.id))
            assert profile.invited_by == inviter.id
        # 重复绑定同一邀请人幂等，不再发奖
        replay = await marketing.bind_invite(invitee.id, inviter.id)
        assert replay["idempotent"] is True
        assert (await points.get_account(inviter.id))["balance"] == 30
        # 已绑定其他邀请人不可再绑
        with pytest.raises(DomainError) as exc:
            await marketing.bind_invite(invitee.id, other.id)
        assert exc.value.code == "MALL_INVITE_BOUND"
        mine = await marketing.mine_invite(inviter.id)
        assert mine["invite_count"] == 1
    finally:
        await marketing.save_config(_default_off())
        await cleanup(inviter.id, invitee.id, other.id, coupon_ids=coupon_ids)


async def test_activity_area_detail_integrates_coupons_and_marketing():
    a = await make_account("ma", "a")
    pid, sku_id = await make_product("专区商品", price="100.00", stock=5)
    coupon_ids: list[str] = []
    team_ids: list[str] = []
    area_ids: list[str] = []
    try:
        now = utcnow()
        coupon = await promotion.create_coupon(
            {"title": "专区券", "type": "cash", "threshold_amount": 80, "discount_amount": 10,
             "valid_type": "relative", "valid_days": 7}
        )
        coupon_ids.append(coupon["id"])
        activity = await team.save_activity(
            {
                "product_id": pid,
                "sku_id": sku_id,
                "team_price": "80.00",
                "people_num": 2,
                "time_limit_seconds": 3600,
                "starts_at": (now - timedelta(hours=1)).isoformat(),
                "ends_at": (now + timedelta(hours=2)).isoformat(),
                "stock": 5,
            }
        )
        team_ids.append(activity["id"])
        area = await content.save_activity_area(
            {
                "title": "营销活动专区",
                "starts_at": (now - timedelta(hours=1)).isoformat(),
                "ends_at": (now + timedelta(hours=2)).isoformat(),
                "product_ids": [pid],
                "config": {"coupon_ids": [coupon["id"]], "marketing": [{"type": "team", "id": activity["id"]}]},
            }
        )
        area_ids.append(area["id"])
        detail = await content.get_activity_area(area["id"])
        assert [c["id"] for c in detail["coupons"]] == [coupon["id"]]
        assert detail["marketing_items"][0]["type"] == "team"
        assert detail["marketing_items"][0]["item"]["id"] == activity["id"]
        assert detail["products"][0]["id"] == pid
        # 非生效专区不返回
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(MallActivityArea, area["id"])
                row.status = "off"
        with pytest.raises(DomainError):
            await content.get_activity_area(area["id"])
    finally:
        await cleanup(a.id, product_ids=[pid], coupon_ids=coupon_ids, team_activity_ids=team_ids, area_ids=area_ids)
