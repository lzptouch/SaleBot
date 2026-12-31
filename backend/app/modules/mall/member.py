"""会员等级、成长值、支付密码与会员档案。

会员折扣只作为计价输入之一，订单创建时仍由 `pricing.quote_order` 统一计算并写入订单快照。
成长值与余额/积分一样写流水，通过 `(account_id, asset_type, ref_id)` 唯一约束保证发放幂等。
"""

from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Account
from app.modules.mall.models import MallAccountLog, MallMemberLevel, MallMemberProfile
from app.modules.mall.money import ZERO, money
from app.modules.mall.wallet import _existing_log
from app.platform.identity.auth import hash_password, verify_password
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError

PAY_PASSWORD_RE = re.compile(r"^\d{6}$")
PAY_PASSWORD_MAX_FAILURES = 5
PAY_PASSWORD_LOCK_MINUTES = 15

DEFAULT_LEVELS: tuple[dict[str, Any], ...] = (
    {
        "id": "mlvl_normal",
        "name": "普通会员",
        "growth_threshold": 0,
        "discount_rate": "1.000",
        "benefits": ["商城购物", "积分抵现"],
        "sort_order": 0,
    },
    {
        "id": "mlvl_silver",
        "name": "白银会员",
        "growth_threshold": 1000,
        "discount_rate": "0.980",
        "benefits": ["会员价 98 折", "积分翻倍活动"],
        "sort_order": 1,
    },
    {
        "id": "mlvl_gold",
        "name": "黄金会员",
        "growth_threshold": 5000,
        "discount_rate": "0.950",
        "benefits": ["会员价 95 折", "专属客服通道"],
        "sort_order": 2,
    },
    {
        "id": "mlvl_diamond",
        "name": "钻石会员",
        "growth_threshold": 10000,
        "discount_rate": "0.900",
        "benefits": ["会员价 9 折", "优先发货"],
        "sort_order": 3,
    },
)


def _level_dict(row: MallMemberLevel) -> dict[str, Any]:
    return {
        "id": row.id,
        "name": row.name,
        "growth_threshold": int(row.growth_threshold or 0),
        "discount_rate": float(row.discount_rate or 1),
        "icon": row.icon or "",
        "benefits": list(row.benefits or []),
        "sort_order": int(row.sort_order or 0),
        "status": row.status,
    }


def _profile_dict(profile: MallMemberProfile, level: MallMemberLevel | None) -> dict[str, Any]:
    return {
        "id": profile.id,
        "account_id": profile.account_id,
        "level_id": profile.level_id,
        "level": _level_dict(level) if level else None,
        "group_id": profile.group_id,
        "growth_value": int(profile.growth_value or 0),
        "total_consume": float(profile.total_consume or 0),
        "pay_password_set": bool(profile.pay_password_hash),
        "pay_password_locked": bool(
            profile.pay_password_locked_until and profile.pay_password_locked_until > utcnow()
        ),
    }


async def ensure_default_levels(db) -> None:
    count = await db.scalar(select(func.count()).select_from(MallMemberLevel))
    if int(count or 0) > 0:
        return
    for item in DEFAULT_LEVELS:
        db.add(
            MallMemberLevel(
                id=item["id"],
                name=item["name"],
                growth_threshold=item["growth_threshold"],
                discount_rate=Decimal(item["discount_rate"]),
                benefits=item["benefits"],
                sort_order=item["sort_order"],
                status="on",
            )
        )
    await db.flush()


async def _ensure_profile(db, account_id: str) -> MallMemberProfile:
    profile = await db.scalar(
        select(MallMemberProfile).where(MallMemberProfile.account_id == account_id)
    )
    if profile is not None:
        return profile
    await ensure_default_levels(db)
    level = await db.scalar(
        select(MallMemberLevel)
        .where(MallMemberLevel.status == "on")
        .order_by(MallMemberLevel.growth_threshold, MallMemberLevel.sort_order)
        .limit(1)
    )
    profile = MallMemberProfile(
        account_id=account_id,
        level_id=level.id if level else "",
        growth_value=0,
        total_consume=ZERO,
    )
    db.add(profile)
    await db.flush()
    return profile


async def _evaluate_level(db, profile: MallMemberProfile) -> MallMemberLevel | None:
    levels = (
        await db.execute(
            select(MallMemberLevel)
            .where(MallMemberLevel.status == "on")
            .order_by(MallMemberLevel.growth_threshold, MallMemberLevel.sort_order)
        )
    ).scalars().all()
    if not levels:
        return None
    target = levels[0]
    for level in levels:
        if int(level.growth_threshold or 0) <= int(profile.growth_value or 0):
            target = level
    current = await db.get(MallMemberLevel, profile.level_id) if profile.level_id else None
    # 自动升级只升不降；后台可显式调整等级。避免后台把门槛改高时把存量会员自动降级。
    if current is None or int(target.sort_order or 0) > int(current.sort_order or 0):
        profile.level_id = target.id
        return target
    return current


async def get_levels(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        async with db.begin():
            await ensure_default_levels(db)
            stmt = select(MallMemberLevel)
            if not admin:
                stmt = stmt.where(MallMemberLevel.status == "on")
            rows = (
                await db.execute(
                    stmt.order_by(MallMemberLevel.growth_threshold, MallMemberLevel.sort_order)
                )
            ).scalars().all()
            return [_level_dict(row) for row in rows]


async def save_level(level_id: str = "", payload: dict[str, Any] | None = None) -> dict[str, Any]:
    data = payload or {}
    async with SessionLocal() as db:
        async with db.begin():
            await ensure_default_levels(db)
            row = await db.get(MallMemberLevel, level_id) if level_id else None
            if level_id and row is None:
                raise DomainError("MALL_MEMBER_LEVEL_NOT_FOUND", "会员等级不存在", 404)
            name = str(data.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "会员等级名称不能为空", 422)
            threshold = int(data.get("growth_threshold", row.growth_threshold if row else 0))
            if threshold < 0:
                raise DomainError("VALIDATION_ERROR", "成长值门槛不能小于 0", 422)
            rate = Decimal(str(data.get("discount_rate", row.discount_rate if row else "1")))
            if rate <= 0 or rate > 1:
                raise DomainError("VALIDATION_ERROR", "会员折扣必须在 0~1 之间", 422)
            duplicate = await db.scalar(
                select(MallMemberLevel.id).where(
                    MallMemberLevel.name == name,
                    MallMemberLevel.id != (row.id if row else ""),
                )
            )
            if duplicate:
                raise DomainError("MALL_MEMBER_LEVEL_DUPLICATE", "会员等级名称已存在", 409)
            if row is None:
                row = MallMemberLevel(name=name)
                db.add(row)
            row.name = name
            row.growth_threshold = threshold
            row.discount_rate = rate
            row.icon = str(data.get("icon") or (row.icon if row else ""))[:255]
            if "benefits" in data:
                benefits = data.get("benefits")
                if benefits is not None and not isinstance(benefits, list):
                    raise DomainError("VALIDATION_ERROR", "权益 benefits 必须为数组", 422)
                row.benefits = benefits
            row.sort_order = int(data.get("sort_order", row.sort_order or 0))
            row.status = str(data.get("status") or row.status or "on")
            await db.flush()
            return _level_dict(row)


async def get_discount_rate(db, account_id: str) -> Decimal:
    """下单计价读取会员折扣；没有会员档案/等级或等级停用时不打折。"""
    if not account_id:
        return Decimal("1")
    profile = await db.scalar(
        select(MallMemberProfile).where(MallMemberProfile.account_id == account_id)
    )
    if profile is None or not profile.level_id:
        return Decimal("1")
    level = await db.get(MallMemberLevel, profile.level_id)
    if level is None or level.status != "on":
        return Decimal("1")
    rate = Decimal(level.discount_rate or Decimal("1"))
    return rate if Decimal("0") < rate <= Decimal("1") else Decimal("1")


async def _profile_summary(db, account_id: str) -> dict[str, Any]:
    profile = await _ensure_profile(db, account_id)
    level = await db.get(MallMemberLevel, profile.level_id) if profile.level_id else None
    next_level = await db.scalar(
        select(MallMemberLevel)
        .where(
            MallMemberLevel.status == "on",
            MallMemberLevel.growth_threshold > int(profile.growth_value or 0),
        )
        .order_by(MallMemberLevel.growth_threshold)
        .limit(1)
    )
    data = _profile_dict(profile, level)
    data["next_level"] = (
        {
            "id": next_level.id,
            "name": next_level.name,
            "growth_threshold": int(next_level.growth_threshold or 0),
            "gap": int(next_level.growth_threshold or 0) - int(profile.growth_value or 0),
        }
        if next_level
        else None
    )
    return data


async def get_profile(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            return await _profile_summary(db, account_id)


async def change_growth_in_session(
    db,
    account_id: str,
    delta: int,
    *,
    reason: str,
    ref_id: str,
    allow_negative: bool = False,
) -> dict[str, Any]:
    """在调用方事务内变更成长值；同 ref_id 幂等。自动升级且不降级。"""
    value = int(delta)
    if value == 0:
        raise DomainError("VALIDATION_ERROR", "成长值变动不能为 0", 422)
    profile = await _ensure_profile(db, account_id)
    locked = await db.scalar(
        select(MallMemberProfile)
        .where(MallMemberProfile.account_id == account_id)
        .with_for_update()
    )
    profile = locked or profile
    existing = await _existing_log(db, account_id, "growth", ref_id)
    if existing is not None:
        return {
            "id": existing.id,
            "growth_value": int(existing.balance_after or 0),
            "change": float(existing.change or 0),
            "reason": existing.reason,
            "ref_id": existing.ref_id,
            "idempotent": True,
        }
    new_value = int(profile.growth_value or 0) + value
    if new_value < 0:
        raise DomainError("MALL_GROWTH_NOT_ENOUGH", "成长值不能小于 0", 409)
    profile.growth_value = new_value
    if allow_negative or value > 0:
        await _evaluate_level(db, profile)
    row = MallAccountLog(
        account_id=account_id,
        asset_type="growth",
        change=Decimal(value),
        balance_after=Decimal(new_value),
        frozen_after=ZERO,
        reason=reason[:64],
        ref_id=ref_id[:128],
    )
    db.add(row)
    await db.flush()
    return {
        "id": row.id,
        "growth_value": new_value,
        "change": value,
        "reason": reason,
        "ref_id": ref_id,
        "idempotent": False,
    }


async def add_growth(
    account_id: str,
    growth: int,
    *,
    reason: str,
    ref_id: str,
) -> dict[str, Any] | None:
    if int(growth) <= 0:
        return None
    async with SessionLocal() as db:
        async with db.begin():
            return await change_growth_in_session(
                db, account_id, int(growth), reason=reason, ref_id=ref_id
            )


async def add_consume(account_id: str, amount: Any, *, ref_id: str) -> dict[str, Any] | None:
    """累计消费并同步成长值；与支付流水同一幂等 ref。"""
    value = money(amount)
    if value <= 0:
        return None
    async with SessionLocal() as db:
        async with db.begin():
            profile = await _ensure_profile(db, account_id)
            locked = await db.scalar(
                select(MallMemberProfile)
                .where(MallMemberProfile.account_id == account_id)
                .with_for_update()
            )
            profile = locked or profile
            existing = await _existing_log(db, account_id, "growth", ref_id)
            if existing is not None:
                return {"idempotent": True, "growth_value": int(existing.balance_after or 0)}
            profile.total_consume = money(profile.total_consume) + value
            await change_growth_in_session(
                db,
                account_id,
                int(value),
                reason="order_consume",
                ref_id=ref_id,
            )
            return {"idempotent": False, "growth_value": int(profile.growth_value or 0)}


async def _verify_pay_password_impl(db, profile: MallMemberProfile, password: str) -> DomainError | None:
    now = utcnow()
    if not profile.pay_password_hash:
        return DomainError("MALL_PAY_PASSWORD_NOT_SET", "请先设置支付密码", 409)
    if profile.pay_password_locked_until and profile.pay_password_locked_until > now:
        return DomainError("MALL_PAY_PASSWORD_LOCKED", "支付密码错误次数过多，请稍后再试", 409)
    if verify_password(password, profile.pay_password_hash):
        profile.pay_password_failed_count = 0
        profile.pay_password_locked_until = None
        return None
    profile.pay_password_failed_count = int(profile.pay_password_failed_count or 0) + 1
    if profile.pay_password_failed_count >= PAY_PASSWORD_MAX_FAILURES:
        profile.pay_password_failed_count = 0
        profile.pay_password_locked_until = now + timedelta(minutes=PAY_PASSWORD_LOCK_MINUTES)
        return DomainError("MALL_PAY_PASSWORD_LOCKED", "支付密码错误次数过多，已锁定 15 分钟", 409)
    return DomainError(
        "MALL_PAY_PASSWORD_INVALID",
        f"支付密码错误，还可尝试 {PAY_PASSWORD_MAX_FAILURES - profile.pay_password_failed_count} 次",
        409,
    )


async def verify_pay_password(account_id: str, password: str) -> None:
    """校验支付密码；失败次数/锁定在独立事务提交，不随后续业务回滚。"""
    error: DomainError | None = None
    async with SessionLocal() as db:
        async with db.begin():
            profile = await db.scalar(
                select(MallMemberProfile)
                .where(MallMemberProfile.account_id == account_id)
                .with_for_update()
            )
            if profile is None:
                error = DomainError("MALL_PAY_PASSWORD_NOT_SET", "请先设置支付密码", 409)
            else:
                error = await _verify_pay_password_impl(db, profile, password)
        await db.commit()
    if error is not None:
        raise error


async def set_pay_password(account_id: str, password: str, current_password: str = "") -> dict[str, Any]:
    if not PAY_PASSWORD_RE.match(str(password or "")):
        raise DomainError("VALIDATION_ERROR", "支付密码必须为 6 位数字", 422)
    async with SessionLocal() as db:
        async with db.begin():
            profile = await _ensure_profile(db, account_id)
            if profile.pay_password_hash:
                if not current_password:
                    raise DomainError("MALL_PAY_PASSWORD_REQUIRED", "修改支付密码需验证原密码", 409)
                error = await _verify_pay_password_impl(db, profile, current_password)
                if error is not None:
                    raise error
            profile.pay_password_hash = hash_password(password)
            profile.pay_password_failed_count = 0
            profile.pay_password_locked_until = None
            profile.pay_password_set_at = utcnow()
            await db.flush()
            return {"account_id": account_id, "pay_password_set": True, "updated": True}


async def adjust_member(
    account_id: str,
    *,
    growth_delta: int = 0,
    level_id: str = "",
    group_id: str = "",
) -> dict[str, Any]:
    """后台调整成长值/等级/分组；调整成长值写 growth 流水。"""
    async with SessionLocal() as db:
        async with db.begin():
            account = await db.get(Account, account_id)
            if account is None:
                raise DomainError("NOT_FOUND", "账号不存在", 404)
            profile = await _ensure_profile(db, account_id)
            if level_id:
                level = await db.get(MallMemberLevel, level_id)
                if level is None:
                    raise DomainError("MALL_MEMBER_LEVEL_NOT_FOUND", "会员等级不存在", 404)
                profile.level_id = level.id
            if group_id:
                profile.group_id = group_id[:64]
            if growth_delta:
                await change_growth_in_session(
                    db,
                    account_id,
                    int(growth_delta),
                    reason="admin_adjust",
                    ref_id=f"admin_growth:{gen_id('adj')}",
                    allow_negative=True,
                )
            await db.flush()
            return await _profile_summary(db, account_id)


async def list_members(*, keyword: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = (
            select(Account, MallMemberProfile, MallMemberLevel)
            .outerjoin(MallMemberProfile, MallMemberProfile.account_id == Account.id)
            .outerjoin(MallMemberLevel, MallMemberLevel.id == MallMemberProfile.level_id)
            .where(Account.primary_role == "user")
        )
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                Account.username.like(like)
                | Account.display_name.like(like)
                | Account.phone.like(like)
            )
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(Account.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        items = []
        for account, profile, level in rows:
            item = {
                "account_id": account.id,
                "username": account.username,
                "display_name": account.display_name,
                "phone": account.phone or "",
                "growth_value": int(profile.growth_value or 0) if profile else 0,
                "level_id": profile.level_id if profile else "",
                "level_name": level.name if level else "",
                "discount_rate": float(level.discount_rate or 1) if level else 1.0,
                "group_id": profile.group_id if profile else "",
                "total_consume": float(profile.total_consume or 0) if profile else 0.0,
                "pay_password_set": bool(profile.pay_password_hash) if profile else False,
            }
            items.append(item)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


__all__ = [
    "DEFAULT_LEVELS",
    "add_consume",
    "add_growth",
    "adjust_member",
    "change_growth_in_session",
    "ensure_default_levels",
    "get_discount_rate",
    "get_levels",
    "get_profile",
    "list_members",
    "save_level",
    "set_pay_password",
    "verify_pay_password",
]
