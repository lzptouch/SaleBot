"""分销体系（阶段 4）：资格/等级、关系链、分销商品、佣金生成/结算/失效与月账单。

关键约束：
- 默认关闭（`SystemConfig:mall_distribution.enabled=false`），由后台开启并配置层级/比例；
- 关系链每人唯一直接上级、最多 3 层，绑定拒绝自推与循环；修复只提供管理员接口且幂等；
- 佣金按订单项实付金额（按订单折扣比例分摊）为基数，比例/基数在生成时快照；
- 佣金唯一键 `(order_item_id, account_id, level)`，重复支付/补生成不重复分佣；
- 结算 `pending → settled` 时通过余额钱包入账，`ref_id=commission:{record.id}` 幂等；
- 退款/售后使未结算佣金 `invalid`，已结算佣金保留并标记人工处理。
"""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, select

from app.bootstrap.models import Account, MallMemberProfile, Order, OrderItem, Product, SystemConfig
from app.modules.mall import member, wallet
from app.modules.mall.models import (
    MallDistributionApply,
    MallDistributionGoods,
    MallDistributionLevel,
    MallDistributionMember,
    MallDistributionOrderGoods,
    MallDistributionRelation,
    MallRefundRequest,
)
from app.modules.mall.money import money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.serialization import model_dict

CONFIG_KEY = "mall_distribution"
LOGGER = get_logger("mall.distribution")
CONDITION_TYPES = {"none", "order_count", "invite_count", "commission"}


def default_config() -> dict[str, Any]:
    return {
        "enabled": False,
        "max_depth": 1,
        "auto_approve": False,
        "default_ratio": 0.05,
        "level_up_enabled": True,
        "settle_days": 7,
    }


async def get_config() -> dict[str, Any]:
    config = default_config()
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
    if row and row.config_value:
        try:
            stored = json.loads(row.config_value)
            if isinstance(stored, dict):
                for key in config:
                    if key in stored:
                        config[key] = stored[key]
        except (TypeError, ValueError) as exc:
            LOGGER.warning("distribution config parse failed: %s", exc)
    return config


async def save_config(payload: dict[str, Any]) -> dict[str, Any]:
    config = await get_config()
    for key in ("enabled", "auto_approve", "level_up_enabled"):
        if key in payload:
            config[key] = bool(payload[key])
    if "max_depth" in payload:
        depth = int(payload["max_depth"])
        if depth not in {1, 2, 3}:
            raise DomainError("VALIDATION_ERROR", "分销层级只能是 1/2/3", 422)
        config["max_depth"] = depth
    if "default_ratio" in payload:
        ratio = Decimal(str(payload["default_ratio"]))
        if ratio < 0 or ratio > 1:
            raise DomainError("VALIDATION_ERROR", "默认佣金比例必须在 0~1 之间", 422)
        config["default_ratio"] = float(ratio)
    if "settle_days" in payload:
        days = int(payload["settle_days"])
        if days < 0 or days > 365:
            raise DomainError("VALIDATION_ERROR", "结算等待天数应在 0~365 之间", 422)
        config["settle_days"] = days
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            text = json.dumps(config, ensure_ascii=False)
            if row is None:
                row = SystemConfig(
                    config_key=CONFIG_KEY,
                    config_value=text,
                    value_type="json",
                    category="mall",
                    description="商城分销配置",
                )
                db.add(row)
            else:
                row.config_value = text
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
    return config


async def _require_enabled() -> dict[str, Any]:
    config = await get_config()
    if not config.get("enabled"):
        raise DomainError("MALL_DISTRIBUTION_DISABLED", "分销功能暂未开启", 409)
    return config


# ---------- 等级 ----------


async def list_levels(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallDistributionLevel)
        if not admin:
            stmt = stmt.where(MallDistributionLevel.status == "on")
        rows = (
            await db.execute(stmt.order_by(MallDistributionLevel.level, MallDistributionLevel.sort_order))
        ).scalars().all()
        result = []
        for row in rows:
            data = model_dict(row)
            data["ratio"] = float(row.ratio or 0)
            data["condition_value"] = float(row.condition_value or 0)
            result.append(data)
        return result


async def save_level(payload: dict[str, Any], level_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallDistributionLevel, level_id) if level_id else None
            if level_id and row is None:
                raise DomainError("MALL_DISTRIBUTION_LEVEL_NOT_FOUND", "分销等级不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "等级名称不能为空", 422)
            level_no = int(payload.get("level", row.level if row else 0))
            if level_no < 1:
                raise DomainError("VALIDATION_ERROR", "等级序号必须为正整数", 422)
            duplicate = await db.scalar(
                select(MallDistributionLevel.id).where(
                    MallDistributionLevel.level == level_no,
                    MallDistributionLevel.id != (row.id if row else ""),
                )
            )
            if duplicate:
                raise DomainError("MALL_DISTRIBUTION_LEVEL_DUPLICATE", "该等级序号已存在", 409)
            ratio = Decimal(str(payload.get("ratio", row.ratio if row else "0.05")))
            if ratio < 0 or ratio > 1:
                raise DomainError("VALIDATION_ERROR", "佣金比例必须在 0~1 之间", 422)
            condition_type = str(payload.get("condition_type", row.condition_type if row else "none"))
            if condition_type not in CONDITION_TYPES:
                raise DomainError("VALIDATION_ERROR", "升级条件类型不合法", 422)
            condition_value = Decimal(str(payload.get("condition_value", row.condition_value if row else 0)))
            if condition_value < 0:
                raise DomainError("VALIDATION_ERROR", "升级条件值不能为负", 422)
            status = str(payload.get("status", row.status if row else "on"))
            if status not in {"on", "off"}:
                raise DomainError("VALIDATION_ERROR", "等级状态只能是 on / off", 422)
            if row is None:
                row = MallDistributionLevel(id=gen_id("mdlvl"), name=name, level=level_no)
                db.add(row)
            row.name = name[:64]
            row.level = level_no
            row.ratio = ratio
            row.condition_type = condition_type
            row.condition_value = condition_value
            row.status = status
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            await db.flush()
            data = model_dict(row)
            data["ratio"] = float(row.ratio or 0)
            data["condition_value"] = float(row.condition_value or 0)
            return data


async def delete_level(level_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallDistributionLevel, level_id)
            if not row:
                raise DomainError("MALL_DISTRIBUTION_LEVEL_NOT_FOUND", "分销等级不存在", 404)
            used = await db.scalar(
                select(func.count()).select_from(MallDistributionMember).where(MallDistributionMember.level_id == level_id)
            )
            if int(used or 0) > 0:
                raise DomainError("MALL_DISTRIBUTION_LEVEL_IN_USE", "该等级仍有会员，请改用停用", 409)
            await db.delete(row)
            return {"id": level_id, "deleted": True}


# ---------- 会员与申请 ----------


async def _new_invite_code(db) -> str:
    for _ in range(10):
        code = uuid.uuid4().hex[:8].upper()
        exists = await db.scalar(select(MallDistributionMember.id).where(MallDistributionMember.invite_code == code))
        if not exists:
            return code
    raise DomainError("MALL_DISTRIBUTION_CODE_GENERATE_FAILED", "邀请码生成失败，请重试", 500)


async def _ensure_member(db, account_id: str) -> MallDistributionMember:
    row = await db.scalar(select(MallDistributionMember).where(MallDistributionMember.account_id == account_id))
    if row is not None:
        return row
    row = MallDistributionMember(account_id=account_id, invite_code=await _new_invite_code(db))
    db.add(row)
    await db.flush()
    return row


async def _ensure_level(db, member_row: MallDistributionMember) -> None:
    if member_row.level_id:
        return
    level = await db.scalar(
        select(MallDistributionLevel)
        .where(MallDistributionLevel.status == "on")
        .order_by(MallDistributionLevel.level, MallDistributionLevel.sort_order)
        .limit(1)
    )
    if level:
        member_row.level_id = level.id


def _member_dict(row: MallDistributionMember, level: MallDistributionLevel | None = None) -> dict[str, Any]:
    data = model_dict(row)
    data["is_distribution"] = bool(row.is_distribution)
    data["is_frozen"] = bool(row.is_frozen)
    if level:
        data["level"] = {
            "id": level.id,
            "name": level.name,
            "level": level.level,
            "ratio": float(level.ratio or 0),
        }
    else:
        data["level"] = None
    return data


def _apply_dict(row: MallDistributionApply) -> dict[str, Any]:
    return model_dict(row)


async def apply(account_id: str, note: str = "") -> dict[str, Any]:
    config = await _require_enabled()
    async with SessionLocal() as db:
        async with db.begin():
            member_row = await db.scalar(
                select(MallDistributionMember)
                .where(MallDistributionMember.account_id == account_id)
                .with_for_update()
            )
            if member_row is None:
                member_row = await _ensure_member(db, account_id)
                member_row = await db.scalar(
                    select(MallDistributionMember)
                    .where(MallDistributionMember.account_id == account_id)
                    .with_for_update()
                )
            if member_row.is_distribution:
                return {
                    "status": "approved",
                    "idempotent": True,
                    "member": _member_dict(member_row),
                    "application": None,
                }
            pending = await db.scalar(
                select(MallDistributionApply).where(
                    MallDistributionApply.account_id == account_id,
                    MallDistributionApply.status == "pending",
                )
            )
            if pending is not None:
                raise DomainError("MALL_DISTRIBUTION_APPLY_PENDING", "已有待审核的分销申请", 409)
            now = utcnow()
            auto = bool(config.get("auto_approve"))
            application = MallDistributionApply(
                account_id=account_id,
                status="approved" if auto else "pending",
                note=str(note or "")[:255],
                reviewed_by="system" if auto else "",
                reviewed_at=now if auto else None,
            )
            db.add(application)
            member_row.applied_at = now
            if auto:
                member_row.is_distribution = True
                member_row.approved_at = now
                await _ensure_level(db, member_row)
            await db.flush()
            return {
                "status": application.status,
                "idempotent": False,
                "member": _member_dict(member_row),
                "application": _apply_dict(application),
            }


async def review_application(
    application_id: str, action: str, *, reviewer_id: str, note: str = ""
) -> dict[str, Any]:
    if action not in {"approve", "reject"}:
        raise DomainError("VALIDATION_ERROR", "action 只能是 approve / reject", 422)
    await _require_enabled()
    async with SessionLocal() as db:
        async with db.begin():
            application = await db.scalar(
                select(MallDistributionApply).where(MallDistributionApply.id == application_id).with_for_update()
            )
            if application is None:
                raise DomainError("MALL_DISTRIBUTION_APPLY_NOT_FOUND", "分销申请不存在", 404)
            target = "approved" if action == "approve" else "rejected"
            if application.status == target:
                member_row = await db.scalar(
                    select(MallDistributionMember).where(MallDistributionMember.account_id == application.account_id)
                )
                return {
                    "application": _apply_dict(application),
                    "member": _member_dict(member_row) if member_row else None,
                    "idempotent": True,
                }
            if application.status != "pending":
                raise DomainError("MALL_DISTRIBUTION_INVALID_TRANSITION", "该申请已处理", 409)
            application.status = target
            application.reviewed_by = reviewer_id[:64]
            application.reviewed_at = utcnow()
            application.reviewer_note = note[:255]
            member_row = await db.scalar(
                select(MallDistributionMember)
                .where(MallDistributionMember.account_id == application.account_id)
                .with_for_update()
            )
            if member_row is None:
                member_row = await _ensure_member(db, application.account_id)
            if action == "approve":
                member_row.is_distribution = True
                member_row.approved_at = utcnow()
                await _ensure_level(db, member_row)
                await db.flush()
                await _sync_level(db, member_row, await get_config())
            await db.flush()
            return {
                "application": _apply_dict(application),
                "member": _member_dict(member_row),
                "idempotent": False,
            }


async def set_frozen(member_id: str, frozen: bool) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            member_row = await db.scalar(
                select(MallDistributionMember).where(MallDistributionMember.id == member_id).with_for_update()
            )
            if member_row is None:
                raise DomainError("MALL_DISTRIBUTION_MEMBER_NOT_FOUND", "分销会员不存在", 404)
            member_row.is_frozen = bool(frozen)
            await db.flush()
            return _member_dict(member_row)


async def set_member_level(member_id: str, level_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            member_row = await db.scalar(
                select(MallDistributionMember).where(MallDistributionMember.id == member_id).with_for_update()
            )
            if member_row is None:
                raise DomainError("MALL_DISTRIBUTION_MEMBER_NOT_FOUND", "分销会员不存在", 404)
            if level_id:
                level = await db.get(MallDistributionLevel, level_id)
                if level is None:
                    raise DomainError("MALL_DISTRIBUTION_LEVEL_NOT_FOUND", "分销等级不存在", 404)
            member_row.level_id = level_id
            await db.flush()
            level = await db.get(MallDistributionLevel, level_id) if level_id else None
            return _member_dict(member_row, level)


async def list_applications(*, status: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallDistributionApply, Account).outerjoin(Account, Account.id == MallDistributionApply.account_id)
        if status:
            stmt = stmt.where(MallDistributionApply.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallDistributionApply.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        items = []
        for application, account in rows:
            data = _apply_dict(application)
            data["account"] = {
                "username": account.username if account else "",
                "display_name": account.display_name if account else "",
            }
            items.append(data)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def list_members(
    *, is_distribution: bool | None = None, frozen: bool | None = None, keyword: str = "", page: int = 1, page_size: int = 20
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = (
            select(MallDistributionMember, Account, MallDistributionLevel)
            .outerjoin(Account, Account.id == MallDistributionMember.account_id)
            .outerjoin(MallDistributionLevel, MallDistributionLevel.id == MallDistributionMember.level_id)
        )
        if is_distribution is not None:
            stmt = stmt.where(MallDistributionMember.is_distribution == is_distribution)
        if frozen is not None:
            stmt = stmt.where(MallDistributionMember.is_frozen == frozen)
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                (Account.username.like(like))
                | (Account.display_name.like(like))
                | (MallDistributionMember.invite_code.like(like))
            )
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallDistributionMember.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        items = []
        for row, account, level in rows:
            data = _member_dict(row, level)
            data["account"] = {
                "username": account.username if account else "",
                "display_name": account.display_name if account else "",
            }
            items.append(data)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


# ---------- 关系链 ----------


async def bind_invite(account_id: str, *, invite_code: str = "", inviter_id: str = "") -> dict[str, Any]:
    config = await _require_enabled()
    code = str(invite_code or "").strip().upper()
    inviter_account = str(inviter_id or "").strip()
    if not code and not inviter_account:
        raise DomainError("VALIDATION_ERROR", "请提供邀请码或邀请人", 422)
    async with SessionLocal() as db:
        async with db.begin():
            if code:
                inviter_member = await db.scalar(
                    select(MallDistributionMember).where(MallDistributionMember.invite_code == code)
                )
            else:
                inviter_member = await db.scalar(
                    select(MallDistributionMember).where(MallDistributionMember.account_id == inviter_account)
                )
            if inviter_member is None:
                raise DomainError("MALL_DISTRIBUTION_INVITER_NOT_FOUND", "邀请码无效或邀请人不存在", 404)
            inviter = inviter_member.account_id
            if inviter == account_id:
                raise DomainError("MALL_DISTRIBUTION_SELF", "不能绑定自己为上级", 422)
            if inviter_member.is_frozen:
                raise DomainError("MALL_DISTRIBUTION_FROZEN", "邀请人已被冻结，暂不能绑定", 409)
            if not inviter_member.is_distribution:
                raise DomainError("MALL_DISTRIBUTION_INVITER_NOT_APPROVED", "邀请人尚未成为分销会员", 409)
            member_row = await _ensure_member(db, account_id)
            member_row = await db.scalar(
                select(MallDistributionMember)
                .where(MallDistributionMember.account_id == account_id)
                .with_for_update()
            )
            if member_row.is_frozen:
                raise DomainError("MALL_DISTRIBUTION_FROZEN", "账号分销资格已冻结", 409)
            if member_row.parent_account_id:
                if member_row.parent_account_id == inviter:
                    relations = await _relations_of(db, account_id)
                    return {"account_id": account_id, "parent_account_id": inviter, "relations": relations, "idempotent": True}
                raise DomainError("MALL_DISTRIBUTION_BOUND", "已绑定其他上级，不能重复绑定", 409)
            # 循环检测：邀请人不能是当前账号的下级（含直接 parent 与历史关系）
            if inviter_member.parent_account_id == account_id:
                raise DomainError("MALL_DISTRIBUTION_CYCLE", "不能绑定下级为上级", 409)
            cycle = await db.scalar(
                select(MallDistributionRelation.id).where(
                    MallDistributionRelation.account_id == inviter,
                    MallDistributionRelation.ancestor_account_id == account_id,
                )
            )
            if cycle:
                raise DomainError("MALL_DISTRIBUTION_CYCLE", "不能绑定下级为上级", 409)
            profile = await member._ensure_profile(db, account_id)
            profile = await db.scalar(
                select(MallMemberProfile).where(MallMemberProfile.account_id == account_id).with_for_update()
            )
            if profile is not None:
                if profile.invited_by and profile.invited_by != inviter:
                    raise DomainError("MALL_DISTRIBUTION_BOUND", "该账号已绑定其他邀请人", 409)
                profile.invited_by = inviter
            # 重建当前账号的祖先链（不覆盖他人关系）
            await db.execute(delete(MallDistributionRelation).where(MallDistributionRelation.account_id == account_id))
            chain: list[tuple[str, int]] = [(inviter, 1)]
            inviter_relations = (
                await db.execute(
                    select(MallDistributionRelation)
                    .where(MallDistributionRelation.account_id == inviter)
                    .order_by(MallDistributionRelation.depth)
                )
            ).scalars().all()
            seen = {inviter}
            for rel in inviter_relations:
                depth = int(rel.depth) + 1
                if depth > 3 or rel.ancestor_account_id in seen or rel.ancestor_account_id == account_id:
                    continue
                seen.add(rel.ancestor_account_id)
                chain.append((rel.ancestor_account_id, depth))
            now = utcnow()
            for ancestor, depth in chain:
                db.add(
                    MallDistributionRelation(
                        account_id=account_id,
                        ancestor_account_id=ancestor,
                        depth=depth,
                        bound_at=now,
                    )
                )
            member_row.parent_account_id = inviter
            await db.flush()
            if config.get("level_up_enabled"):
                await _sync_level(db, inviter_member, config)
            relations = await _relations_of(db, account_id)
            return {"account_id": account_id, "parent_account_id": inviter, "relations": relations, "idempotent": False}


async def _relations_of(db, account_id: str) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            select(MallDistributionRelation)
            .where(MallDistributionRelation.account_id == account_id)
            .order_by(MallDistributionRelation.depth)
        )
    ).scalars().all()
    return [
        {"ancestor_account_id": row.ancestor_account_id, "depth": row.depth, "bound_at": row.bound_at.isoformat() if row.bound_at else ""}
        for row in rows
    ]


async def rebuild_relations(operator_id: str = "") -> dict[str, Any]:
    """管理员修复关系链：按 parent_account_id 重建，幂等。"""
    async with SessionLocal() as db:
        async with db.begin():
            await db.execute(delete(MallDistributionRelation))
            members = (await db.execute(select(MallDistributionMember))).scalars().all()
            by_account = {row.account_id: row for row in members}
            created = 0
            for row in members:
                chain: list[tuple[str, int]] = []
                current = row.parent_account_id
                seen = {row.account_id}
                depth = 1
                while current and current in by_account and current not in seen and depth <= 3:
                    seen.add(current)
                    chain.append((current, depth))
                    current = by_account[current].parent_account_id
                    depth += 1
                for ancestor, level in chain:
                    db.add(
                        MallDistributionRelation(
                            account_id=row.account_id,
                            ancestor_account_id=ancestor,
                            depth=level,
                            bound_at=utcnow(),
                        )
                    )
                    created += 1
            await db.flush()
            return {"members": len(members), "relations": created}


async def team(account_id: str, *, depth: int = 0, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = (
            select(MallDistributionRelation, Account)
            .outerjoin(Account, Account.id == MallDistributionRelation.account_id)
            .where(MallDistributionRelation.ancestor_account_id == account_id)
        )
        if depth:
            stmt = stmt.where(MallDistributionRelation.depth == depth)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallDistributionRelation.depth, MallDistributionRelation.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        items = []
        for rel, account in rows:
            items.append(
                {
                    "account_id": rel.account_id,
                    "display_name": account.display_name if account else "",
                    "username": account.username if account else "",
                    "depth": rel.depth,
                    "bound_at": rel.bound_at.isoformat() if rel.bound_at else "",
                }
            )
        counts: dict[int, int] = {}
        count_rows = (
            await db.execute(
                select(MallDistributionRelation.depth, func.count(MallDistributionRelation.id))
                .where(MallDistributionRelation.ancestor_account_id == account_id)
                .group_by(MallDistributionRelation.depth)
            )
        ).all()
        for level, count in count_rows:
            counts[int(level)] = int(count or 0)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size, "counts": counts}


# ---------- 分销商品 ----------


def _ratio(value: Any) -> Decimal:
    try:
        ratio = Decimal(str(value or 0))
    except (TypeError, ValueError) as exc:
        raise DomainError("VALIDATION_ERROR", "佣金比例格式不正确", 422) from exc
    if ratio < 0 or ratio > 1:
        raise DomainError("VALIDATION_ERROR", "佣金比例必须在 0~1 之间", 422)
    return ratio


async def upsert_goods(payload: dict[str, Any]) -> dict[str, Any]:
    product_id = str(payload.get("product_id") or "").strip()
    if not product_id:
        raise DomainError("VALIDATION_ERROR", "缺少商品 product_id", 422)
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if product is None:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            row = await db.scalar(select(MallDistributionGoods).where(MallDistributionGoods.product_id == product_id))
            if row is None:
                row = MallDistributionGoods(product_id=product_id)
                db.add(row)
            row.is_distribution = bool(payload.get("is_distribution", True))
            row.ratio = _ratio(payload.get("ratio", row.ratio or 0))
            if "level_ratios" in payload:
                mapping = payload.get("level_ratios") or {}
                if not isinstance(mapping, dict):
                    raise DomainError("VALIDATION_ERROR", "level_ratios 必须为对象", 422)
                row.level_ratios = {str(k): float(_ratio(v)) for k, v in mapping.items()}
            await db.flush()
            return _goods_dict(row, product)
    return {}


def _goods_dict(row: MallDistributionGoods, product: Product | None = None) -> dict[str, Any]:
    data = model_dict(row)
    data["ratio"] = float(row.ratio or 0)
    data["is_distribution"] = bool(row.is_distribution)
    data["level_ratios"] = dict(row.level_ratios or {})
    if product:
        data["product"] = {"id": product.id, "title": product.title, "status": product.status}
    return data


async def list_goods(*, admin: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallDistributionGoods, Product)
                .outerjoin(Product, Product.id == MallDistributionGoods.product_id)
                .order_by(MallDistributionGoods.created_at.desc())
            )
        ).all()
        items = []
        for row, product in rows:
            if not admin and (not row.is_distribution or product is None or product.status != "on"):
                continue
            items.append(_goods_dict(row, product))
        return {"items": items}


async def delete_goods(goods_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallDistributionGoods, goods_id)
            if row is None:
                raise DomainError("MALL_DISTRIBUTION_GOODS_NOT_FOUND", "分销商品配置不存在", 404)
            await db.delete(row)
            return {"id": goods_id, "deleted": True}


# ---------- 佣金 ----------


def _parse_ratio_map(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


async def _resolve_ratio(db, goods: MallDistributionGoods, member_row: MallDistributionMember, depth: int, config: dict[str, Any]) -> Decimal:
    mapping = _parse_ratio_map(goods.level_ratios)
    level_obj = await db.get(MallDistributionLevel, member_row.level_id) if member_row.level_id else None
    candidates = []
    if member_row.level_id:
        candidates.append(mapping.get(member_row.level_id))
    candidates.append(mapping.get(str(depth)))
    if level_obj is not None:
        candidates.append(mapping.get(str(level_obj.level)))
    for value in candidates:
        if value is not None:
            ratio = Decimal(str(value))
            if ratio > 0:
                return min(ratio, Decimal("1"))
    if money(goods.ratio) > 0:
        return min(Decimal(str(goods.ratio)), Decimal("1"))
    if level_obj is not None and level_obj.status == "on" and money(level_obj.ratio) > 0:
        return min(Decimal(str(level_obj.ratio)), Decimal("1"))
    return min(Decimal(str(config.get("default_ratio") or 0)), Decimal("1"))


async def _metrics(db, account_id: str) -> dict[str, Any]:
    order_count = await db.scalar(
        select(func.count(func.distinct(MallDistributionOrderGoods.order_id))).where(
            MallDistributionOrderGoods.account_id == account_id,
            MallDistributionOrderGoods.status.in_(["pending", "settled"]),
        )
    )
    invite_count = await db.scalar(
        select(func.count()).select_from(MallDistributionMember).where(MallDistributionMember.parent_account_id == account_id)
    )
    commission = await db.scalar(
        select(func.coalesce(func.sum(MallDistributionOrderGoods.commission_amount), 0)).where(
            MallDistributionOrderGoods.account_id == account_id,
            MallDistributionOrderGoods.status.in_(["pending", "settled"]),
        )
    )
    return {
        "order_count": int(order_count or 0),
        "invite_count": int(invite_count or 0),
        "commission": float(commission or 0),
    }


async def _sync_level(db, member_row: MallDistributionMember, config: dict[str, Any]) -> bool:
    if not config.get("level_up_enabled", True):
        return False
    if not member_row.is_distribution or member_row.is_frozen:
        return False
    levels = (
        await db.execute(select(MallDistributionLevel).where(MallDistributionLevel.status == "on").order_by(MallDistributionLevel.level))
    ).scalars().all()
    if not levels:
        return False
    metrics = await _metrics(db, member_row.account_id)
    current = await db.get(MallDistributionLevel, member_row.level_id) if member_row.level_id else None
    target = current
    for level in levels:
        value = Decimal(str(level.condition_value or 0))
        current_type = level.condition_type or "none"
        met = (
            current_type == "none"
            or (current_type == "order_count" and metrics["order_count"] >= value)
            or (current_type == "invite_count" and metrics["invite_count"] >= value)
            or (current_type == "commission" and Decimal(str(metrics["commission"])) >= value)
        )
        if met and (target is None or int(level.level) > int(target.level)):
            target = level
    if target is None:
        target = levels[0] if current is None else current
    if target is not None and target.id != member_row.level_id and (current is None or int(target.level) > int(current.level)):
        member_row.level_id = target.id
        await db.flush()
        return True
    return False


async def generate_for_order(order_id: str) -> dict[str, Any]:
    config = await get_config()
    if not config.get("enabled"):
        return {"enabled": False, "created": 0}
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.scalar(select(Order).where(Order.id == order_id).with_for_update())
            if order is None or order.status not in {"paid", "shipped", "completed"}:
                return {"enabled": True, "created": 0, "reason": "order_not_paid"}
            relations = (
                await db.execute(
                    select(MallDistributionRelation)
                    .where(MallDistributionRelation.account_id == order.account_id)
                    .order_by(MallDistributionRelation.depth)
                )
            ).scalars().all()
            if not relations:
                return {"enabled": True, "created": 0, "reason": "no_relation"}
            relations = [r for r in relations if int(r.depth) <= int(config.get("max_depth") or 1)]
            items = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
            if not items or not relations:
                return {"enabled": True, "created": 0}
            product_ids = [item.product_id for item in items if item.product_id]
            goods_rows = (
                await db.execute(
                    select(MallDistributionGoods).where(
                        MallDistributionGoods.product_id.in_(product_ids),
                        MallDistributionGoods.is_distribution.is_(True),
                    )
                )
            ).scalars().all()
            goods_map = {row.product_id: row for row in goods_rows}
            refund_rows = (
                await db.execute(
                    select(MallRefundRequest.order_item_id, func.coalesce(func.sum(MallRefundRequest.amount), 0))
                    .where(
                        MallRefundRequest.order_id == order.id,
                        MallRefundRequest.status.notin_(["cancelled", "rejected"]),
                    )
                    .group_by(MallRefundRequest.order_item_id)
                )
            ).all()
            refunded = {item_id: money(amount) for item_id, amount in refund_rows}
            existing = set(
                (
                    await db.execute(
                        select(
                            MallDistributionOrderGoods.order_item_id,
                            MallDistributionOrderGoods.account_id,
                            MallDistributionOrderGoods.level,
                        ).where(MallDistributionOrderGoods.order_id == order.id)
                    )
                ).all()
            )
            total = money(order.total_amount)
            pay = money(order.pay_amount)
            created = 0
            total_commission = Decimal("0.00")
            touched: set[str] = set()
            for item in items:
                goods = goods_map.get(item.product_id)
                if goods is None:
                    continue
                base = money(money(item.subtotal) * pay / total) if total > 0 else money(item.subtotal)
                base = money(base - refunded.get(item.id, Decimal("0.00")))
                if base <= 0:
                    continue
                for rel in relations:
                    beneficiary = rel.ancestor_account_id
                    depth = int(rel.depth)
                    if beneficiary == order.account_id:
                        continue
                    beneficiary_member = await db.scalar(
                        select(MallDistributionMember).where(MallDistributionMember.account_id == beneficiary)
                    )
                    if (
                        beneficiary_member is None
                        or not beneficiary_member.is_distribution
                        or beneficiary_member.is_frozen
                    ):
                        continue
                    key = (item.id, beneficiary, depth)
                    if key in existing:
                        continue
                    ratio = await _resolve_ratio(db, goods, beneficiary_member, depth, config)
                    commission = money(base * ratio)
                    if commission <= 0:
                        continue
                    db.add(
                        MallDistributionOrderGoods(
                            order_id=order.id,
                            order_item_id=item.id,
                            account_id=beneficiary,
                            level=depth,
                            ratio=ratio,
                            base_amount=base,
                            commission_amount=commission,
                            status="pending",
                        )
                    )
                    existing.add(key)
                    created += 1
                    total_commission = money(total_commission + commission)
                    touched.add(beneficiary)
            await db.flush()
            for beneficiary in touched:
                beneficiary_member = await db.scalar(
                    select(MallDistributionMember).where(MallDistributionMember.account_id == beneficiary)
                )
                if beneficiary_member is not None:
                    await _sync_level(db, beneficiary_member, config)
            return {"enabled": True, "created": created, "commission": float(total_commission)}


async def settle_pending(*, limit: int = 200) -> dict[str, Any]:
    config = await get_config()
    cutoff = utcnow() - timedelta(days=int(config.get("settle_days") or 0))
    async with SessionLocal() as db:
        candidate_rows = (
            await db.execute(
                select(MallDistributionOrderGoods.id)
                .join(Order, Order.id == MallDistributionOrderGoods.order_id)
                .where(
                    MallDistributionOrderGoods.status == "pending",
                    Order.status.in_(["paid", "shipped", "completed"]),
                    (Order.status == "completed")
                    | ((Order.paid_at.is_not(None)) & (Order.paid_at <= cutoff)),
                )
                .order_by(MallDistributionOrderGoods.created_at)
                .limit(max(1, min(limit, 1000)))
            )
        ).scalars().all()
    settled = 0
    amount = Decimal("0.00")
    for record_id in candidate_rows:
        async with SessionLocal() as db:
            async with db.begin():
                record = await db.scalar(
                    select(MallDistributionOrderGoods)
                    .where(MallDistributionOrderGoods.id == record_id)
                    .with_for_update()
                )
                if record is None or record.status != "pending":
                    continue
                order = await db.get(Order, record.order_id)
                if order is None or order.status not in {"paid", "shipped", "completed"}:
                    continue
                eligible = order.status == "completed" or (
                    order.paid_at is not None and order.paid_at <= cutoff
                )
                if not eligible or money(order.refunded_amount or 0) > 0:
                    continue
                record.status = "settled"
                record.settle_at = utcnow()
                await db.flush()
                await wallet.apply_balance_change(
                    db,
                    record.account_id,
                    record.commission_amount,
                    reason="commission_settle",
                    ref_id=f"commission:{record.id}",
                )
                beneficiary_member = await db.scalar(
                    select(MallDistributionMember).where(MallDistributionMember.account_id == record.account_id)
                )
                if beneficiary_member is not None:
                    await _sync_level(db, beneficiary_member, config)
                settled += 1
                amount = money(amount + money(record.commission_amount))
    return {"settled": settled, "amount": float(amount)}


async def reconcile_recent_orders(*, days: int = 3, limit: int = 100) -> dict[str, Any]:
    config = await get_config()
    if not config.get("enabled"):
        return {"enabled": False, "generated": 0}
    cutoff = utcnow() - timedelta(days=days)
    async with SessionLocal() as db:
        order_ids = (
            await db.execute(
                select(Order.id)
                .where(
                    Order.status.in_(["paid", "shipped", "completed"]),
                    Order.created_at >= cutoff,
                )
                .order_by(Order.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
    generated = 0
    for order_id in order_ids:
        result = await generate_for_order(order_id)
        generated += int(result.get("created") or 0)
    return {"enabled": True, "generated": generated, "scanned": len(order_ids)}


async def on_order_refunded(db, order: Order, request) -> dict[str, Any]:
    """退款执行时失效未结算佣金；已结算佣金标记人工处理。"""
    stmt = select(MallDistributionOrderGoods).where(
        MallDistributionOrderGoods.order_id == order.id,
        MallDistributionOrderGoods.status.in_(["pending", "settled"]),
    )
    if getattr(request, "order_item_id", ""):
        stmt = stmt.where(MallDistributionOrderGoods.order_item_id == request.order_item_id)
    rows = (await db.execute(stmt.with_for_update())).scalars().all()
    invalidated = flagged = 0
    for row in rows:
        if row.status == "pending":
            row.status = "invalid"
            row.invalid_reason = f"refund:{getattr(request, 'refund_no', '')}"[:255]
            invalidated += 1
        elif row.status == "settled":
            row.invalid_reason = "refund_after_settled_manual"
            flagged += 1
    return {"invalidated": invalidated, "settled_manual": flagged}


# ---------- 查询/账单 ----------


async def _commission_dict(db, row: MallDistributionOrderGoods, order: Order | None = None, item: OrderItem | None = None) -> dict[str, Any]:
    data = model_dict(row)
    data["ratio"] = float(row.ratio or 0)
    data["base_amount"] = float(row.base_amount or 0)
    data["commission_amount"] = float(row.commission_amount or 0)
    if order:
        data["order"] = {
            "id": order.id,
            "order_no": order.order_no,
            "status": order.status,
            "pay_amount": float(order.pay_amount or 0),
            "paid_at": order.paid_at.isoformat() if order.paid_at else "",
        }
    if item:
        data["item"] = {
            "id": item.id,
            "title": item.title,
            "sku_title": item.sku_title,
            "subtotal": float(item.subtotal or 0),
        }
    return data


async def list_commissions(
    *,
    account_id: str = "",
    status: str = "",
    order_id: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 1000))
    async with SessionLocal() as db:
        stmt = (
            select(MallDistributionOrderGoods, Order, OrderItem)
            .outerjoin(Order, Order.id == MallDistributionOrderGoods.order_id)
            .outerjoin(OrderItem, OrderItem.id == MallDistributionOrderGoods.order_item_id)
        )
        if account_id:
            stmt = stmt.where(MallDistributionOrderGoods.account_id == account_id)
        if status:
            stmt = stmt.where(MallDistributionOrderGoods.status == status)
        if order_id:
            stmt = stmt.where(MallDistributionOrderGoods.order_id == order_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallDistributionOrderGoods.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).all()
        items = []
        for row, order, item in rows:
            data = await _commission_dict(db, row, order, item)
            if not account_id:
                account = await db.get(Account, row.account_id)
                data["account"] = {
                    "username": account.username if account else "",
                    "display_name": account.display_name if account else "",
                }
            items.append(data)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def export_commissions_csv(*, account_id: str = "", status: str = "") -> str:
    payload = await list_commissions(account_id=account_id, status=status, page=1, page_size=1000)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        ["记录ID", "订单号", "订单项ID", "受益人", "层级", "比例", "基数", "佣金", "状态", "结算时间", "失效原因"]
    )
    for item in payload["items"]:
        writer.writerow(
            [
                item["id"],
                (item.get("order") or {}).get("order_no", ""),
                item.get("order_item_id", ""),
                item.get("account_id", ""),
                item.get("level", ""),
                item.get("ratio", ""),
                item.get("base_amount", ""),
                item.get("commission_amount", ""),
                item.get("status", ""),
                item.get("settle_at") or "",
                item.get("invalid_reason", ""),
            ]
        )
    return buffer.getvalue()


async def _commission_summary(db, account_id: str) -> dict[str, Any]:
    rows = (
        await db.execute(
            select(MallDistributionOrderGoods.status, func.coalesce(func.sum(MallDistributionOrderGoods.commission_amount), 0), func.count(MallDistributionOrderGoods.id))
            .where(MallDistributionOrderGoods.account_id == account_id)
            .group_by(MallDistributionOrderGoods.status)
        )
    ).all()
    summary = {"pending": 0.0, "settled": 0.0, "invalid": 0.0, "total": 0.0}
    counts: dict[str, int] = {}
    for status, amount, count in rows:
        summary[str(status)] = float(amount or 0)
        counts[str(status)] = int(count or 0)
    summary["total"] = float(money(Decimal(str(summary["pending"])) + Decimal(str(summary["settled"]))))
    summary["counts"] = counts
    return summary


async def overview(account_id: str) -> dict[str, Any]:
    config = await get_config()
    async with SessionLocal() as db:
        member_row = await db.scalar(select(MallDistributionMember).where(MallDistributionMember.account_id == account_id))
        level = (
            await db.get(MallDistributionLevel, member_row.level_id)
            if member_row and member_row.level_id
            else None
        )
        from app.bootstrap.models import AccountBalance

        balance_row = await db.scalar(select(AccountBalance).where(AccountBalance.account_id == account_id))
        commission = await _commission_summary(db, account_id)
        depth_counts = {
            int(depth): int(count or 0)
            for depth, count in (
                await db.execute(
                    select(MallDistributionRelation.depth, func.count(MallDistributionRelation.id))
                    .where(MallDistributionRelation.ancestor_account_id == account_id)
                    .group_by(MallDistributionRelation.depth)
                )
            ).all()
        }
        metrics = await _metrics(db, account_id)
    balance = float(balance_row.balance or 0) if balance_row else 0.0
    frozen = float(balance_row.frozen or 0) if balance_row else 0.0
    invite_code = member_row.invite_code if member_row else ""
    return {
        "enabled": bool(config.get("enabled")),
        "config": {"max_depth": config.get("max_depth"), "settle_days": config.get("settle_days")},
        "member": _member_dict(member_row, level) if member_row else None,
        "level": (
            {"id": level.id, "name": level.name, "level": level.level, "ratio": float(level.ratio or 0)}
            if level
            else None
        ),
        "invite_code": invite_code,
        "invite_link": f"/mall/distribution?invite={invite_code}" if invite_code else "",
        "parent_account_id": member_row.parent_account_id if member_row else "",
        "wallet": {"balance": balance, "frozen": frozen, "available": float(money(Decimal(str(balance)) - Decimal(str(frozen))))},
        "commission": commission,
        "order_count": metrics["order_count"],
        "invite_count": metrics["invite_count"],
        "fans": {
            "depth_1": depth_counts.get(1, 0),
            "depth_2": depth_counts.get(2, 0),
            "depth_3": depth_counts.get(3, 0),
            "total": sum(depth_counts.values()),
        },
    }


async def month_bill(account_id: str, *, month: str = "") -> dict[str, Any]:
    month = str(month or "").strip()
    if month and len(month) != 7:
        raise DomainError("VALIDATION_ERROR", "month 格式应为 YYYY-MM", 422)
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallDistributionOrderGoods, Order, OrderItem)
                .outerjoin(Order, Order.id == MallDistributionOrderGoods.order_id)
                .outerjoin(OrderItem, OrderItem.id == MallDistributionOrderGoods.order_item_id)
                .where(MallDistributionOrderGoods.account_id == account_id)
                .order_by(MallDistributionOrderGoods.created_at.desc())
            )
        ).all()
        records = []
        for row, order, item in rows:
            data = await _commission_dict(db, row, order, item)
            month_key = row.created_at.strftime("%Y-%m") if row.created_at else ""
            data["month"] = month_key
            records.append(data)
    if month:
        selected = [row for row in records if row["month"] == month]
        return {
            "month": month,
            "items": selected,
            "order_count": len({row["order_id"] for row in selected}),
            "commission_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in selected if row["status"] in {"pending", "settled"}))),
            "settled_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in selected if row["status"] == "settled"))),
            "pending_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in selected if row["status"] == "pending"))),
            "invalid_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in selected if row["status"] == "invalid"))),
        }
    buckets: dict[str, list[dict[str, Any]]] = {}
    for row in records:
        buckets.setdefault(row["month"], []).append(row)
    summary = []
    for month_key in sorted(buckets.keys(), reverse=True):
        bucket = buckets[month_key]
        summary.append(
            {
                "month": month_key,
                "order_count": len({row["order_id"] for row in bucket}),
                "commission_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in bucket if row["status"] in {"pending", "settled"}))),
                "settled_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in bucket if row["status"] == "settled"))),
                "pending_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in bucket if row["status"] == "pending"))),
                "invalid_total": float(money(sum(Decimal(str(row["commission_amount"])) for row in bucket if row["status"] == "invalid"))),
            }
        )
    return {"items": summary}


async def poster(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        member_row = await db.scalar(select(MallDistributionMember).where(MallDistributionMember.account_id == account_id))
    code = member_row.invite_code if member_row else ""
    return {
        "invite_code": code,
        "invite_link": f"/mall/distribution?invite={code}" if code else "",
        "share_text": f"邀请你加入 SaleBot 优选商城，注册时填写邀请码 {code}" if code else "",
    }


async def my_status(account_id: str) -> dict[str, Any]:
    config = await get_config()
    async with SessionLocal() as db:
        member_row = await db.scalar(select(MallDistributionMember).where(MallDistributionMember.account_id == account_id))
        level = await db.get(MallDistributionLevel, member_row.level_id) if member_row and member_row.level_id else None
        pending = await db.scalar(
            select(MallDistributionApply)
            .where(MallDistributionApply.account_id == account_id)
            .order_by(MallDistributionApply.created_at.desc())
            .limit(1)
        )
    return {
        "enabled": bool(config.get("enabled")),
        "member": _member_dict(member_row, level) if member_row else None,
        "latest_application": _apply_dict(pending) if pending else None,
    }


__all__ = [
    "apply",
    "bind_invite",
    "default_config",
    "delete_goods",
    "delete_level",
    "export_commissions_csv",
    "generate_for_order",
    "get_config",
    "list_applications",
    "list_commissions",
    "list_goods",
    "list_levels",
    "list_members",
    "month_bill",
    "my_status",
    "on_order_refunded",
    "overview",
    "poster",
    "rebuild_relations",
    "reconcile_recent_orders",
    "review_application",
    "save_config",
    "save_level",
    "set_frozen",
    "set_member_level",
    "settle_pending",
    "team",
    "upsert_goods",
]
