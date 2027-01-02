"""阶段 4 分销集成测试：资格/等级、关系链、佣金生成/结算/失效、账单与幂等并发。"""

from __future__ import annotations

import asyncio
import copy

import pytest
from sqlalchemy import select, update

from app.bootstrap.models import OrderItem
from app.modules.mall import checkout, distribution, marketing, promotion, refund, service
from app.modules.mall.models import (
    MallAccountLog,
    MallDistributionLevel,
    MallDistributionMember,
    MallDistributionOrderGoods,
    MallDistributionRelation,
)
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import cleanup, make_account, make_product, tag


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _restore_distribution_config():
    original = copy.deepcopy(await distribution.get_config())
    yield
    await distribution.save_config(original)


@pytest.fixture(autouse=True)
async def _isolate_distribution_levels():
    """关闭既有等级，保证用例创建的 1/2/3 级规则来自本用例；结束后恢复。"""
    async with SessionLocal() as db:
        async with db.begin():
            rows = (await db.execute(select(MallDistributionLevel))).scalars().all()
            saved = [(row.id, row.status) for row in rows]
            await db.execute(update(MallDistributionLevel).values(status="off"))
    yield
    async with SessionLocal() as db:
        async with db.begin():
            for level_id, status in saved:
                await db.execute(
                    update(MallDistributionLevel).where(MallDistributionLevel.id == level_id).values(status=status)
                )


async def _level(level: int, ratio: str, condition_type: str = "none", condition_value: str = "0") -> dict:
    return await distribution.save_level(
        {
            "name": f"L{level}-{level}",
            "level": level,
            "ratio": ratio,
            "condition_type": condition_type,
            "condition_value": condition_value,
        }
    )


async def _approve_all(accounts: list) -> None:
    for account in accounts:
        result = await distribution.apply(account.id)
        if result.get("application"):
            await distribution.review_application(
                result["application"]["id"], "approve", reviewer_id="admin_test"
            )


async def _member(account_id: str) -> MallDistributionMember:
    async with SessionLocal() as db:
        return await db.scalar(
            select(MallDistributionMember).where(MallDistributionMember.account_id == account_id)
        )


async def _records_for(account_id: str, order_id: str = "") -> list[MallDistributionOrderGoods]:
    async with SessionLocal() as db:
        stmt = select(MallDistributionOrderGoods).where(MallDistributionOrderGoods.account_id == account_id)
        if order_id:
            stmt = stmt.where(MallDistributionOrderGoods.order_id == order_id)
        return list((await db.execute(stmt)).scalars().all())


async def test_apply_review_freeze_and_member_management():
    a = await make_account("dz", "a")
    b = await make_account("dz", "b")
    level_ids: list[str] = []
    try:
        await distribution.save_config({"enabled": True, "auto_approve": False, "max_depth": 3})
        l1 = await _level(501, "0.05")
        level_ids.append(l1["id"])
        first = await distribution.apply(a.id, "申请分销")
        assert first["status"] == "pending" and first["idempotent"] is False
        with pytest.raises(DomainError) as exc:
            await distribution.apply(a.id)
        assert exc.value.code == "MALL_DISTRIBUTION_APPLY_PENDING"
        reviewed = await distribution.review_application(
            first["application"]["id"], "approve", reviewer_id="admin_1", note="通过"
        )
        assert reviewed["application"]["status"] == "approved"
        assert reviewed["member"]["is_distribution"] is True
        assert reviewed["member"]["level_id"] == l1["id"]
        again = await distribution.apply(a.id)
        assert again["idempotent"] is True and again["status"] == "approved"
        # 重复审核幂等
        idem = await distribution.review_application(
            first["application"]["id"], "approve", reviewer_id="admin_1"
        )
        assert idem["idempotent"] is True

        # 冻结后不能作为邀请人绑定
        member = await _member(a.id)
        frozen = await distribution.set_frozen(member.id, True)
        assert frozen["is_frozen"] is True
        with pytest.raises(DomainError) as exc:
            await distribution.bind_invite(b.id, invite_code=member.invite_code)
        assert exc.value.code == "MALL_DISTRIBUTION_FROZEN"
        await distribution.set_frozen(member.id, False)

        # 驳回后可再次申请
        pending_b = await distribution.apply(b.id)
        rejected = await distribution.review_application(
            pending_b["application"]["id"], "reject", reviewer_id="admin_1", note="资料不完整"
        )
        assert rejected["application"]["status"] == "rejected"
        reapply = await distribution.apply(b.id)
        assert reapply["status"] == "pending" and reapply["idempotent"] is False

        members = await distribution.list_members(is_distribution=True, keyword="", page=1)
        assert any(row["account_id"] == a.id for row in members["items"])
        applications = await distribution.list_applications(status="rejected")
        assert any(row["account_id"] == b.id for row in applications["items"])
        # 等级管理：删除使用中的等级被拒绝
        with pytest.raises(DomainError) as exc:
            await distribution.delete_level(l1["id"])
        assert exc.value.code == "MALL_DISTRIBUTION_LEVEL_IN_USE"
        # 手动改级
        l2 = await _level(502, "0.10")
        level_ids.append(l2["id"])
        changed = await distribution.set_member_level(member.id, l2["id"])
        assert changed["level_id"] == l2["id"]
    finally:
        await cleanup(a.id, b.id, distribution_level_ids=level_ids)


async def test_bind_chain_cycle_idempotent_and_rebuild():
    a = await make_account("dl", "a")
    b = await make_account("dl", "b")
    c = await make_account("dl", "c")
    d = await make_account("dl", "d")
    level_ids: list[str] = []
    try:
        await distribution.save_config({"enabled": True, "max_depth": 3, "level_up_enabled": False})
        l1 = await _level(501, "0.05")
        level_ids.append(l1["id"])
        await _approve_all([a, b, c])
        code_a = (await _member(a.id)).invite_code
        code_b = (await _member(b.id)).invite_code
        code_c = (await _member(c.id)).invite_code
        bound_b = await distribution.bind_invite(b.id, invite_code=code_a)
        assert bound_b["parent_account_id"] == a.id and len(bound_b["relations"]) == 1
        replay = await distribution.bind_invite(b.id, invite_code=code_a)
        assert replay["idempotent"] is True
        bound_c = await distribution.bind_invite(c.id, invite_code=code_b)
        assert {r["depth"] for r in bound_c["relations"]} == {1, 2}
        bound_d = await distribution.bind_invite(d.id, invite_code=code_c)
        assert {r["depth"] for r in bound_d["relations"]} == {1, 2, 3}
        # 已绑定其他上级不可覆盖
        with pytest.raises(DomainError) as exc:
            await distribution.bind_invite(d.id, invite_code=code_a)
        assert exc.value.code == "MALL_DISTRIBUTION_BOUND"
        # 自绑
        with pytest.raises(DomainError) as exc:
            await distribution.bind_invite(a.id, invite_code=code_a)
        assert exc.value.code == "MALL_DISTRIBUTION_SELF"
        # 循环：A 试图绑自己的下级 D
        with pytest.raises(DomainError) as exc:
            await distribution.bind_invite(a.id, invite_code=code_c)
        assert exc.value.code == "MALL_DISTRIBUTION_CYCLE"
        # 多级团队查询
        team = await distribution.team(a.id)
        assert team["counts"] == {1: 1, 2: 1, 3: 1}
        assert {item["account_id"] for item in (await distribution.team(a.id, depth=3))["items"]} == {d.id}
        # 管理员重建幂等
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(MallDistributionRelation.__table__.delete().where(MallDistributionRelation.id != ""))
        rebuilt1 = await distribution.rebuild_relations("admin_1")
        rebuilt2 = await distribution.rebuild_relations("admin_1")
        assert rebuilt1["relations"] == rebuilt2["relations"]
        assert rebuilt1["relations"] >= 6
        again = await distribution.team(a.id)
        assert again["counts"] == {1: 1, 2: 1, 3: 1}
        # 冻结的被邀请人也不能绑定
        member_d = await _member(d.id)
        await distribution.set_frozen(member_d.id, True)
        e = await make_account("dl", "e")
        try:
            with pytest.raises(DomainError) as exc:
                await distribution.bind_invite(d.id, invite_code=code_a)
            assert exc.value.code == "MALL_DISTRIBUTION_FROZEN" or exc.value.code == "MALL_DISTRIBUTION_BOUND"
        finally:
            await cleanup(e.id)
    finally:
        await cleanup(a.id, b.id, c.id, d.id, distribution_level_ids=level_ids)


async def test_level_upgrade_by_invites_and_marketing_hook():
    a = await make_account("du", "a")
    b = await make_account("du", "b")
    c = await make_account("du", "c")
    level_ids: list[str] = []
    try:
        await distribution.save_config({"enabled": True, "max_depth": 2, "level_up_enabled": True})
        l1 = await _level(501, "0.05", "none", "0")
        l2 = await _level(502, "0.10", "invite_count", "2")
        level_ids.extend([l1["id"], l2["id"]])
        await _approve_all([a])
        member_a = await _member(a.id)
        assert member_a.level_id == l1["id"]
        # 通过邀请码绑定第 1 个、第 2 个粉丝 → 邀请人数条件满足后自动升级
        await distribution.bind_invite(b.id, invite_code=member_a.invite_code)
        assert (await _member(a.id)).level_id == l1["id"]
        await marketing.save_config({"invite": {"enabled": False}})
        await distribution.bind_invite(c.id, invite_code=member_a.invite_code)
        assert (await _member(a.id)).level_id == l2["id"]
        # 关闭分销后无法申请/绑定
        await distribution.save_config({"enabled": False})
        with pytest.raises(DomainError) as exc:
            await distribution.apply(b.id)
        assert exc.value.code == "MALL_DISTRIBUTION_DISABLED"
        with pytest.raises(DomainError) as exc:
            await distribution.bind_invite(b.id, invite_code=member_a.invite_code)
        assert exc.value.code == "MALL_DISTRIBUTION_DISABLED"
    finally:
        await marketing.save_config({"invite": {"enabled": False}})
        await cleanup(a.id, b.id, c.id, distribution_level_ids=level_ids)


async def test_commission_generation_ratio_priority_base_discount_and_idempotency():
    a = await make_account("dc", "a")
    b = await make_account("dc", "b")
    c = await make_account("dc", "c")
    pid, sku_id = await make_product("分销实物", price="100.00", stock=10, delivery_type="physical")
    pid2, _sku2 = await make_product("分销虚拟", price="200.00", stock=5, delivery_type="virtual")
    product_ids = [pid, pid2]
    level_ids: list[str] = []
    goods_ids: list[str] = []
    coupon_ids: list[str] = []
    try:
        await distribution.save_config(
            {"enabled": True, "max_depth": 2, "default_ratio": 0.02, "settle_days": 7, "level_up_enabled": False}
        )
        l1 = await _level(501, "0.05")
        l2 = await _level(502, "0.10")
        level_ids.extend([l1["id"], l2["id"]])
        await _approve_all([a, b])
        code_a = (await _member(a.id)).invite_code
        await distribution.bind_invite(b.id, invite_code=code_a)
        await _approve_all([b])
        await distribution.bind_invite(c.id, invite_code=(await _member(b.id)).invite_code)
        # B 设为 L2，A 保持 L1
        await distribution.set_member_level((await _member(a.id)).id, l1["id"])
        await distribution.set_member_level((await _member(b.id)).id, l2["id"])
        goods = await distribution.upsert_goods(
            {
                "product_id": pid,
                "is_distribution": True,
                "ratio": "0.08",
                "level_ratios": {l1["id"]: "0.15"},
            }
        )
        goods_ids.append(goods["id"])
        # 下单：实物商品，使用 20 元券，实付 80
        coupon = await promotion.create_coupon(
            {
                "title": "分销测试券",
                "type": "cash",
                "threshold_amount": 0,
                "discount_amount": 20,
                "valid_type": "relative",
                "valid_days": 7,
            }
        )
        coupon_ids.append(coupon["id"])
        claimed = await promotion.claim_coupon(c.id, coupon["id"])
        created = await checkout.create_order(
            c.id,
            [{"sku_id": sku_id, "quantity": 1}],
            request_id=f"dist-{tag()}",
            user_coupon_id=claimed["id"],
            receiver_name="测试", receiver_phone="13800000000", receiver_address="测试地址",
        )
        order_id = created["order"]["id"]
        await checkout.pay_order(c.id, order_id, method="mock")

        rows_b = await _records_for(b.id, order_id)
        rows_a = await _records_for(a.id, order_id)
        assert len(rows_b) == 1 and len(rows_a) == 1
        rb, ra = rows_b[0], rows_a[0]
        assert rb.level == 1 and float(rb.base_amount) == 80.0
        # B 的等级 L2 不在 level_ratios 中 → 回退商品比例 0.08
        assert float(rb.ratio) == 0.08 and float(rb.commission_amount) == 6.4
        # A 的等级 L1 命中 level_ratios → 0.15（优先级高于商品比例）
        assert ra.level == 2 and float(ra.ratio) == 0.15 and float(ra.commission_amount) == 12.0
        assert rb.status == "pending" and ra.status == "pending"

        # 重复生成（含并发）不重复分佣
        results = await asyncio.gather(*[distribution.generate_for_order(order_id) for _ in range(5)])
        assert all(int(r.get("created") or 0) == 0 for r in results)
        rows_b = await _records_for(b.id, order_id)
        rows_a = await _records_for(a.id, order_id)
        assert len(rows_b) == 1 and len(rows_a) == 1

        # 修改比例不影响已生成佣金快照
        await distribution.upsert_goods({"product_id": pid, "ratio": "0.20", "level_ratios": {}})
        async with SessionLocal() as db:
            row_b = await db.get(MallDistributionOrderGoods, rb.id)
            assert float(row_b.ratio) == 0.08
        # 未配置分销的商品不分佣
        created2 = await checkout.create_order(
            c.id, [{"sku_id": _sku2, "quantity": 1}], request_id=f"dist2-{tag()}",
            receiver_name="测试", receiver_phone="13800000000", receiver_address="测试地址",
        )
        await checkout.pay_order(c.id, created2["order"]["id"], method="mock")
        assert await _records_for(b.id, created2["order"]["id"]) == []

        # max_depth=1 时只分一级
        await distribution.save_config({"max_depth": 1})
        created3 = await checkout.create_order(
            c.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"dist3-{tag()}",
            receiver_name="测试", receiver_phone="13800000000", receiver_address="测试地址",
        )
        await checkout.pay_order(c.id, created3["order"]["id"], method="mock")
        assert len(await _records_for(b.id, created3["order"]["id"])) == 1
        assert await _records_for(a.id, created3["order"]["id"]) == []

        # 冻结的受益人不再获得新佣金
        await distribution.set_frozen((await _member(b.id)).id, True)
        created4 = await checkout.create_order(
            c.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"dist4-{tag()}",
            receiver_name="测试", receiver_phone="13800000000", receiver_address="测试地址",
        )
        await checkout.pay_order(c.id, created4["order"]["id"], method="mock")
        assert await _records_for(b.id, created4["order"]["id"]) == []
    finally:
        await distribution.save_config({"max_depth": 1})
        await cleanup(
            a.id, b.id, c.id, product_ids=product_ids, coupon_ids=coupon_ids,
            distribution_level_ids=level_ids, distribution_goods_ids=goods_ids,
        )


async def test_refund_invalidates_pending_and_settle_credits_wallet_once():
    a = await make_account("ds", "a")
    b = await make_account("ds", "b")
    c = await make_account("ds", "c")
    pid, sku_id = await make_product("分销结算", price="100.00", stock=10, delivery_type="physical")
    level_ids: list[str] = []
    goods_ids: list[str] = []
    try:
        await distribution.save_config(
            {"enabled": True, "max_depth": 1, "default_ratio": 0.1, "settle_days": 7, "level_up_enabled": False}
        )
        l1 = await _level(501, "0.10")
        level_ids.append(l1["id"])
        await _approve_all([a])
        await distribution.bind_invite(b.id, invite_code=(await _member(a.id)).invite_code)
        goods = await distribution.upsert_goods({"product_id": pid, "is_distribution": True, "ratio": "0.10"})
        goods_ids.append(goods["id"])
        # 退款路径：支付后未结算，售后退款 → 佣金 invalid
        created = await checkout.create_order(
            b.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"ref-{tag()}",
            receiver_name="测试", receiver_phone="13800000000", receiver_address="测试地址",
        )
        order_id = created["order"]["id"]
        await checkout.pay_order(b.id, order_id, method="mock")
        rows = await _records_for(a.id, order_id)
        assert len(rows) == 1 and rows[0].status == "pending"
        async with SessionLocal() as db:
            item = await db.scalar(select(OrderItem).where(OrderItem.order_id == order_id))
        req = await refund.create_request(
            b.id, order_id, {"order_item_id": item.id, "type": "refund_only", "amount": "100.00", "reason": "不想要了"}
        )
        await refund.review_request(req["id"], "approve")
        rows = await _records_for(a.id, order_id)
        assert rows[0].status == "invalid" and "refund" in rows[0].invalid_reason
        # 结算路径：实物订单支付后 pending，结算等待期内不结算；确认收货后结算入账
        created2 = await checkout.create_order(
            b.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"set-{tag()}",
            receiver_name="测试", receiver_phone="13800000000", receiver_address="测试地址",
        )
        order2 = created2["order"]["id"]
        await checkout.pay_order(b.id, order2, method="mock")
        rows2 = await _records_for(a.id, order2)
        assert len(rows2) == 1 and rows2[0].status == "pending"
        before = await checkout.get_balance(a.id)
        noop = await distribution.settle_pending()
        assert noop["settled"] == 0
        await service.ship_order(order2, "SF-DIST-001")
        await service.confirm_order(order2, b.id)
        rows2 = await _records_for(a.id, order2)
        assert rows2[0].status == "settled" and rows2[0].settle_at is not None
        after = await checkout.get_balance(a.id)
        assert round(after["balance"] - before["balance"], 2) == 10.0
        # 并发/重复结算只入账一次
        results = await asyncio.gather(*[distribution.settle_pending() for _ in range(5)])
        assert sum(int(r["settled"]) for r in results) == 0
        final = await checkout.get_balance(a.id)
        assert final["balance"] == after["balance"]
        async with SessionLocal() as db:
            logs = (
                await db.execute(
                    select(MallAccountLog).where(
                        MallAccountLog.account_id == a.id,
                        MallAccountLog.reason == "commission_settle",
                    )
                )
            ).scalars().all()
            assert len(logs) == 1

        # 月账单
        summary = await distribution.month_bill(a.id)
        assert summary["items"]
        month = summary["items"][0]["month"]
        detail = await distribution.month_bill(a.id, month=month)
        assert detail["settled_total"] == 10.0 and detail["invalid_total"] == 10.0
        assert detail["order_count"] >= 2
        # 结算后再退款：已结算佣金标记人工处理，不自动扣回
        req2 = await refund.create_request(
            b.id, order2, {"order_item_id": (rows2[0].order_item_id), "type": "refund_only", "amount": "100.00", "reason": "售后"}
        )
        await refund.review_request(req2["id"], "approve")
        rows2 = await _records_for(a.id, order2)
        assert rows2[0].status == "settled" and rows2[0].invalid_reason == "refund_after_settled_manual"
        assert (await checkout.get_balance(a.id))["balance"] == final["balance"]
    finally:
        await distribution.save_config({"max_depth": 1})
        await cleanup(a.id, b.id, c.id, product_ids=[pid], distribution_level_ids=level_ids, distribution_goods_ids=goods_ids)


async def test_distribution_config_validation_and_overview():
    a = await make_account("dv", "a")
    level_ids: list[str] = []
    try:
        with pytest.raises(DomainError) as exc:
            await distribution.save_config({"max_depth": 4})
        assert exc.value.status == 422
        with pytest.raises(DomainError) as exc:
            await distribution.save_config({"default_ratio": 1.5})
        assert exc.value.status == 422
        with pytest.raises(DomainError) as exc:
            await distribution.save_config({"settle_days": -1})
        assert exc.value.status == 422
        await distribution.save_config({"enabled": False})
        with pytest.raises(DomainError) as exc:
            await distribution.apply(a.id)
        assert exc.value.code == "MALL_DISTRIBUTION_DISABLED"
        await distribution.save_config({"enabled": True, "max_depth": 2, "auto_approve": True})
        l1 = await _level(501, "0.05")
        level_ids.append(l1["id"])
        applied = await distribution.apply(a.id)
        assert applied["status"] == "approved" and applied["application"]["reviewed_by"] == "system"
        overview = await distribution.overview(a.id)
        assert overview["enabled"] is True and overview["member"]["is_distribution"] is True
        assert overview["level"]["id"] == l1["id"]
        assert overview["invite_code"] and overview["invite_link"].endswith(overview["invite_code"])
        assert overview["commission"]["total"] == 0.0
        poster = await distribution.poster(a.id)
        assert poster["invite_code"] == overview["invite_code"]
        month = await distribution.month_bill(a.id)
        assert month["items"] == []
    finally:
        await cleanup(a.id, distribution_level_ids=level_ids)
