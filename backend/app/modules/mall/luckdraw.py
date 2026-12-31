"""积分抽奖：奖品权重、库存条件扣减、积分扣减与幂等记录。

抽奖事务内依次：锁定积分账户（串行化同账号并发抽奖与限额判断）→ 校验日/总次数 →
扣积分（`points.grant_in_session` 负数 + 流水幂等键）→ 按权重抽取可用奖品 →
条件扣减库存 → 发奖（积分/券/商品待履约）。任何失败整体回滚，积分不会凭空丢失。
"""

from __future__ import annotations

import json
import random
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import MallCoupon, Product, SystemConfig
from app.modules.mall import activity, marketing, points
from app.modules.mall.models import (
    MallLuckdrawPrize,
    MallLuckdrawRecord,
    MallUserCoupon,
)
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.serialization import model_dict

CONFIG_KEY = "mall_luckdraw"
PRIZE_TYPES = {"integral", "coupon", "product", "none"}


def default_config() -> dict[str, Any]:
    return {"enabled": True, "cost_integral": 10, "daily_limit": 5, "total_limit": 0}


async def get_config() -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
    config = default_config()
    if row and row.config_value:
        try:
            stored = json.loads(row.config_value)
            if isinstance(stored, dict):
                for key in config:
                    if key in stored:
                        config[key] = stored[key]
        except (ValueError, TypeError) as exc:
            get_logger("mall.luckdraw").warning("luckdraw config parse failed: %s", exc)
    return config


async def save_config(payload: dict[str, Any]) -> dict[str, Any]:
    current = await get_config()
    if "enabled" in payload:
        current["enabled"] = bool(payload["enabled"])
    for key in ("cost_integral", "daily_limit", "total_limit"):
        if key in payload:
            value = int(payload[key])
            if value < 0:
                raise DomainError("VALIDATION_ERROR", f"{key} 不能为负数", 422)
            current[key] = value
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            text = json.dumps(current, ensure_ascii=False)
            if row is None:
                row = SystemConfig(
                    config_key=CONFIG_KEY,
                    config_value=text,
                    value_type="json",
                    category="mall",
                    description="积分抽奖配置",
                )
                db.add(row)
            else:
                row.config_value = text
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
    return current


async def save_prize(payload: dict[str, Any], prize_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallLuckdrawPrize, prize_id) if prize_id else None
            if prize_id and row is None:
                raise DomainError("MALL_LUCKDRAW_PRIZE_NOT_FOUND", "抽奖奖品不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "奖品名称不能为空", 422)
            prize_type = str(payload.get("prize_type", row.prize_type if row else "none"))
            if prize_type not in PRIZE_TYPES:
                raise DomainError("VALIDATION_ERROR", "奖品类型只能是 integral / coupon / product / none", 422)
            value = str(payload.get("value", row.value if row else "") or "").strip()
            if prize_type == "integral":
                try:
                    if int(value) <= 0:
                        raise ValueError
                except (TypeError, ValueError):
                    raise DomainError("VALIDATION_ERROR", "积分奖品 value 必须为正整数", 422) from None
            elif prize_type == "coupon":
                if not value or await db.get(MallCoupon, value) is None:
                    raise DomainError("MALL_COUPON_NOT_FOUND", "奖品优惠券不存在", 422)
            elif prize_type == "product":
                if not value or await db.get(Product, value) is None:
                    raise DomainError("MALL_PRODUCT_NOT_FOUND", "奖品商品不存在", 422)
            weight = int(payload.get("weight", row.weight if row else 1))
            if weight <= 0:
                raise DomainError("VALIDATION_ERROR", "权重必须为正整数", 422)
            stock = int(payload.get("stock", row.stock if row else 0))
            if stock < -1:
                raise DomainError("VALIDATION_ERROR", "库存不能小于 -1（-1 表示不限量）", 422)
            status = str(payload.get("status", row.status if row else "on"))
            if status not in {"on", "off"}:
                raise DomainError("VALIDATION_ERROR", "奖品状态只能是 on / off", 422)
            if row is None:
                row = MallLuckdrawPrize(
                    id=gen_id("mldp"), name=name, prize_type=prize_type, value=value, weight=weight, stock=stock
                )
                db.add(row)
            row.name = name[:128]
            row.prize_type = prize_type
            row.value = value[:128]
            row.weight = weight
            row.stock = stock
            row.status = status
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            await db.flush()
            return model_dict(row)


async def delete_prize(prize_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallLuckdrawPrize, prize_id)
            if not row:
                raise DomainError("MALL_LUCKDRAW_PRIZE_NOT_FOUND", "抽奖奖品不存在", 404)
            used = await db.scalar(
                select(func.count()).select_from(MallLuckdrawRecord).where(MallLuckdrawRecord.prize_id == prize_id)
            )
            if int(used or 0) > 0:
                raise DomainError("MALL_LUCKDRAW_PRIZE_IN_USE", "奖品已有中奖记录，请改用停用", 409)
            await db.delete(row)
            return {"id": prize_id, "deleted": True}


async def list_prizes(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallLuckdrawPrize)
        if not admin:
            stmt = stmt.where(MallLuckdrawPrize.status == "on")
        rows = (await db.execute(stmt.order_by(MallLuckdrawPrize.sort_order, MallLuckdrawPrize.created_at))).scalars().all()
        result = []
        for row in rows:
            data = model_dict(row)
            data["available"] = row.status == "on" and (row.stock == -1 or row.stock > 0)
            result.append(data)
        return result


def _day_bounds(moment: datetime) -> tuple[datetime, datetime]:
    start_local = datetime.combine(activity.business_day(moment), datetime.min.time())
    start_utc = start_local - activity.BUSINESS_TZ_OFFSET
    return start_utc, start_utc + timedelta(days=1)


async def draw(account_id: str, *, request_id: str = "") -> dict[str, Any]:
    if not await marketing.feature_enabled("luckdraw"):
        raise DomainError("MALL_LUCKDRAW_DISABLED", "积分抽奖已关闭", 409)
    config = await get_config()
    if not config.get("enabled", True):
        raise DomainError("MALL_LUCKDRAW_DISABLED", "积分抽奖已关闭", 409)
    idem_key = f"{account_id}:{request_id}" if request_id else None
    moment = utcnow()
    if idem_key:
        async with SessionLocal() as db:
            existing = await db.scalar(
                select(MallLuckdrawRecord).where(MallLuckdrawRecord.idempotency_key == idem_key)
            )
            if existing:
                return {"record": model_dict(existing), "idempotent": True, "config": config}
    cost = int(config.get("cost_integral") or 0)
    daily_limit = int(config.get("daily_limit") or 0)
    total_limit = int(config.get("total_limit") or 0)
    day_start, day_end = _day_bounds(moment)
    record_id = gen_id("mldr")
    try:
        async with SessionLocal() as db:
            async with db.begin():
                # 锁积分账户：同账号并发抽奖/限额判断串行化
                await points._account(db, account_id, lock=True)
                if daily_limit:
                    # 账户行锁已串行化同账号并发；此计数是本事务首个一致性读，
                    # 快照在拿到锁之后建立，能看到上一笔已提交抽奖记录。
                    today_count = await db.scalar(
                        select(func.count())
                        .select_from(MallLuckdrawRecord)
                        .where(
                            MallLuckdrawRecord.account_id == account_id,
                            MallLuckdrawRecord.created_at >= day_start,
                            MallLuckdrawRecord.created_at < day_end,
                        )
                    )
                    if int(today_count or 0) >= daily_limit:
                        raise DomainError("MALL_LUCKDRAW_DAILY_LIMIT", f"今日抽奖次数已用完（每日 {daily_limit} 次）", 409)
                if total_limit:
                    total_count = await db.scalar(
                        select(func.count())
                        .select_from(MallLuckdrawRecord)
                        .where(MallLuckdrawRecord.account_id == account_id)
                    )
                    if int(total_count or 0) >= total_limit:
                        raise DomainError("MALL_LUCKDRAW_TOTAL_LIMIT", f"抽奖总次数已用完（共 {total_limit} 次）", 409)
                if cost > 0:
                    result = await points.grant_in_session(
                        db,
                        account_id,
                        -cost,
                        reason="luckdraw_cost",
                        ref_id=f"luckdraw_cost:{record_id}",
                    )
                    if result is None or int(result.get("balance", 0)) < 0:
                        raise DomainError("MALL_POINTS_NOT_ENOUGH", "积分余额不足", 409)
                prizes = (
                    await db.execute(
                        select(MallLuckdrawPrize)
                        .where(MallLuckdrawPrize.status == "on")
                        .order_by(MallLuckdrawPrize.sort_order, MallLuckdrawPrize.created_at)
                    )
                ).scalars().all()
                available = [p for p in prizes if p.stock == -1 or p.stock > 0 or p.prize_type == "none"]
                chosen: MallLuckdrawPrize | None = None
                if available:
                    total_weight = sum(int(p.weight or 0) for p in available)
                    if total_weight > 0:
                        ticket = random.SystemRandom().randint(1, total_weight)
                        acc = 0
                        for prize in available:
                            acc += int(prize.weight or 0)
                            if ticket <= acc:
                                chosen = prize
                                break
                record = MallLuckdrawRecord(
                    id=record_id,
                    account_id=account_id,
                    cost_integral=cost,
                    idempotency_key=idem_key,
                    request_id=request_id[:128],
                )
                prize_points = 0
                coupon_id = ""
                if chosen is not None:
                    if chosen.stock > 0 and chosen.prize_type != "none":
                        taken = await db.execute(
                            update(MallLuckdrawPrize)
                            .where(MallLuckdrawPrize.id == chosen.id, MallLuckdrawPrize.stock > 0)
                            .values(stock=MallLuckdrawPrize.stock - 1)
                        )
                        if taken.rowcount == 0:
                            chosen = None
                if chosen is not None:
                    record.prize_id = chosen.id
                    record.prize_name = chosen.name
                    record.prize_type = chosen.prize_type
                    if chosen.prize_type == "integral":
                        prize_points = int(chosen.value)
                        record.result = "won"
                    elif chosen.prize_type == "coupon":
                        coupon = await db.get(MallCoupon, chosen.value)
                        if coupon and coupon.status == "on":
                            claimed = await db.execute(
                                update(MallCoupon)
                                .where(
                                    MallCoupon.id == coupon.id,
                                    (MallCoupon.total_quantity <= 0) | (MallCoupon.claimed_quantity < MallCoupon.total_quantity),
                                )
                                .values(claimed_quantity=MallCoupon.claimed_quantity + 1)
                            )
                            if claimed.rowcount:
                                expire_at = coupon.ends_at if coupon.valid_type == "fixed" else moment + timedelta(days=max(1, coupon.valid_days))
                                db.add(
                                    MallUserCoupon(
                                        coupon_id=coupon.id,
                                        account_id=account_id,
                                        status="unused",
                                        claimed_at=moment,
                                        expire_at=expire_at,
                                        source="luckdraw",
                                    )
                                )
                                coupon_id = coupon.id
                                record.result = "won"
                    elif chosen.prize_type == "product":
                        record.result = "pending_fulfillment"
                    else:
                        record.result = "none"
                db.add(record)
                await db.flush()
                if prize_points > 0:
                    await points.grant_in_session(
                        db,
                        account_id,
                        prize_points,
                        reason="luckdraw_prize",
                        ref_id=f"luckdraw_prize:{record.id}",
                    )
                account_after = await points._account(db, account_id)
                record_data = model_dict(record)
                record_data["prize_points"] = prize_points
                record_data["coupon_id"] = coupon_id
                record_data["points_balance"] = int(account_after.balance or 0)
    except IntegrityError:
        if idem_key:
            async with SessionLocal() as db:
                existing = await db.scalar(
                    select(MallLuckdrawRecord).where(MallLuckdrawRecord.idempotency_key == idem_key)
                )
                if existing:
                    return {"record": model_dict(existing), "idempotent": True, "config": config}
        raise
    return {"record": record_data, "idempotent": False, "config": config}


async def list_records(account_id: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallLuckdrawRecord).where(MallLuckdrawRecord.account_id == account_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallLuckdrawRecord.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
    return {"items": [model_dict(row) for row in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def list_records_admin(
    *, account_id: str = "", prize_id: str = "", page: int = 1, page_size: int = 20
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallLuckdrawRecord)
        if account_id:
            stmt = stmt.where(MallLuckdrawRecord.account_id == account_id)
        if prize_id:
            stmt = stmt.where(MallLuckdrawRecord.prize_id == prize_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallLuckdrawRecord.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
    return {"items": [model_dict(row) for row in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def winners(*, limit: int = 20) -> dict[str, Any]:
    limit = max(1, min(limit, 100))
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallLuckdrawRecord)
                .where(MallLuckdrawRecord.result.in_(["won", "pending_fulfillment"]))
                .order_by(MallLuckdrawRecord.created_at.desc())
                .limit(limit)
            )
        ).scalars().all()
    return {
        "items": [
            {
                "id": row.id,
                "prize_name": row.prize_name,
                "prize_type": row.prize_type,
                "result": row.result,
                "account_hint": (row.account_id or "")[:4] + "***",
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ]
    }


__all__ = [
    "CONFIG_KEY",
    "default_config",
    "delete_prize",
    "draw",
    "get_config",
    "list_prizes",
    "list_records",
    "list_records_admin",
    "save_config",
    "save_prize",
    "winners",
]
