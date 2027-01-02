"""阶段 3 签到集成测试：连续天数/循环奖励/重复签到/并发/业务日边界。"""

from __future__ import annotations

import asyncio
from datetime import datetime

import pytest
from sqlalchemy import delete, insert, select

from app.modules.mall import activity, marketing, member, sign
from app.modules.mall.models import MallPointAccount, MallSignRecord, MallSignRule
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import cleanup, make_account


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _isolate_sign_rules():
    """用例期间移除既有规则，保证规则集隔离（同日规则唯一约束也需隔离）；结束后恢复。"""
    async with SessionLocal() as db:
        async with db.begin():
            rows = (await db.execute(select(MallSignRule))).scalars().all()
            saved = [
                {
                    "id": row.id,
                    "days": row.days,
                    "reward_integral": row.reward_integral,
                    "reward_growth": row.reward_growth,
                    "is_cycle": row.is_cycle,
                    "status": row.status,
                }
                for row in rows
            ]
            await db.execute(delete(MallSignRule))
    try:
        yield
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                for data in saved:
                    await db.execute(insert(MallSignRule).values(**data))


async def _make_rules() -> list[str]:
    ids = []
    for days, reward, growth in ((1, 10, 1), (2, 20, 2), (3, 30, 3)):
        row = await sign.save_rule(
            {"days": days, "reward_integral": reward, "reward_growth": growth, "is_cycle": True}
        )
        ids.append(row["id"])
    return ids


async def _points_balance(account_id: str) -> int:
    async with SessionLocal() as db:
        account = await db.scalar(select(MallPointAccount).where(MallPointAccount.account_id == account_id))
        return int(account.balance or 0) if account else 0


async def _growth(account_id: str) -> int:
    profile = await member.get_profile(account_id)
    return int(profile.get("growth_value") or 0)


async def test_sign_flow_repeat_and_calendar():
    a = await make_account("sg", "a")
    rule_ids = await _make_rules()
    try:
        first = await sign.sign(a.id)
        assert first["already_signed"] is False and first["days"] == 1
        assert first["reward_integral"] == 10 and first["reward_growth"] == 1
        assert await _points_balance(a.id) == 10
        assert await _growth(a.id) == 1
        # 重复签到返回已签，不重复发奖
        again = await sign.sign(a.id)
        assert again["already_signed"] is True and again["days"] == 1
        assert await _points_balance(a.id) == 10
        assert await _growth(a.id) == 1
        cal = await sign.calendar(a.id)
        assert cal["signed_today"] is True and cal["continuous_days"] == 1
        assert cal["total_days"] == 1 and len(cal["records"]) == 1
        assert len(cal["rules"]) == 3
        # 流水幂等键正确
        async with SessionLocal() as db:
            records = (
                await db.execute(select(MallSignRecord).where(MallSignRecord.account_id == a.id))
            ).scalars().all()
            assert len(records) == 1 and records[0].sign_date == cal["today"]
    finally:
        await cleanup(a.id, sign_rule_ids=rule_ids)


async def test_consecutive_and_cycle_rewards():
    b = await make_account("sg", "b")
    c = await make_account("sg", "c")
    rule_ids = await _make_rules()
    today = activity.business_day_str()
    yesterday = activity.previous_day(today)
    try:
        async with SessionLocal() as db:
            async with db.begin():
                db.add(MallSignRecord(account_id=b.id, sign_date=yesterday, days=1, reward_integral=10, reward_growth=1))
                db.add(MallSignRecord(account_id=c.id, sign_date=yesterday, days=3, reward_integral=30, reward_growth=3))
        second = await sign.sign(b.id)
        assert second["days"] == 2 and second["reward_integral"] == 20 and second["reward_growth"] == 2
        # 连续 3 天后循环回第 1 天奖励
        fourth = await sign.sign(c.id)
        assert fourth["days"] == 4 and fourth["reward_integral"] == 10 and fourth["reward_growth"] == 1
    finally:
        await cleanup(b.id, c.id, sign_rule_ids=rule_ids)


async def test_concurrent_sign_only_one_record_and_one_reward():
    d = await make_account("sg", "d")
    rule_ids = await _make_rules()
    try:
        async def attempt():
            try:
                return await sign.sign(d.id)
            except DomainError as exc:
                return exc

        results = await asyncio.gather(*[attempt() for _ in range(10)])
        fresh = [r for r in results if isinstance(r, dict) and r["already_signed"] is False]
        assert len(fresh) == 1, f"fresh={len(fresh)} errors={[r.code for r in results if isinstance(r, DomainError)]}"
        assert await _points_balance(d.id) == 10
        async with SessionLocal() as db:
            records = (
                await db.execute(select(MallSignRecord).where(MallSignRecord.account_id == d.id))
            ).scalars().all()
            assert len(records) == 1
            flows = await _points_balance(d.id)
            assert flows == 10
    finally:
        await cleanup(d.id, sign_rule_ids=rule_ids)


async def test_sign_without_rules_rejected():
    e = await make_account("sg", "e")
    try:
        with pytest.raises(DomainError) as exc:
            await sign.sign(e.id)
        assert exc.value.code == "MALL_SIGN_RULES_MISSING"
    finally:
        await cleanup(e.id)


async def test_sign_feature_switch():
    f = await make_account("sg", "f")
    rule_ids = await _make_rules()
    try:
        await marketing.save_config({"sign_enabled": False})
        with pytest.raises(DomainError) as exc:
            await sign.sign(f.id)
        assert exc.value.code == "MALL_SIGN_DISABLED"
    finally:
        await marketing.save_config({"sign_enabled": True})
        await cleanup(f.id, sign_rule_ids=rule_ids)


def test_business_day_uses_shanghai_timezone():
    # UTC 16:30 已是上海次日 00:30
    assert activity.business_day_str(datetime(2026, 12, 31, 16, 30)) == "2027-01-01"
    assert activity.business_day_str(datetime(2026, 12, 31, 15, 59)) == "2026-12-31"
    assert activity.previous_day("2027-01-01") == "2026-12-31"


async def test_sign_rule_validation():
    with pytest.raises(DomainError) as exc:
        await sign.save_rule({"days": 0, "reward_integral": 1})
    assert exc.value.status == 422
    with pytest.raises(DomainError) as exc:
        await sign.save_rule({"days": 1, "reward_integral": -1})
    assert exc.value.status == 422
    # 清理可能创建的规则
    async with SessionLocal() as db:
        rows = (
            await db.execute(select(MallSignRule).where(MallSignRule.days == 1, MallSignRule.reward_integral == 0))
        ).scalars().all()
        for row in rows:
            await db.delete(row)
        await db.commit()
