"""余额钱包与统一资产流水。

余额的每次增减都通过本模块，在同一个数据库事务内完成：
1. 行锁读取钱包（`SELECT ... FOR UPDATE`）串行化同一账户的并发操作；
2. 用条件 UPDATE 落余额，余额不足直接失败；
3. 写入 `mall_account_log`，以 `(account_id, asset_type, ref_id)` 唯一约束兜底幂等。

外部渠道调用不得放进这里的数据库事务；调用方先完成本地记账，再通过 outbox/回调补偿。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, update

from app.modules.mall.models import AccountBalance, MallAccountLog
from app.modules.mall.money import ZERO, money
from app.shared.db import SessionLocal
from app.shared.errors import DomainError


async def _ensure_account(db, account_id: str, *, lock: bool = False) -> AccountBalance:
    stmt = select(AccountBalance).where(AccountBalance.account_id == account_id)
    if lock:
        stmt = stmt.with_for_update()
    account = await db.scalar(stmt)
    if account is None:
        account = AccountBalance(account_id=account_id)
        db.add(account)
        await db.flush()
    return account


async def _existing_log(db, account_id: str, asset_type: str, ref_id: str) -> MallAccountLog | None:
    if not ref_id:
        return None
    return await db.scalar(
        select(MallAccountLog)
        .where(
            MallAccountLog.account_id == account_id,
            MallAccountLog.asset_type == asset_type,
            MallAccountLog.ref_id == ref_id,
        )
        .with_for_update()
    )


def _log_dict(row: MallAccountLog, *, idempotent: bool) -> dict[str, Any]:
    return {
        "id": row.id,
        "account_id": row.account_id,
        "asset_type": row.asset_type,
        "change": float(row.change or 0),
        "balance_after": float(row.balance_after or 0),
        "frozen_after": float(row.frozen_after or 0),
        "reason": row.reason,
        "ref_id": row.ref_id,
        "idempotent": idempotent,
    }


async def apply_balance_change(
    db,
    account_id: str,
    delta: Any,
    *,
    reason: str,
    ref_id: str,
    total_recharge: Any = ZERO,
) -> dict[str, Any]:
    """在调用方事务内变更余额并记流水；同一 ref_id 只生效一次。"""
    change = money(delta)
    recharge_delta = money(total_recharge)
    if change == 0 and recharge_delta == 0:
        raise DomainError("VALIDATION_ERROR", "余额变动金额不能为 0", 422)
    account = await _ensure_account(db, account_id, lock=True)
    existing = await _existing_log(db, account_id, "balance", ref_id)
    if existing is not None:
        return _log_dict(existing, idempotent=True)
    if money(account.balance) + change < 0:
        raise DomainError("MALL_BALANCE_NOT_ENOUGH", "余额不足", 409)
    result = await db.execute(
        update(AccountBalance)
        .where(
            AccountBalance.id == account.id,
            AccountBalance.balance + change >= 0,
        )
        .values(
            balance=AccountBalance.balance + change,
            total_recharge=AccountBalance.total_recharge + recharge_delta,
        )
    )
    if result.rowcount == 0:
        raise DomainError("MALL_BALANCE_NOT_ENOUGH", "余额不足", 409)
    await db.refresh(account)
    row = MallAccountLog(
        account_id=account_id,
        asset_type="balance",
        change=change,
        balance_after=money(account.balance),
        frozen_after=money(account.frozen),
        reason=reason[:64],
        ref_id=ref_id[:128],
    )
    db.add(row)
    await db.flush()
    return _log_dict(row, idempotent=False)


async def credit(
    account_id: str,
    amount: Any,
    *,
    reason: str,
    ref_id: str,
    total_recharge: Any = ZERO,
) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            return await apply_balance_change(
                db,
                account_id,
                amount,
                reason=reason,
                ref_id=ref_id,
                total_recharge=total_recharge,
            )


async def debit(account_id: str, amount: Any, *, reason: str, ref_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            return await apply_balance_change(
                db,
                account_id,
                -money(amount),
                reason=reason,
                ref_id=ref_id,
            )


async def freeze_balance(db, account_id: str, amount: Any, *, ref_id: str) -> dict[str, Any]:
    """冻结余额（提现申请）；冻结变化也记流水，金额 change 为 0。"""
    value = money(amount)
    if value <= 0:
        raise DomainError("VALIDATION_ERROR", "冻结金额必须大于 0", 422)
    account = await _ensure_account(db, account_id, lock=True)
    existing = await _existing_log(db, account_id, "balance", ref_id)
    if existing is not None:
        return _log_dict(existing, idempotent=True)
    available = money(account.balance) - money(account.frozen)
    if available < value:
        raise DomainError("MALL_BALANCE_NOT_ENOUGH", "可用余额不足", 409)
    result = await db.execute(
        update(AccountBalance)
        .where(
            AccountBalance.id == account.id,
            AccountBalance.balance - AccountBalance.frozen >= value,
        )
        .values(frozen=AccountBalance.frozen + value)
    )
    if result.rowcount == 0:
        raise DomainError("MALL_BALANCE_NOT_ENOUGH", "可用余额不足", 409)
    await db.refresh(account)
    row = MallAccountLog(
        account_id=account_id,
        asset_type="balance",
        change=ZERO,
        balance_after=money(account.balance),
        frozen_after=money(account.frozen),
        reason="withdraw_freeze",
        ref_id=ref_id[:128],
    )
    db.add(row)
    await db.flush()
    return _log_dict(row, idempotent=False)


async def unfreeze_balance(db, account_id: str, amount: Any, *, ref_id: str) -> dict[str, Any]:
    """解冻余额（提现驳回/用户取消）。"""
    value = money(amount)
    account = await _ensure_account(db, account_id, lock=True)
    existing = await _existing_log(db, account_id, "balance", ref_id)
    if existing is not None:
        return _log_dict(existing, idempotent=True)
    if money(account.frozen) < value:
        raise DomainError("MALL_WITHDRAW_FROZEN_MISMATCH", "冻结余额不足，无法解冻", 409)
    result = await db.execute(
        update(AccountBalance)
        .where(AccountBalance.id == account.id, AccountBalance.frozen >= value)
        .values(frozen=AccountBalance.frozen - value)
    )
    if result.rowcount == 0:
        raise DomainError("MALL_WITHDRAW_FROZEN_MISMATCH", "冻结余额不足，无法解冻", 409)
    await db.refresh(account)
    row = MallAccountLog(
        account_id=account_id,
        asset_type="balance",
        change=ZERO,
        balance_after=money(account.balance),
        frozen_after=money(account.frozen),
        reason="withdraw_unfreeze",
        ref_id=ref_id[:128],
    )
    db.add(row)
    await db.flush()
    return _log_dict(row, idempotent=False)


async def settle_frozen(db, account_id: str, amount: Any, *, ref_id: str, reason: str) -> dict[str, Any]:
    """出款成功：同时扣减余额与冻结额，记一笔真实余额流出。"""
    value = money(amount)
    account = await _ensure_account(db, account_id, lock=True)
    existing = await _existing_log(db, account_id, "balance", ref_id)
    if existing is not None:
        return _log_dict(existing, idempotent=True)
    if money(account.frozen) < value or money(account.balance) < value:
        raise DomainError("MALL_WITHDRAW_FROZEN_MISMATCH", "冻结余额不足，无法出款", 409)
    result = await db.execute(
        update(AccountBalance)
        .where(
            AccountBalance.id == account.id,
            AccountBalance.frozen >= value,
            AccountBalance.balance >= value,
        )
        .values(
            balance=AccountBalance.balance - value,
            frozen=AccountBalance.frozen - value,
        )
    )
    if result.rowcount == 0:
        raise DomainError("MALL_WITHDRAW_FROZEN_MISMATCH", "冻结余额不足，无法出款", 409)
    await db.refresh(account)
    row = MallAccountLog(
        account_id=account_id,
        asset_type="balance",
        change=-value,
        balance_after=money(account.balance),
        frozen_after=money(account.frozen),
        reason=reason[:64],
        ref_id=ref_id[:128],
    )
    db.add(row)
    await db.flush()
    return _log_dict(row, idempotent=False)


async def list_logs(
    account_id: str,
    *,
    all_accounts: bool = False,
    asset_type: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallAccountLog)
        if not all_accounts:
            stmt = stmt.where(MallAccountLog.account_id == account_id)
        if asset_type:
            stmt = stmt.where(MallAccountLog.asset_type == asset_type)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallAccountLog.created_at.desc(), MallAccountLog.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
    return {
        "items": [
            {
                **_log_dict(row, idempotent=False),
                "created_at": row.created_at.isoformat() if row.created_at else "",
            }
            for row in rows
        ],
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
    }


__all__ = [
    "apply_balance_change",
    "credit",
    "debit",
    "freeze_balance",
    "list_logs",
    "settle_frozen",
    "unfreeze_balance",
]
