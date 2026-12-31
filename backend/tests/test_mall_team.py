"""阶段 3 拼团集成测试：开团/参团/成团、并发防超员、取消释放与过期失败退款。"""

from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.bootstrap.models import Order, Payment
from app.modules.mall import checkout, marketing, team, wallet
from app.modules.mall.models import (
    AccountBalance,
    MallRefundRequest,
    MallTeamActivity,
    MallTeamFollow,
    MallTeamFound,
    ProductSku,
)
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError
from tests.mall_phase3_helpers import cleanup, make_account, make_product, tag


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


async def _make_activity(product_id: str, sku_id: str, *, people: int = 2, stock: int = 5, price: str = "80.00") -> dict:
    now = utcnow()
    return await team.save_activity(
        {
            "product_id": product_id,
            "sku_id": sku_id,
            "team_price": price,
            "people_num": people,
            "time_limit_seconds": 3600,
            "starts_at": (now - timedelta(hours=1)).isoformat(),
            "ends_at": (now + timedelta(hours=2)).isoformat(),
            "stock": stock,
        }
    )


async def test_open_join_pay_success_and_idempotency():
    a = await make_account("t", "a")
    b = await make_account("t", "b")
    c = await make_account("t", "c")
    pid, sku_id = await make_product("拼团商品", price="100.00", stock=10)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id, people=2, stock=2)
        activity_ids.append(activity["id"])
        opened = await team.open_team(a.id, activity["id"], request_id="open-1")
        assert opened["order"]["pay_amount"] == 80.0 and opened["order"]["source"] == "team"
        assert opened["found"]["joined"] == 1 and opened["found"]["status"] == "open"
        # 幂等：同一 request_id 重复开团返回同一订单，不再扣库存
        again = await team.open_team(a.id, activity["id"], request_id="open-1")
        assert again["idempotent"] is True and again["order"]["id"] == opened["order"]["id"]
        async with SessionLocal() as db:
            act = await db.get(MallTeamActivity, activity["id"])
            assert act.stock == 1 and act.sold == 1
            sku = await db.get(ProductSku, sku_id)
            assert sku.stock == 9

        await checkout.pay_order(a.id, opened["order"]["id"], method="mock")
        found = await team.get_found(opened["found"]["id"])
        assert found["status"] == "open" and found["paid_count"] == 1

        joined = await team.join_team(b.id, opened["found"]["id"], request_id="join-1")
        assert joined["order"]["pay_amount"] == 80.0
        found = await team.get_found(opened["found"]["id"])
        assert found["joined"] == 2 and found["pending_count"] == 1
        await checkout.pay_order(b.id, joined["order"]["id"], method="mock")
        found = await team.get_found(opened["found"]["id"])
        assert found["status"] == "success" and found["paid_count"] == 2
        assert all(f["status"] == "joined" for f in found["follows"])

        # 已成团不可再加入
        with pytest.raises(DomainError) as exc:
            await team.join_team(c.id, opened["found"]["id"], request_id="join-2")
        assert exc.value.code == "MALL_TEAM_FOUND_CLOSED"

        mine = await team.my_founds(a.id)
        assert mine["total"] == 1
        mine_b = await team.my_founds(b.id)
        assert mine_b["total"] == 1 and mine_b["items"][0]["my_follow"]["is_leader"] is False
    finally:
        await cleanup(a.id, b.id, c.id, product_ids=[pid], team_activity_ids=activity_ids)


async def test_stock_one_concurrent_open_exactly_one_winner():
    buyers = [await make_account("tc", f"b{i}") for i in range(6)]
    pid, sku_id = await make_product("拼团库存1", price="100.00", stock=10)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id, people=2, stock=1)
        activity_ids.append(activity["id"])

        async def attempt(i: int):
            try:
                return await team.open_team(buyers[i].id, activity["id"], request_id=f"o-{i}")
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt(i) for i in range(6)])
        winners = [r for r in results if isinstance(r, dict)]
        losers = [r for r in results if isinstance(r, DomainError)]
        assert len(winners) == 1
        assert all(e.code in {"MALL_TEAM_OUT_OF_STOCK", "MALL_OUT_OF_STOCK"} for e in losers)
        async with SessionLocal() as db:
            act = await db.get(MallTeamActivity, activity["id"])
            assert act.stock == 0 and act.sold == 1
            sku = await db.get(ProductSku, sku_id)
            assert sku.stock == 9
    finally:
        await cleanup(*[b.id for b in buyers], product_ids=[pid], team_activity_ids=activity_ids)


async def test_concurrent_join_never_exceeds_need():
    leader = await make_account("tj", "leader")
    helpers = [await make_account("tj", f"h{i}") for i in range(5)]
    pid, sku_id = await make_product("拼团名额", price="100.00", stock=10)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id, people=3, stock=3)
        activity_ids.append(activity["id"])
        opened = await team.open_team(leader.id, activity["id"], request_id="L")
        await checkout.pay_order(leader.id, opened["order"]["id"], method="mock")
        found_id = opened["found"]["id"]

        async def attempt(i: int):
            try:
                return await team.join_team(helpers[i].id, found_id, request_id=f"J{i}")
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt(i) for i in range(5)])
        winners = [r for r in results if isinstance(r, dict)]
        losers = [r for r in results if isinstance(r, DomainError)]
        assert len(winners) == 2, f"winners={len(winners)}"
        assert all(e.code == "MALL_TEAM_FULL" for e in losers), [e.code for e in losers]
        async with SessionLocal() as db:
            found = await db.get(MallTeamFound, found_id)
            assert found.joined == 3
        # 两个占位订单支付后成团
        for result in winners:
            await checkout.pay_order(result["order"]["account_id"], result["order"]["id"], method="mock")
        found = await team.get_found(found_id)
        assert found["status"] == "success" and found["paid_count"] == 3
    finally:
        await cleanup(leader.id, *[h.id for h in helpers], product_ids=[pid], team_activity_ids=activity_ids)


async def test_cancel_unpaid_releases_seat_sku_and_activity_stock():
    a = await make_account("tk", "a")
    b = await make_account("tk", "b")
    c = await make_account("tk", "c")
    pid, sku_id = await make_product("拼团取消", price="100.00", stock=10)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id, people=2, stock=2)
        activity_ids.append(activity["id"])
        opened = await team.open_team(a.id, activity["id"], request_id="o")
        joined = await team.join_team(b.id, opened["found"]["id"], request_id="j")
        async with SessionLocal() as db:
            assert (await db.get(ProductSku, sku_id)).stock == 8
            assert (await db.get(MallTeamActivity, activity["id"])).stock == 0
        await checkout.cancel_order(b.id, joined["order"]["id"])
        found = await team.get_found(opened["found"]["id"])
        assert found["joined"] == 1 and found["status"] == "open"
        assert [f["status"] for f in found["follows"] if f["account_id"] == b.id] == ["cancelled"]
        async with SessionLocal() as db:
            assert (await db.get(ProductSku, sku_id)).stock == 9
            assert (await db.get(MallTeamActivity, activity["id"])).stock == 1
        # 同一账号同一团唯一（取消后不能重复参团），但释放的名额可被他人占用
        with pytest.raises(DomainError) as exc:
            await team.join_team(b.id, opened["found"]["id"], request_id="j2")
        assert exc.value.code == "MALL_TEAM_ALREADY_JOINED"
        reopened = await team.join_team(c.id, opened["found"]["id"], request_id="j3")
        assert reopened["order"]["id"] != joined["order"]["id"]
    finally:
        await cleanup(a.id, b.id, c.id, product_ids=[pid], team_activity_ids=activity_ids)


async def test_expire_fails_and_refunds_idempotently():
    a = await make_account("te", "a")
    b = await make_account("te", "b")
    pid, sku_id = await make_product("拼团过期", price="100.00", stock=10)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id, people=2, stock=2)
        activity_ids.append(activity["id"])
        # 用余额支付，验证失败退款原路回到钱包
        await wallet.credit(a.id, "100.00", reason="test", ref_id=f"test-credit-{tag()}")
        opened = await team.open_team(a.id, activity["id"], request_id="o")
        await checkout.pay_order(a.id, opened["order"]["id"], method="balance")
        joined = await team.join_team(b.id, opened["found"]["id"], request_id="j")
        async with SessionLocal() as db:
            found = await db.get(MallTeamFound, opened["found"]["id"])
            found.expire_at = utcnow() - timedelta(minutes=1)
            await db.commit()
            assert (await db.get(ProductSku, sku_id)).stock == 8
            assert (await db.get(MallTeamActivity, activity["id"])).stock == 0

        result = await team.expire_founds()
        assert result["expired"] == 1 and result["refunded"] == 1
        async with SessionLocal() as db:
            paid_order = await db.get(Order, opened["order"]["id"])
            assert paid_order.status == "refunded"
            assert float(paid_order.refunded_amount) == 80.0
            unpaid = await db.get(Order, joined["order"]["id"])
            assert unpaid.status == "cancelled"
            follows = (
                await db.execute(select(MallTeamFollow).where(MallTeamFollow.found_id == opened["found"]["id"]))
            ).scalars().all()
            by_account = {f.account_id: f.status for f in follows}
            assert by_account[a.id] == "refunded" and by_account[b.id] == "cancelled"
            found = await db.get(MallTeamFound, opened["found"]["id"])
            assert found.status == "failed"
            refunds = (
                await db.execute(select(Payment).where(Payment.order_id == paid_order.id, Payment.channel == "refund"))
            ).scalars().all()
            assert len(refunds) == 1
            requests = (
                await db.execute(select(MallRefundRequest).where(MallRefundRequest.order_id == paid_order.id))
            ).scalars().all()
            assert len(requests) == 1 and requests[0].status == "refunded"
            assert (await db.get(ProductSku, sku_id)).stock == 10
            assert (await db.get(MallTeamActivity, activity["id"])).stock == 2
            balance = await db.scalar(select(AccountBalance).where(AccountBalance.account_id == a.id))
            assert float(balance.balance) == 100.0

        # 重复执行不再退款/回补库存
        again = await team.expire_founds()
        assert again["expired"] == 0 and again["refunded"] == 0
        async with SessionLocal() as db:
            paid_order = await db.get(Order, opened["order"]["id"])
            assert float(paid_order.refunded_amount) == 80.0
            assert (await db.get(ProductSku, sku_id)).stock == 10
            assert (await db.get(MallTeamActivity, activity["id"])).stock == 2
    finally:
        await cleanup(a.id, b.id, product_ids=[pid], team_activity_ids=activity_ids)


async def test_admin_close_refunds_paid_member():
    a = await make_account("tcl", "a")
    pid, sku_id = await make_product("拼团后台关闭", price="100.00", stock=5)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id, people=2, stock=2)
        activity_ids.append(activity["id"])
        opened = await team.open_team(a.id, activity["id"], request_id="o")
        await checkout.pay_order(a.id, opened["order"]["id"], method="mock")
        result = await team.close_found(opened["found"]["id"])
        assert result["changed"] is True and result["refunded"] == 1
        closed = await team.get_found(opened["found"]["id"])
        assert closed["status"] == "closed"
        async with SessionLocal() as db:
            order = await db.get(Order, opened["order"]["id"])
            assert order.status == "refunded"
        # 再次关闭幂等
        assert (await team.close_found(opened["found"]["id"]))["changed"] is False
    finally:
        await cleanup(a.id, product_ids=[pid], team_activity_ids=activity_ids)


async def test_team_feature_switch_disables_open():
    a = await make_account("tsw", "a")
    pid, sku_id = await make_product("拼团开关", price="100.00", stock=5)
    activity_ids: list[str] = []
    try:
        activity = await _make_activity(pid, sku_id)
        activity_ids.append(activity["id"])
        await marketing.save_config({"team_enabled": False})
        with pytest.raises(DomainError) as exc:
            await team.open_team(a.id, activity["id"], request_id="o")
        assert exc.value.code == "MALL_TEAM_DISABLED"
    finally:
        await marketing.save_config({"team_enabled": True})
        await cleanup(a.id, product_ids=[pid], team_activity_ids=activity_ids)
        # 确保配置复位
        assert (await marketing.get_config())["team_enabled"] is True
