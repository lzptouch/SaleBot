"""签到玩法：连续签到规则、每日记录与积分/成长值奖励。

业务日按 Asia/Shanghai（UTC+8）计算；`(account_id, sign_date)` 唯一约束保证
重复/并发签到只发一次奖励，流水幂等键 `sign:{account}:{date}`。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.modules.mall import activity, marketing, member, points
from app.modules.mall.models import MallSignRecord, MallSignRule
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict


async def save_rule(payload: dict[str, Any], rule_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSignRule, rule_id) if rule_id else None
            if rule_id and row is None:
                raise DomainError("MALL_SIGN_RULE_NOT_FOUND", "签到规则不存在", 404)
            days = int(payload.get("days", row.days if row else 0))
            if days < 1 or days > 366:
                raise DomainError("VALIDATION_ERROR", "连续天数应在 1~366 之间", 422)
            duplicate = await db.scalar(
                select(MallSignRule.id).where(MallSignRule.days == days, MallSignRule.id != (row.id if row else ""))
            )
            if duplicate:
                raise DomainError("MALL_SIGN_RULE_DUPLICATE", "该连续天数的规则已存在", 409)
            reward_integral = int(payload.get("reward_integral", row.reward_integral if row else 0))
            reward_growth = int(payload.get("reward_growth", row.reward_growth if row else 0))
            if reward_integral < 0 or reward_growth < 0:
                raise DomainError("VALIDATION_ERROR", "奖励不能为负数", 422)
            status = str(payload.get("status", row.status if row else "on"))
            if status not in {"on", "off"}:
                raise DomainError("VALIDATION_ERROR", "规则状态只能是 on / off", 422)
            if row is None:
                row = MallSignRule(id=gen_id("msgnr"), days=days, reward_integral=reward_integral, reward_growth=reward_growth)
                db.add(row)
            row.days = days
            row.reward_integral = reward_integral
            row.reward_growth = reward_growth
            row.is_cycle = bool(payload.get("is_cycle", row.is_cycle))
            row.status = status
            await db.flush()
            return model_dict(row)


async def delete_rule(rule_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSignRule, rule_id)
            if not row:
                raise DomainError("MALL_SIGN_RULE_NOT_FOUND", "签到规则不存在", 404)
            await db.delete(row)
            return {"id": rule_id, "deleted": True}


async def list_rules(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallSignRule)
        if not admin:
            stmt = stmt.where(MallSignRule.status == "on")
        rows = (await db.execute(stmt.order_by(MallSignRule.days))).scalars().all()
        return [model_dict(row) for row in rows]


async def list_records_admin(*, account_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallSignRecord)
        if account_id:
            stmt = stmt.where(MallSignRecord.account_id == account_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallSignRecord.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
    return {"items": [model_dict(row) for row in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def _record_dict(row: MallSignRecord | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return model_dict(row)


async def sign(account_id: str) -> dict[str, Any]:
    if not await marketing.feature_enabled("sign"):
        raise DomainError("MALL_SIGN_DISABLED", "签到活动已关闭", 409)
    moment = utcnow()
    today = activity.business_day_str(moment)
    yesterday = activity.previous_day(today)

    async def _existing() -> dict[str, Any] | None:
        async with SessionLocal() as db:
            row = await db.scalar(
                select(MallSignRecord).where(
                    MallSignRecord.account_id == account_id, MallSignRecord.sign_date == today
                )
            )
            if row is None:
                return None
            return {"record": model_dict(row), "already_signed": True, "days": int(row.days or 0),
                    "reward_integral": 0, "reward_growth": 0}

    existing = await _existing()
    if existing:
        return existing

    try:
        async with SessionLocal() as db:
            async with db.begin():
                rules = (
                    await db.execute(select(MallSignRule).where(MallSignRule.status == "on").order_by(MallSignRule.days))
                ).scalars().all()
                if not rules:
                    raise DomainError("MALL_SIGN_RULES_MISSING", "签到规则未配置", 409)
                latest = await db.scalar(
                    select(MallSignRecord)
                    .where(MallSignRecord.account_id == account_id, MallSignRecord.sign_date < today)
                    .order_by(MallSignRecord.sign_date.desc())
                    .limit(1)
                )
                consecutive = int(latest.days or 0) + 1 if latest and latest.sign_date == yesterday else 1
                rule_by_days = {int(rule.days): rule for rule in rules}
                rule = rule_by_days.get(consecutive)
                if rule is None:
                    cycle_rules = [row for row in rules if row.is_cycle]
                    if cycle_rules:
                        max_days = max(rule_by_days)
                        target_day = ((consecutive - 1) % max_days) + 1
                        rule = rule_by_days.get(target_day) or rule_by_days[min(rule_by_days)]
                reward_integral = int(rule.reward_integral or 0) if rule else 0
                reward_growth = int(rule.reward_growth or 0) if rule else 0
                record = MallSignRecord(
                    id=gen_id("msgnr"),
                    account_id=account_id,
                    sign_date=today,
                    days=consecutive,
                    reward_integral=reward_integral,
                    reward_growth=reward_growth,
                    rule_id=rule.id if rule else "",
                )
                db.add(record)
                await db.flush()
                ref_id = f"sign:{account_id}:{today}"
                if reward_integral > 0:
                    await points.grant_in_session(
                        db, account_id, reward_integral, reason="sign", ref_id=ref_id
                    )
                if reward_growth > 0:
                    await member.change_growth_in_session(
                        db, account_id, reward_growth, reason="sign", ref_id=ref_id
                    )
                record_data = model_dict(record)
    except IntegrityError:
        # 并发签到：另一请求已写入当日记录，返回已签结果（不重复发奖）
        existing = await _existing()
        if existing:
            return existing
        raise
    return {
        "record": record_data,
        "already_signed": False,
        "days": consecutive,
        "reward_integral": reward_integral,
        "reward_growth": reward_growth,
    }


async def calendar(account_id: str, *, month: str = "") -> dict[str, Any]:
    """当月签到日历：记录列表、连续天数、今日是否已签。"""
    moment = utcnow()
    today = activity.business_day_str(moment)
    month = month if month and len(month) == 7 else today[:7]
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallSignRecord)
                .where(
                    MallSignRecord.account_id == account_id,
                    MallSignRecord.sign_date >= f"{month}-01",
                    MallSignRecord.sign_date <= f"{month}-31",
                )
                .order_by(MallSignRecord.sign_date)
            )
        ).scalars().all()
        latest = await db.scalar(
            select(MallSignRecord)
            .where(MallSignRecord.account_id == account_id)
            .order_by(MallSignRecord.sign_date.desc())
            .limit(1)
        )
        total = await db.scalar(
            select(func.count()).select_from(MallSignRecord).where(MallSignRecord.account_id == account_id)
        )
    continuous = 0
    if latest and latest.sign_date in {today, activity.previous_day(today)}:
        continuous = int(latest.days or 0)
    return {
        "month": month,
        "today": today,
        "signed_today": any(row.sign_date == today for row in rows) or bool(
            latest and latest.sign_date == today
        ),
        "continuous_days": continuous,
        "total_days": int(total or 0),
        "records": [model_dict(row) for row in rows],
        "rules": await list_rules(),
    }


__all__ = [
    "calendar",
    "delete_rule",
    "list_records_admin",
    "list_rules",
    "save_rule",
    "sign",
]
