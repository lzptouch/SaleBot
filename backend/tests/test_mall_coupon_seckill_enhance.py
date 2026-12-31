"""阶段 3 券/秒杀增强：适用范围排除、领券类型/来源、并发限领、过期、秒杀限购与批量上下架。"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.bootstrap.models import MallCoupon
from app.modules.mall import checkout, promotion, seckill
from app.modules.mall.models import MallSeckillItem, MallSeckillSession, MallUserCoupon
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError
from tests.mall_phase3_helpers import cleanup, make_account, make_product


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


async def test_coupon_scope_exclude_and_category():
    a = await make_account("cp", "a")
    p1, sku1 = await make_product("类别商品", price="100.00", stock=5, category_id="cat-x")
    p2, sku2 = await make_product("排除商品", price="60.00", stock=5)
    coupon_ids: list[str] = []
    try:
        excluded = await promotion.create_coupon(
            {
                "title": "排除商品券",
                "type": "cash",
                "threshold_amount": 80,
                "discount_amount": 20,
                "valid_type": "relative",
                "valid_days": 7,
                "scope_type": "exclude",
                "scope_ids": [p2],
            }
        )
        coupon_ids.append(excluded["id"])
        claimed = await promotion.claim_coupon(a.id, excluded["id"])
        preview = await checkout.preview_checkout(
            a.id,
            [{"sku_id": sku1, "quantity": 1}, {"sku_id": sku2, "quantity": 1}],
            user_coupon_id=claimed["id"],
        )
        assert preview["total_amount"] == 160.0 and preview["coupon_discount"] == 20.0
        # 只买被排除商品时不可用（门槛按可用商品小计判断）
        with pytest.raises(DomainError) as exc:
            await checkout.preview_checkout(a.id, [{"sku_id": sku2, "quantity": 1}], user_coupon_id=claimed["id"])
        assert exc.value.code == "MALL_COUPON_THRESHOLD_NOT_MET"

        category = await promotion.create_coupon(
            {
                "title": "类目券",
                "type": "cash",
                "threshold_amount": 80,
                "discount_amount": 10,
                "valid_type": "relative",
                "valid_days": 7,
                "scope_type": "category",
                "scope_ids": ["cat-x"],
            }
        )
        coupon_ids.append(category["id"])
        claimed2 = await promotion.claim_coupon(a.id, category["id"])
        preview2 = await checkout.preview_checkout(
            a.id,
            [{"sku_id": sku1, "quantity": 1}, {"sku_id": sku2, "quantity": 1}],
            user_coupon_id=claimed2["id"],
        )
        assert preview2["coupon_discount"] == 10.0
    finally:
        await cleanup(a.id, product_ids=[p1, p2], coupon_ids=coupon_ids)


async def test_coupon_get_type_grant_source_and_admin_records():
    a = await make_account("cg", "a")
    admin = await make_account("cg", "admin")
    coupon_ids: list[str] = []
    try:
        system_coupon = await promotion.create_coupon(
            {
                "title": "系统定向券",
                "type": "cash",
                "threshold_amount": 0,
                "discount_amount": 5,
                "valid_type": "relative",
                "valid_days": 7,
                "get_type": "system",
            }
        )
        coupon_ids.append(system_coupon["id"])
        available = await promotion.list_available_coupons(a.id)
        item = next(c for c in available if c["id"] == system_coupon["id"])
        assert item["get_type"] == "system" and item["can_claim"] is False
        with pytest.raises(DomainError) as exc:
            await promotion.claim_coupon(a.id, system_coupon["id"])
        assert exc.value.code == "MALL_COUPON_NOT_CLAIMABLE"

        granted = await promotion.grant_coupon(
            system_coupon["id"], [a.id], source="system", granted_by=admin.id
        )
        assert granted["granted"] == 1 and granted["account_ids"] == [a.id]
        records = await promotion.list_user_coupons_admin(coupon_id=system_coupon["id"], account_id=a.id)
        assert records["total"] == 1
        row = records["items"][0]
        assert row["source"] == "system" and row["granted_by"] == admin.id and row["status"] == "unused"
        # 领取类型管理端可修改
        updated = await promotion.update_coupon(system_coupon["id"], {"get_type": "claim"})
        assert updated["get_type"] == "claim"
        with pytest.raises(DomainError) as exc:
            await promotion.create_coupon({"title": "坏类型", "type": "cash", "discount_amount": 1, "valid_type": "relative", "valid_days": 1, "get_type": "bogus"})
        assert exc.value.status == 422
    finally:
        await cleanup(a.id, admin.id, coupon_ids=coupon_ids)


async def test_coupon_concurrent_claim_respects_per_user_limit():
    accounts = [await make_account("cc", f"u{i}") for i in range(8)]
    coupon_ids: list[str] = []
    try:
        coupon = await promotion.create_coupon(
            {
                "title": "并发限领券",
                "type": "cash",
                "threshold_amount": 0,
                "discount_amount": 5,
                "valid_type": "relative",
                "valid_days": 7,
                "total_quantity": 20,
                "per_user_limit": 1,
            }
        )
        coupon_ids.append(coupon["id"])

        async def attempt(i: int):
            try:
                return await promotion.claim_coupon(accounts[i].id, coupon["id"])
            except DomainError as exc:
                return exc

        same_user = await asyncio.gather(*[attempt(0) for _ in range(5)])
        wins = [r for r in same_user if isinstance(r, dict)]
        loses = [r for r in same_user if isinstance(r, DomainError)]
        assert len(wins) == 1
        assert all(e.code == "MALL_COUPON_LIMIT_REACHED" for e in loses)
        async with SessionLocal() as db:
            rows = (
                await db.execute(select(MallUserCoupon).where(MallUserCoupon.account_id == accounts[0].id))
            ).scalars().all()
            assert len(rows) == 1

        # 库存 1 时多账号并发恰一人领到
        one = await promotion.create_coupon(
            {
                "title": "库存1券",
                "type": "cash",
                "threshold_amount": 0,
                "discount_amount": 1,
                "valid_type": "relative",
                "valid_days": 7,
                "total_quantity": 1,
                "per_user_limit": 1,
            }
        )
        coupon_ids.append(one["id"])

        async def attempt_one(i: int):
            try:
                return await promotion.claim_coupon(accounts[i].id, one["id"])
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt_one(i) for i in range(len(accounts))])
        assert sum(1 for r in results if isinstance(r, dict)) == 1
        assert all(e.code == "MALL_COUPON_SOLD_OUT" for e in results if isinstance(e, DomainError))
        async with SessionLocal() as db:
            row = await db.get(MallCoupon, one["id"])
            assert row.claimed_quantity == 1
    finally:
        await cleanup(*[a.id for a in accounts], coupon_ids=coupon_ids)


async def test_coupon_expire_job():
    a = await make_account("ce", "a")
    coupon_ids: list[str] = []
    try:
        coupon = await promotion.create_coupon(
            {
                "title": "过期测试券",
                "type": "cash",
                "threshold_amount": 0,
                "discount_amount": 2,
                "valid_type": "relative",
                "valid_days": 1,
            }
        )
        coupon_ids.append(coupon["id"])
        claimed = await promotion.claim_coupon(a.id, coupon["id"])
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(MallUserCoupon, claimed["id"])
                row.expire_at = utcnow() - timedelta(minutes=1)
        result = await promotion.expire_coupons()
        assert result["expired"] >= 1
        async with SessionLocal() as db:
            row = await db.get(MallUserCoupon, claimed["id"])
            assert row.status == "expired"
    finally:
        await cleanup(a.id, coupon_ids=coupon_ids)


async def _make_live_session(sku_id: str, stock: int, per_user_limit: int = 0) -> tuple[str, str]:
    now = utcnow()
    session = await seckill.save_session(
        {
            "title": "限购秒杀",
            "starts_at": (now - timedelta(minutes=5)).isoformat(),
            "ends_at": (now + timedelta(hours=1)).isoformat(),
        }
    )
    item = await seckill.add_item(
        session["id"],
        {"sku_id": sku_id, "seckill_price": "10.00", "activity_stock": stock, "per_user_limit": per_user_limit},
    )
    return session["id"], item["id"]


async def test_seckill_per_user_limit_cancel_and_batch_status():
    a = await make_account("sk", "a")
    pid, sku_id = await make_product("限购秒杀商品", price="100.00", stock=10)
    session_ids: list[str] = []
    try:
        session_id, item_id = await _make_live_session(sku_id, 5, per_user_limit=2)
        session_ids.append(session_id)
        first = await seckill.create_seckill_order(a.id, item_id=item_id, quantity=2, request_id="s1")
        assert first["order"]["pay_amount"] == 20.0
        with pytest.raises(DomainError) as exc:
            await seckill.create_seckill_order(a.id, item_id=item_id, quantity=1, request_id="s2")
        assert exc.value.code == "MALL_SECKILL_LIMIT_EXCEEDED"
        # 取消释放限购额度与活动库存
        await checkout.cancel_order(a.id, first["order"]["id"])
        second = await seckill.create_seckill_order(a.id, item_id=item_id, quantity=2, request_id="s3")
        assert second["idempotent"] is False
        # 批量下架后用户不可下单、用户端列表不展示
        await seckill.batch_update_items([item_id], "off")
        with pytest.raises(DomainError) as exc:
            await seckill.create_seckill_order(a.id, item_id=item_id, quantity=1, request_id="s4")
        assert exc.value.code == "MALL_SECKILL_ITEM_OFF"
        user_sessions = await seckill.list_sessions()
        found = next(s for s in user_sessions["items"] if s["id"] == session_id)
        assert found["items"] == []
        admin_sessions = await seckill.list_sessions(admin=True)
        admin_found = next(s for s in admin_sessions["items"] if s["id"] == session_id)
        assert len(admin_found["items"]) == 1 and admin_found["items"][0]["status"] == "off"
        # 恢复上架
        await seckill.batch_update_items([item_id], "on")
    finally:
        await cleanup(a.id, product_ids=[pid])
        async with SessionLocal() as db:
            async with db.begin():
                if session_ids:
                    await db.execute(
                        MallSeckillItem.__table__.delete().where(MallSeckillItem.session_id.in_(session_ids))
                    )
                    await db.execute(
                        MallSeckillSession.__table__.delete().where(MallSeckillSession.id.in_(session_ids))
                    )


async def test_seckill_concurrent_same_user_limit():
    a = await make_account("skc", "a")
    pid, sku_id = await make_product("并发限购秒杀", price="100.00", stock=10)
    session_ids: list[str] = []
    try:
        session_id, item_id = await _make_live_session(sku_id, 5, per_user_limit=2)
        session_ids.append(session_id)

        async def attempt(i: int):
            try:
                return await seckill.create_seckill_order(a.id, item_id=item_id, quantity=1, request_id=f"c-{i}")
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt(i) for i in range(6)])
        wins = [r for r in results if isinstance(r, dict)]
        loses = [r for r in results if isinstance(r, DomainError)]
        assert len(wins) == 2, f"wins={len(wins)} loses={[e.code for e in loses]}"
        assert all(e.code == "MALL_SECKILL_LIMIT_EXCEEDED" for e in loses)
        async with SessionLocal() as db:
            item = await db.get(MallSeckillItem, item_id)
            assert item.activity_stock == 3 and item.sold == 2
    finally:
        await cleanup(a.id, product_ids=[pid])
        async with SessionLocal() as db:
            async with db.begin():
                if session_ids:
                    await db.execute(
                        MallSeckillItem.__table__.delete().where(MallSeckillItem.session_id.in_(session_ids))
                    )
                    await db.execute(
                        MallSeckillSession.__table__.delete().where(MallSeckillSession.id.in_(session_ids))
                    )
