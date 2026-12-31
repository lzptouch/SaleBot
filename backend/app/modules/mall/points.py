"""P1 积分与会员等级：支付返积分、结算抵现、取消回补。

口径：
- 发放：支付成功按实付金额返积分（默认 1 元 = 1 分），流水 `ref_id=order_pay:{payment_id}`
  账户内唯一，重试/重放幂等；
- 抵现：100 积分 = ¥1，单笔抵现不超过订单总额 20%（默认），实付下限 0.01 与券共用；
- 扣减：下单时条件 UPDATE 扣余额（`WHERE balance >= n`），取消 / 超时 / 退款回补积分；
- 等级：由累计获得积分阈值派生（配置化阈值，不建表）。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.bootstrap.models import Payment
from app.modules.mall.models import MallPointAccount, MallPointFlow
from app.shared.db import SessionLocal, gen_id
from app.shared.errors import DomainError
from app.shared.logger import get_logger

#: 每实付 1 元返积分
EARN_PER_YUAN = 1
#: 抵扣汇率：多少积分抵 1 元
POINTS_PER_YUAN = 100
#: 单笔抵现上限（占订单总额比例）
MAX_REDEEM_PERCENT = Decimal("0.2")

#: 会员等级阈值（累计获得积分）
LEVELS: tuple[tuple[int, str], ...] = (
    (5000, "钻石会员"),
    (1000, "黄金会员"),
    (100, "白银会员"),
    (0, "普通会员"),
)

CONFIG_KEY = "mall_points"


def default_config() -> dict[str, Any]:
    return {
        "earn_per_yuan": EARN_PER_YUAN,
        "points_per_yuan": POINTS_PER_YUAN,
        "max_redeem_percent": float(MAX_REDEEM_PERCENT),
        "enabled": True,
    }


async def get_config() -> dict[str, Any]:
    from app.bootstrap.models import SystemConfig

    async with SessionLocal() as db:
        row = await db.get(SystemConfig, "mall_points")
        base = default_config()
        if row and row.config_value:
            try:
                import json

                stored = json.loads(row.config_value)
                if isinstance(stored, dict):
                    base.update({k: stored[k] for k in base if k in stored})
            except (ValueError, TypeError) as exc:
                get_logger("mall.config").warning("config parse failed key=%s: %s", CONFIG_KEY, exc)
        return base


async def save_config(payload: dict[str, Any]) -> dict[str, Any]:
    from app.bootstrap.models import SystemConfig

    current = default_config()
    for key in ("earn_per_yuan", "points_per_yuan"):
        if key in payload:
            value = int(payload[key])
            if value <= 0:
                raise DomainError("VALIDATION_ERROR", f"{key} 必须为正整数", 422)
            current[key] = value
    if "max_redeem_percent" in payload:
        percent = Decimal(str(payload["max_redeem_percent"]))
        if percent < 0 or percent > 1:
            raise DomainError("VALIDATION_ERROR", "抵现上限比例必须在 0~1 之间", 422)
        current["max_redeem_percent"] = float(percent)
    if "enabled" in payload:
        current["enabled"] = bool(payload["enabled"])
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, "mall_points")
            import json

            payload = json.dumps(current, ensure_ascii=False)
            if row is None:
                row = SystemConfig(config_key="mall_points", config_value=payload, value_type="json", category="mall", description="商城积分配置")
                db.add(row)
            else:
                row.config_value = payload
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
            return current


async def _account(db, account_id: str, *, lock: bool = False) -> MallPointAccount:
    stmt = select(MallPointAccount).where(MallPointAccount.account_id == account_id)
    if lock:
        # 用 INSERT ... ON DUPLICATE KEY UPDATE 确保账户行存在后再加行锁：
        # 对缺失行的 SELECT ... FOR UPDATE 会加间隙锁，并发创建不同账户时互相阻塞甚至死锁。
        insert_stmt = mysql_insert(MallPointAccount).values(
            id=gen_id("pact"), account_id=account_id, balance=0, total_earned=0
        )
        await db.execute(insert_stmt.on_duplicate_key_update(id=MallPointAccount.id))
        account = await db.scalar(stmt.with_for_update())
        if account is not None:
            return account
    account = await db.scalar(stmt)
    if account is None:
        account = MallPointAccount(account_id=account_id)
        db.add(account)
        await db.flush()
    return account


async def grant_in_session(
    db, account_id: str, change: int, *, reason: str, ref_id: str
) -> dict[str, Any] | None:
    """在调用方事务内发放/回补积分（change 可为负）；同一 ref_id 幂等。"""
    if change == 0:
        return None
    account = await _account(db, account_id, lock=True)
    # 幂等前置判定：同一 ref_id 已发放过直接返回当前余额
    existing = await db.scalar(
        select(MallPointFlow.id).where(
            MallPointFlow.account_id == account_id, MallPointFlow.ref_id == ref_id
        )
    )
    if existing:
        return {
            "balance": int(account.balance or 0),
            "change": 0,
            "reason": reason,
            "ref_id": ref_id,
            "idempotent": True,
        }
    balance = int(account.balance or 0) + change
    if balance < 0:
        raise DomainError("MALL_POINTS_NOT_ENOUGH", "积分余额不足", 409)
    account.balance = balance
    if change > 0:
        account.total_earned = int(account.total_earned or 0) + change
    db.add(
        MallPointFlow(
            id=gen_id("pflw"),
            account_id=account_id,
            change=change,
            balance_after=balance,
            reason=reason,
            ref_id=ref_id,
        )
    )
    await db.flush()
    return {"balance": balance, "change": change, "reason": reason, "ref_id": ref_id}


async def grant(account_id: str, change: int, *, reason: str, ref_id: str) -> dict[str, Any] | None:
    """发放/回补积分（change 可为负）。流水 ref_id 幂等：重复提交返回当前余额。"""
    if change == 0:
        return None
    async with SessionLocal() as db:
        async with db.begin():
            return await grant_in_session(
                db, account_id, change, reason=reason, ref_id=ref_id
            )


async def deduct(account_id: str, points: int, *, reason: str, ref_id: str) -> int:
    """条件扣减积分（余额不足返回 0 让调用方报业务错误）。"""
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                update(MallPointAccount)
                .where(MallPointAccount.account_id == account_id, MallPointAccount.balance >= points)
                .values(balance=MallPointAccount.balance - points)
            )
            if result.rowcount == 0:
                return 0
            account = await _account(db, account_id)
            stmt = mysql_insert(MallPointFlow).values(
                id=gen_id("pflw"),
                account_id=account_id,
                change=-points,
                balance_after=int(account.balance or 0),
                reason=reason,
                ref_id=ref_id,
            )
            await db.execute(stmt.on_duplicate_key_update(balance_after=stmt.inserted.balance_after))
            return int(account.balance or 0)


async def reward_for_payment(account_id: str, payment: Payment, config: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """支付成功返积分：幂等键 order_pay:{payment_id}，配置关闭时跳过。"""
    cfg = config or await get_config()
    if not cfg.get("enabled", True):
        return None
    points = int(float(payment.amount or 0)) * int(cfg.get("earn_per_yuan", EARN_PER_YUAN))
    if points <= 0:
        return None
    return await grant(account_id, points, reason="order_pay", ref_id=f"order_pay:{payment.id}")


async def redeem_discount(account_id: str, total: Decimal, points_to_use: int, config: dict[str, Any] | None = None) -> tuple[int, Decimal]:
    """计算积分抵现：返回 (实际使用积分, 抵扣金额)。校验余额与上限，不扣减。"""
    if points_to_use <= 0:
        return 0, Decimal("0.00")
    cfg = config or await get_config()
    if not cfg.get("enabled", True):
        raise DomainError("MALL_POINTS_DISABLED", "积分抵扣未开启", 409)
    rate = Decimal(str(cfg.get("points_per_yuan", POINTS_PER_YUAN)))
    max_percent = Decimal(str(cfg.get("max_redeem_percent", MAX_REDEEM_PERCENT)))
    max_points = int(total * max_percent * rate)
    use = min(int(points_to_use), max_points)
    if use <= 0:
        return 0, Decimal("0.00")
    async with SessionLocal() as db:
        account = await db.scalar(select(MallPointAccount).where(MallPointAccount.account_id == account_id))
        balance = int(account.balance or 0) if account else 0
    if balance < use:
        raise DomainError("MALL_POINTS_NOT_ENOUGH", f"积分不足（当前 {balance} 分）", 409)
    return use, (Decimal(use) / rate).quantize(Decimal("0.01"))


async def get_account(account_id: str) -> dict[str, Any]:
    cfg = await get_config()
    async with SessionLocal() as db:
        account = await db.scalar(select(MallPointAccount).where(MallPointAccount.account_id == account_id))
        balance = int(account.balance or 0) if account else 0
        total_earned = int(account.total_earned or 0) if account else 0
    level = next((name for threshold, name in LEVELS if total_earned >= threshold), "普通会员")
    next_level = next(((threshold, name) for threshold, name in LEVELS if total_earned < threshold), None)
    return {
        "balance": balance,
        "total_earned": total_earned,
        "level": level,
        "next_level": {"name": next_level[1], "threshold": next_level[0], "gap": next_level[0] - total_earned} if next_level else None,
        "config": cfg,
    }


async def list_flows(account_id: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        total = await db.scalar(select(func.count(MallPointFlow.id)).where(MallPointFlow.account_id == account_id))
        rows = (
            await db.execute(
                select(MallPointFlow)
                .where(MallPointFlow.account_id == account_id)
                .order_by(MallPointFlow.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        from app.shared.serialization import model_dict

        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


__all__ = [
    "CONFIG_KEY",
    "default_config",
    "get_config",
    "save_config",
    "grant",
    "grant_in_session",
    "deduct",
    "reward_for_payment",
    "redeem_discount",
    "get_account",
    "list_flows",
]
