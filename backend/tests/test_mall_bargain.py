"""阶段 3 砍价集成测试：发起/唯一助力/谷底/并发/过期/下单价格与取消回滚。"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.modules.mall import bargain, checkout, marketing
from app.modules.mall.models import (
    MallBargainKnife,
    MallBargainLaunch,
    ProductSku,
)
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import cleanup, make_account, make_product


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


async def _make_bargain(
    product_id: str,
    sku_id: str,
    *,
    start: str = "100.00",
    floor: str = "80.00",
    knife: str = "5.00",
    limit_count: int = 1,
) -> dict:
    now = utcnow()
    return await bargain.save_bargain(
        {
            "product_id": product_id,
            "sku_id": sku_id,
            "start_price": start,
            "floor_price": floor,
            "knife_min_amount": knife,
            "knife_max_amount": knife,
            "starts_at": (now - timedelta(hours=1)).isoformat(),
            "ends_at": (now + timedelta(hours=2)).isoformat(),
            "time_limit_seconds": 3600,
            "limit_count": limit_count,
        }
    )


async def test_sponsor_knife_unique_floor_order_and_cancel():
    a = await make_account("bg", "a")
    helpers = [await make_account("bg", f"h{i}") for i in range(5)]
    p1, sku_id = await make_product("砍价商品", price="120.00", stock=10)
    p2, sku2 = await make_product("普通商品", price="60.00", stock=5)
    bargain_ids: list[str] = []
    product_ids = [p1, p2]
    try:
        activity = await _make_bargain(p1, sku_id, start="100.00", floor="80.00", knife="5.00")
        bargain_ids.append(activity["id"])
        launch = await bargain.sponsor(a.id, activity["id"], request_id="sp-1")
        assert launch["current_price"] == 100.0 and launch["status"] == "ongoing"
        # 幂等发起
        again = await bargain.sponsor(a.id, activity["id"], request_id="sp-1")
        assert again["idempotent"] is True and again["id"] == launch["id"]
        # 不能给自己砍
        with pytest.raises(DomainError) as exc:
            await bargain.knife(launch["id"], a.id)
        assert exc.value.code == "MALL_BARGAIN_SELF_HELP"
        # 四次助力刚好到底价
        for helper in helpers[:4]:
            result = await bargain.knife(launch["id"], helper.id)
            assert result["cut_amount"] == 5.0
        state = await bargain.get_launch(launch["id"])
        assert state["current_price"] == 80.0 and state["status"] == "success"
        assert state["knife_count"] == 4
        # 重复助力与到底后再助力都被拒绝
        with pytest.raises(DomainError) as exc:
            await bargain.knife(launch["id"], helpers[0].id)
        assert exc.value.code == "MALL_BARGAIN_LAUNCH_CLOSED"
        with pytest.raises(DomainError) as exc:
            await bargain.knife(launch["id"], helpers[4].id)
        assert exc.value.code == "MALL_BARGAIN_LAUNCH_CLOSED"
        # 同一活动再次发起受 limit_count=1 限制
        with pytest.raises(DomainError) as exc:
            await bargain.sponsor(a.id, activity["id"], request_id="sp-2")
        assert exc.value.code == "MALL_BARGAIN_LAUNCH_CLOSED" or exc.value.code == "MALL_BARGAIN_LIMIT_REACHED"

        # 到底价下单：价格=current_price，SKU 扣 1
        ordered = await bargain.create_bargain_order(a.id, launch_id=launch["id"], request_id="bo-1")
        assert ordered["order"]["pay_amount"] == 80.0 and ordered["order"]["source"] == "bargain"
        assert ordered["idempotent"] is False
        replay = await bargain.create_bargain_order(a.id, launch_id=launch["id"], request_id="bo-1")
        assert replay["idempotent"] is True and replay["order"]["id"] == ordered["order"]["id"]
        async with SessionLocal() as db:
            assert (await db.get(ProductSku, sku_id)).stock == 9
            launch_row = await db.get(MallBargainLaunch, launch["id"])
            assert launch_row.order_id == ordered["order"]["id"]
        # 已生成订单不可重复下单（不同 request_id）
        with pytest.raises(DomainError) as exc:
            await bargain.create_bargain_order(a.id, launch_id=launch["id"], request_id="bo-2")
        assert exc.value.code == "MALL_BARGAIN_ALREADY_ORDERED"
        # 取消未支付订单：库存回补、下单占位释放，可再次下单
        await checkout.cancel_order(a.id, ordered["order"]["id"])
        async with SessionLocal() as db:
            assert (await db.get(ProductSku, sku_id)).stock == 10
            launch_row = await db.get(MallBargainLaunch, launch["id"])
            assert launch_row.order_id == ""
        again_order = await bargain.create_bargain_order(a.id, launch_id=launch["id"], request_id="bo-3")
        assert again_order["order"]["id"] != ordered["order"]["id"]
    finally:
        await cleanup(a.id, *[h.id for h in helpers], product_ids=product_ids, bargain_ids=bargain_ids)


async def test_concurrent_knife_never_below_floor():
    a = await make_account("bc", "a")
    helpers = [await make_account("bc", f"h{i}") for i in range(10)]
    pid, sku_id = await make_product("砍价并发", price="120.00", stock=5)
    bargain_ids: list[str] = []
    try:
        activity = await _make_bargain(pid, sku_id, start="100.00", floor="90.00", knife="5.00")
        bargain_ids.append(activity["id"])
        launch = await bargain.sponsor(a.id, activity["id"])

        async def attempt(i: int):
            try:
                return await bargain.knife(launch["id"], helpers[i].id)
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt(i) for i in range(10)])
        winners = [r for r in results if isinstance(r, dict)]
        losers = [r for r in results if isinstance(r, DomainError)]
        assert len(winners) == 2, f"winners={len(winners)}"
        assert all(e.code in {"MALL_BARGAIN_LAUNCH_CLOSED", "MALL_BARGAIN_FLOOR_REACHED"} for e in losers)
        state = await bargain.get_launch(launch["id"])
        assert state["current_price"] == 90.0 and state["status"] == "success"
        async with SessionLocal() as db:
            knives = (
                await db.execute(select(MallBargainKnife).where(MallBargainKnife.launch_id == launch["id"]))
            ).scalars().all()
            assert len(knives) == 2
    finally:
        await cleanup(a.id, *[h.id for h in helpers], product_ids=[pid], bargain_ids=bargain_ids)


async def test_knife_duplicate_and_exhausted():
    a = await make_account("bd", "a")
    b = await make_account("bd", "b")
    pid, sku_id = await make_product("砍价重复", price="120.00", stock=5)
    bargain_ids: list[str] = []
    try:
        # 起始 102、底价 80，单次最多砍 5，同一助力人只能一次
        activity = await _make_bargain(pid, sku_id, start="102.00", floor="80.00", knife="5.00", limit_count=0)
        bargain_ids.append(activity["id"])
        launch = await bargain.sponsor(a.id, activity["id"])
        first = await bargain.knife(launch["id"], b.id)
        assert first["cut_amount"] == 5.0
        with pytest.raises(DomainError) as exc:
            await bargain.knife(launch["id"], b.id)
        assert exc.value.code == "MALL_BARGAIN_ALREADY_HELPED"
        # 不限次数可再次发起
        second = await bargain.sponsor(a.id, activity["id"], request_id="sp-2")
        assert second["id"] != launch["id"]
    finally:
        await cleanup(a.id, b.id, product_ids=[pid], bargain_ids=bargain_ids)


async def test_expire_and_close_launch():
    a = await make_account("be", "a")
    b = await make_account("be", "b")
    pid, sku_id = await make_product("砍价过期", price="120.00", stock=5)
    bargain_ids: list[str] = []
    try:
        activity = await _make_bargain(pid, sku_id, start="100.00", floor="80.00", knife="5.00", limit_count=3)
        bargain_ids.append(activity["id"])
        launch = await bargain.sponsor(a.id, activity["id"], request_id="e1")
        async with SessionLocal() as db:
            row = await db.get(MallBargainLaunch, launch["id"])
            row.expire_at = utcnow() - timedelta(minutes=1)
            await db.commit()
        with pytest.raises(DomainError) as exc:
            await bargain.knife(launch["id"], b.id)
        assert exc.value.code == "MALL_BARGAIN_LAUNCH_EXPIRED"
        result = await bargain.expire_launches()
        assert result["expired"] >= 1
        expired = await bargain.get_launch(launch["id"])
        assert expired["status"] == "expired"
        # 过期后不可下单
        with pytest.raises(DomainError) as exc:
            await bargain.create_bargain_order(a.id, launch_id=launch["id"], request_id="x")
        assert exc.value.code == "MALL_BARGAIN_NOT_SUCCESS"

        # 手动关闭
        second = await bargain.sponsor(a.id, activity["id"], request_id="e2")
        closed = await bargain.close_launch(a.id, second["id"])
        assert closed["status"] == "closed"
        with pytest.raises(DomainError) as exc:
            await bargain.knife(second["id"], b.id)
        assert exc.value.code == "MALL_BARGAIN_LAUNCH_CLOSED"
        # 非本人不能关闭
        third = await bargain.sponsor(a.id, activity["id"], request_id="e3")
        with pytest.raises(DomainError):
            await bargain.close_launch(b.id, third["id"])
    finally:
        await cleanup(a.id, b.id, product_ids=[pid], bargain_ids=bargain_ids)


async def test_concurrent_sponsor_respects_limit_count():
    a = await make_account("bs", "a")
    pid, sku_id = await make_product("砍价并发发起", price="120.00", stock=5)
    bargain_ids: list[str] = []
    try:
        activity = await _make_bargain(pid, sku_id, limit_count=1)
        bargain_ids.append(activity["id"])

        async def attempt(i: int):
            try:
                return await bargain.sponsor(a.id, activity["id"], request_id=f"sp-{i}")
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt(i) for i in range(5)])
        winners = [r for r in results if isinstance(r, dict)]
        losers = [r for r in results if isinstance(r, DomainError)]
        assert len(winners) == 1
        assert all(e.code == "MALL_BARGAIN_LIMIT_REACHED" for e in losers)
        async with SessionLocal() as db:
            rows = (
                await db.execute(select(MallBargainLaunch).where(MallBargainLaunch.bargain_id == activity["id"]))
            ).scalars().all()
            assert len(rows) == 1
    finally:
        await cleanup(a.id, product_ids=[pid], bargain_ids=bargain_ids)


async def test_feature_switch_and_validation():
    a = await make_account("bv", "a")
    pid, sku_id = await make_product("砍价校验", price="120.00", stock=5)
    bargain_ids: list[str] = []
    try:
        with pytest.raises(DomainError) as exc:
            await bargain.save_bargain(
                {
                    "product_id": pid,
                    "sku_id": sku_id,
                    "start_price": "50.00",
                    "floor_price": "80.00",
                    "starts_at": utcnow().isoformat(),
                    "ends_at": (utcnow() + timedelta(hours=1)).isoformat(),
                }
            )
        assert exc.value.status == 422
        activity = await _make_bargain(pid, sku_id)
        bargain_ids.append(activity["id"])
        await marketing.save_config({"bargain_enabled": False})
        with pytest.raises(DomainError) as exc:
            await bargain.sponsor(a.id, activity["id"])
        assert exc.value.code == "MALL_BARGAIN_DISABLED"
    finally:
        await marketing.save_config({"bargain_enabled": True})
        await cleanup(a.id, product_ids=[pid], bargain_ids=bargain_ids)
