"""阶段 3 积分抽奖集成测试：权重/库存/积分扣减/幂等/并发/发奖。"""

from __future__ import annotations

import asyncio

import pytest
from sqlalchemy import select, update

from app.bootstrap.models import MallUserCoupon
from app.modules.mall import luckdraw, points, promotion
from app.modules.mall.models import MallLuckdrawPrize, MallLuckdrawRecord
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import cleanup, make_account, make_product, tag


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _isolate_prizes():
    async with SessionLocal() as db:
        async with db.begin():
            rows = (await db.execute(select(MallLuckdrawPrize))).scalars().all()
            saved = [(row.id, row.status) for row in rows]
            await db.execute(update(MallLuckdrawPrize).values(status="off"))
    yield
    async with SessionLocal() as db:
        async with db.begin():
            for prize_id, status in saved:
                await db.execute(update(MallLuckdrawPrize).where(MallLuckdrawPrize.id == prize_id).values(status=status))


async def _give_points(account_id: str, amount: int) -> None:
    await points.grant(account_id, amount, reason="test", ref_id=f"test-grant-{tag()}")


async def test_draw_deducts_points_and_rewards_with_idempotency():
    a = await make_account("ld", "a")
    prize_ids: list[str] = []
    try:
        await luckdraw.save_config({"cost_integral": 10, "daily_limit": 2, "total_limit": 0, "enabled": True})
        prize = await luckdraw.save_prize(
            {"name": "50积分", "prize_type": "integral", "value": "50", "weight": 1, "stock": -1}
        )
        prize_ids.append(prize["id"])
        await _give_points(a.id, 30)
        first = await luckdraw.draw(a.id, request_id="r1")
        assert first["idempotent"] is False
        assert first["record"]["result"] == "won" and first["record"]["prize_points"] == 50
        assert first["record"]["points_balance"] == 70
        # 同一 request_id 重放：返回同一记录，不重复扣分/发奖
        replay = await luckdraw.draw(a.id, request_id="r1")
        assert replay["idempotent"] is True and replay["record"]["id"] == first["record"]["id"]
        assert (await points.get_account(a.id))["balance"] == 70
        second = await luckdraw.draw(a.id, request_id="r2")
        assert second["record"]["points_balance"] == 110
        with pytest.raises(DomainError) as exc:
            await luckdraw.draw(a.id, request_id="r3")
        assert exc.value.code == "MALL_LUCKDRAW_DAILY_LIMIT"
        assert (await points.get_account(a.id))["balance"] == 110
        records = await luckdraw.list_records(a.id)
        assert records["total"] == 2
        winners = await luckdraw.winners()
        assert any(item["prize_name"] == "50积分" for item in winners["items"])
    finally:
        await luckdraw.save_config({"cost_integral": 10, "daily_limit": 5, "total_limit": 0, "enabled": True})
        await cleanup(a.id, prize_ids=prize_ids)


async def test_coupon_prize_grants_user_coupon_and_stock_out_degrades_to_none():
    a = await make_account("ld", "a")
    b = await make_account("ld", "b")
    prize_ids: list[str] = []
    coupon_ids: list[str] = []
    try:
        coupon = await promotion.create_coupon(
            {"title": "抽奖券", "type": "cash", "threshold_amount": 10, "discount_amount": 5,
             "valid_type": "relative", "valid_days": 7, "get_type": "activity"}
        )
        coupon_ids.append(coupon["id"])
        await luckdraw.save_config({"cost_integral": 0, "daily_limit": 0, "total_limit": 0, "enabled": True})
        prize = await luckdraw.save_prize(
            {"name": "5元券", "prize_type": "coupon", "value": coupon["id"], "weight": 1, "stock": 1}
        )
        prize_ids.append(prize["id"])
        first = await luckdraw.draw(a.id, request_id="c1")
        assert first["record"]["result"] == "won"
        assert first["record"]["coupon_id"] == coupon["id"]
        async with SessionLocal() as db:
            rows = (
                await db.execute(select(MallUserCoupon).where(MallUserCoupon.account_id == a.id))
            ).scalars().all()
            assert len(rows) == 1 and rows[0].source == "luckdraw" and rows[0].coupon_id == coupon["id"]
        # 奖品库存为 0 后自动降级为谢谢参与
        second = await luckdraw.draw(b.id, request_id="c2")
        assert second["record"]["result"] == "none" and second["record"]["prize_id"] == ""
        async with SessionLocal() as db:
            prize_row = await db.get(MallLuckdrawPrize, prize["id"])
            assert prize_row.stock == 0
    finally:
        await luckdraw.save_config({"cost_integral": 10, "daily_limit": 5, "total_limit": 0, "enabled": True})
        await cleanup(a.id, b.id, prize_ids=prize_ids, coupon_ids=coupon_ids)


async def test_concurrent_draw_stock_one_only_one_winner():
    accounts = [await make_account("lc", f"b{i}") for i in range(10)]
    prize_ids: list[str] = []
    try:
        await luckdraw.save_config({"cost_integral": 0, "daily_limit": 0, "total_limit": 0, "enabled": True})
        prize = await luckdraw.save_prize(
            {"name": "限量奖品", "prize_type": "integral", "value": "20", "weight": 1, "stock": 1}
        )
        prize_ids.append(prize["id"])

        async def attempt(i: int):
            try:
                return await luckdraw.draw(accounts[i].id, request_id=f"cc-{i}")
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt(i) for i in range(10)])
        winners = [r for r in results if isinstance(r, dict) and r["record"]["result"] == "won"]
        assert len(winners) == 1, f"winners={len(winners)}"
        assert all(isinstance(r, dict) for r in results)
        async with SessionLocal() as db:
            prize_row = await db.get(MallLuckdrawPrize, prize["id"])
            assert prize_row.stock == 0
            records = (await db.execute(select(MallLuckdrawRecord))).scalars().all()
            mine = [r for r in records if r.account_id in {a.id for a in accounts}]
            assert len(mine) == 10
            assert sum(1 for r in mine if r.result == "won") == 1
    finally:
        await luckdraw.save_config({"cost_integral": 10, "daily_limit": 5, "total_limit": 0, "enabled": True})
        await cleanup(*[a.id for a in accounts], prize_ids=prize_ids)


async def test_insufficient_points_and_product_prize_pending_fulfillment():
    a = await make_account("ld", "a")
    b = await make_account("ld", "b")
    pid, _sku = await make_product("抽奖商品", price="99.00", stock=1)
    prize_ids: list[str] = []
    try:
        await luckdraw.save_config({"cost_integral": 10, "daily_limit": 5, "total_limit": 0, "enabled": True})
        await _give_points(a.id, 5)
        prize = await luckdraw.save_prize(
            {"name": "抽奖商品", "prize_type": "product", "value": pid, "weight": 1, "stock": 1}
        )
        prize_ids.append(prize["id"])
        with pytest.raises(DomainError) as exc:
            await luckdraw.draw(a.id, request_id="insufficient")
        assert exc.value.code == "MALL_POINTS_NOT_ENOUGH"
        assert (await points.get_account(a.id))["balance"] == 5
        await _give_points(b.id, 10)
        result = await luckdraw.draw(b.id, request_id="product-win")
        assert result["record"]["result"] == "pending_fulfillment"
        assert result["record"]["prize_type"] == "product"
        assert result["record"]["prize_id"] == prize["id"]
        assert (await points.get_account(b.id))["balance"] == 0
        assert result["record"]["points_balance"] == 0
    finally:
        await luckdraw.save_config({"cost_integral": 10, "daily_limit": 5, "total_limit": 0, "enabled": True})
        await cleanup(a.id, b.id, product_ids=[pid], prize_ids=prize_ids)


async def test_prize_and_config_validation():
    with pytest.raises(DomainError) as exc:
        await luckdraw.save_prize({"name": "bad", "prize_type": "integral", "value": "abc", "weight": 1, "stock": 1})
    assert exc.value.status == 422
    with pytest.raises(DomainError) as exc:
        await luckdraw.save_prize({"name": "bad", "prize_type": "none", "weight": 0, "stock": 1})
    assert exc.value.status == 422
    with pytest.raises(DomainError) as exc:
        await luckdraw.save_prize({"name": "bad", "prize_type": "coupon", "value": "cpn_missing", "weight": 1, "stock": 1})
    assert exc.value.status == 422
    with pytest.raises(DomainError) as exc:
        await luckdraw.save_config({"cost_integral": -1})
    assert exc.value.status == 422
