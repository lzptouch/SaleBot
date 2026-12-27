"""P3 支付对账（W3-5）：三方流水导入核对与差异单管理。

口径：
- 导入格式（沙箱通道模拟对账文件）：``{"txn_id", "order_no", "amount", "status"}``；
- 匹配优先级：本地 ``payment.provider_txn_id == txn_id`` → 回退订单号最新流水；
- 差异类型：missing_local（本地无流水）/ amount_mismatch（金额不一致）/
  status_mismatch（本地未成功而三方成功）；金额容差 0.01；
- 差异单按 (channel, txn_id) 去重：已存在未决差异不重复建单；
- 核销（resolve/ignore）全程审计留痕。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import String, select
from sqlalchemy.dialects.mysql import BIGINT, DATETIME, DECIMAL
from sqlalchemy.orm import Mapped, mapped_column

from app.bootstrap.models import Payment
from app.modules.mall.money import money
from app.shared.db import Base, SessionLocal, utcnow
from app.shared.errors import DomainError

DIFF_TYPES = ("missing_local", "amount_mismatch", "status_mismatch")
RESOLVE_ACTIONS = ("resolve", "ignore")
AMOUNT_TOLERANCE = 0.01


class MallReconcileDiff(Base):
    """对账差异单（W3-5）。"""

    __tablename__ = "mall_reconcile_diff"

    id: Mapped[int] = mapped_column(BIGINT(), primary_key=True, autoincrement=True)
    channel: Mapped[str] = mapped_column(String(32), default="", index=True)
    txn_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    order_no: Mapped[str] = mapped_column(String(64), default="", index=True)
    amount_channel: Mapped[Any] = mapped_column(DECIMAL(12, 2), default=0)
    amount_local: Mapped[Any] = mapped_column(DECIMAL(12, 2), nullable=True)
    diff_type: Mapped[str] = mapped_column(String(32), default="", index=True)
    detail: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    note: Mapped[str] = mapped_column(String(255), default="")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    resolved_by: Mapped[str] = mapped_column(String(64), default="")


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


async def import_records(channel: str, records: list[dict[str, Any]], actor_id: str) -> dict[str, Any]:
    """导入三方对账记录并生成差异单；返回核对摘要。"""
    if not channel:
        raise DomainError("VALIDATION_ERROR", "channel 必填", 422)
    if not isinstance(records, list) or not records:
        raise DomainError("VALIDATION_ERROR", "records 必须为非空数组", 422)

    matched = 0
    created = 0
    skipped = 0
    async with SessionLocal() as db:
        for raw in records[:500]:
            txn_id = str(raw.get("txn_id") or "").strip()[:128]
            order_no = str(raw.get("order_no") or "").strip()[:64]
            try:
                amount_channel = money(raw.get("amount"))
            except Exception:  # noqa: BLE001 - 非法金额按差异记录
                amount_channel = money(0)
            channel_status = str(raw.get("status") or "success")
            if not txn_id and not order_no:
                skipped += 1
                continue

            payment = None
            if txn_id:
                payment = await db.scalar(select(Payment).where(Payment.provider_txn_id == txn_id).order_by(Payment.created_at.desc()).limit(1))
            if payment is None and order_no:
                payment = await db.scalar(select(Payment).where(Payment.order_no == order_no).order_by(Payment.created_at.desc()).limit(1))

            diff_type = ""
            detail = ""
            amount_local = None
            if payment is None:
                diff_type = "missing_local"
                detail = f"本地无流水（三方 {channel_status} ¥{amount_channel}）"
            else:
                amount_local = money(payment.amount)
                if abs(float(amount_local) - float(amount_channel)) > AMOUNT_TOLERANCE:
                    diff_type = "amount_mismatch"
                    detail = f"本地 ¥{amount_local} ≠ 三方 ¥{amount_channel}"
                elif channel_status == "success" and payment.status not in {"success", "paid"}:
                    diff_type = "status_mismatch"
                    detail = f"本地状态 {payment.status} ≠ 三方 success"

            if not diff_type:
                matched += 1
                continue
            exists = await db.scalar(
                select(MallReconcileDiff.id).where(
                    MallReconcileDiff.channel == channel,
                    MallReconcileDiff.txn_id == txn_id,
                    MallReconcileDiff.status == "pending",
                )
            )
            if exists:
                skipped += 1
                continue
            db.add(
                MallReconcileDiff(
                    channel=channel,
                    txn_id=txn_id,
                    order_no=order_no or (payment.order_no if payment else ""),
                    amount_channel=amount_channel,
                    amount_local=amount_local,
                    diff_type=diff_type,
                    detail=detail[:255],
                    status="pending",
                    created_by=actor_id,
                )
            )
            created += 1
        await db.commit()
    return {"channel": channel, "imported": len(records), "matched": matched, "diffs_created": created, "skipped": skipped}


async def list_diffs(status: str = "", limit: int = 100) -> dict[str, Any]:
    limit = max(1, min(500, limit))
    async with SessionLocal() as db:
        stmt = select(MallReconcileDiff).order_by(MallReconcileDiff.id.desc()).limit(limit)
        if status in {"pending", "resolved", "ignored"}:
            stmt = stmt.where(MallReconcileDiff.status == status)
        rows = (await db.execute(stmt)).scalars().all()
    items = [
        {
            "id": row.id,
            "channel": row.channel,
            "txn_id": row.txn_id,
            "order_no": row.order_no,
            "amount_channel": float(row.amount_channel or 0),
            "amount_local": float(row.amount_local) if row.amount_local is not None else None,
            "diff_type": row.diff_type,
            "detail": row.detail,
            "status": row.status,
            "note": row.note,
            "created_by": row.created_by,
            "created_at": row.created_at.isoformat() if row.created_at else "",
            "resolved_at": row.resolved_at.isoformat() if row.resolved_at else "",
            "resolved_by": row.resolved_by,
        }
        for row in rows
    ]
    return {"items": items, "total": len(items)}


async def resolve_diff(diff_id: int, action: str, note: str, actor_id: str) -> dict[str, Any]:
    if action not in RESOLVE_ACTIONS:
        raise DomainError("VALIDATION_ERROR", "action 必须为 resolve|ignore", 422)
    async with SessionLocal() as db:
        row = await db.get(MallReconcileDiff, diff_id)
        if not row:
            raise DomainError("NOT_FOUND", "差异单不存在", 404)
        if row.status != "pending":
            raise DomainError("VALIDATION_ERROR", "差异单已核销", 409)
        row.status = "resolved" if action == "resolve" else "ignored"
        row.note = (note or "").strip()[:255]
        row.resolved_at = _now()
        row.resolved_by = actor_id
        await db.commit()
        return {"id": row.id, "status": row.status, "resolved_by": actor_id}
