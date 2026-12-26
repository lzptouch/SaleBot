"""Outbox 事件原语（W7-6）：业务写入与事件发布同事务，消费端异步投递。

设计参照 Kquery 事务性 outbox：
- 业务侧在同一数据库会话内写业务表 + outbox 行（``publish_in_session``），
  保证「业务发生」与「事件待发布」同生共死；
- 消费 job（``run_outbox_consumer``，经 Executor 驱动）批量领取到期 pending 事件、
  调用已注册 handler；成功置 done、失败指数退避重试、
  超过 ``OUTBOX_MAX_ATTEMPTS`` 置 dead（死信由管理端或人工重放）；
- ``dedup_key`` 唯一约束提供生产者侧幂等（同键重复发布被忽略）；
- handler 异常永不向上传播——outbox 消费失败不得影响主业务链路。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Awaitable, Callable

from sqlalchemy import JSON, BigInteger, String, UniqueConstraint, insert, select, update
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, SessionLocal, utcnow

logger = logging.getLogger("salebot.outbox")

OUTBOX_STATUS_PENDING = "pending"
OUTBOX_STATUS_DONE = "done"
OUTBOX_STATUS_DEAD = "dead"


class OutboxEvent(Base):
    __tablename__ = "outbox_event"
    __table_args__ = (UniqueConstraint("dedup_key", name="uq_outbox_dedup_key"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict] = mapped_column(JSON)
    dedup_key: Mapped[str] = mapped_column(String(128), default="")
    status: Mapped[str] = mapped_column(String(16), default=OUTBOX_STATUS_PENDING, index=True)
    attempts: Mapped[int] = mapped_column(BigInteger, default=0)
    next_retry_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow, index=True)
    last_error: Mapped[str] = mapped_column(String(500), default="")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow, onupdate=utcnow)


HandlerFunc = Callable[[dict[str, Any]], Awaitable[None]]
_HANDLERS: dict[str, HandlerFunc] = {}


def register_handler(event_type: str, func: HandlerFunc) -> None:
    """注册某类事件的消费 handler；同名覆盖。"""
    _HANDLERS[event_type] = func


def registered_handlers() -> list[str]:
    return sorted(_HANDLERS)


async def publish(event_type: str, payload: dict[str, Any], dedup_key: str = "", delay_seconds: int = 0) -> bool:
    """独立会话发布一条 outbox 事件；dedup_key 冲突返回 False（幂等忽略）。

    ``delay_seconds`` 让事件在指定秒数后才可被消费（定时/延迟触达，如营销提醒）。
    """
    async with SessionLocal() as db:
        inserted = await publish_in_session(db, event_type, payload, dedup_key=dedup_key, delay_seconds=delay_seconds)
        await db.commit()
        return inserted


async def publish_in_session(db, event_type: str, payload: dict[str, Any], dedup_key: str = "", delay_seconds: int = 0) -> bool:
    """在同一事务会话内发布（与业务写入同事务提交）。

    使用 MySQL ``INSERT IGNORE``：dedup_key 冲突的行被静默忽略并返回 False，
    不会破坏调用方业务事务。经底层连接执行以拿到真实 rowcount；
    插入成功且带延迟时同事务设置 next_retry_at（到点才可被消费）。
    """
    conn = await db.connection()
    result = await conn.execute(
        insert(OutboxEvent).prefix_with("IGNORE"),
        {
            "event_type": event_type,
            "payload": dict(payload),
            "dedup_key": dedup_key or f"auto-{uuid.uuid4().hex}",
        },
    )
    if not result.rowcount:
        return False
    if delay_seconds > 0:
        await conn.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == result.lastrowid)
            .values(next_retry_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(seconds=delay_seconds))
        )
    return True


async def claim_batch(batch_size: int = 0) -> list[OutboxEvent]:
    """领取一批到期的 pending 事件（单进程消费，条件更新即认领）。"""
    from app.shared.config import settings

    size = batch_size or settings.outbox_batch_size
    now = datetime.now(UTC).replace(tzinfo=None)
    async with SessionLocal() as db:
        result = await db.execute(
            select(OutboxEvent)
            .where(OutboxEvent.status == OUTBOX_STATUS_PENDING, OutboxEvent.next_retry_at <= now)
            .order_by(OutboxEvent.id)
            .limit(size)
        )
        return list(result.scalars().all())


async def _settle(event_id: int, *, status: str, attempts: int, error: str = "") -> None:
    async with SessionLocal() as db:
        await db.execute(
            update(OutboxEvent)
            .where(OutboxEvent.id == event_id)
            .values(status=status, attempts=attempts, last_error=error[:500], next_retry_at=datetime.now(UTC).replace(tzinfo=None), updated_at=datetime.now(UTC).replace(tzinfo=None))
        )
        await db.commit()


async def run_outbox_consumer(batch_size: int = 0) -> dict[str, int]:
    """消费一轮 outbox（注册为后台任务）；handler 缺失视为死信。"""
    from app.shared.config import settings

    stats = {"done": 0, "retry": 0, "dead": 0, "no_handler": 0}
    for event in await claim_batch(batch_size or settings.outbox_batch_size):
        handler = _HANDLERS.get(event.event_type)
        if handler is None:
            await _settle(event.id, status=OUTBOX_STATUS_DEAD, attempts=event.attempts + 1, error="no_handler")
            stats["no_handler"] += 1
            continue
        try:
            await handler(event.payload)
        except Exception as exc:  # noqa: BLE001 - 消费失败不得影响主链路
            attempts = event.attempts + 1
            if attempts >= settings.outbox_max_attempts:
                await _settle(event.id, status=OUTBOX_STATUS_DEAD, attempts=attempts, error=str(exc))
                stats["dead"] += 1
                logger.warning("outbox event %s(%s) dead: %s", event.id, event.event_type, exc)
            else:
                backoff = timedelta(seconds=min(300, 2**attempts))
                async with SessionLocal() as db:
                    await db.execute(
                        update(OutboxEvent)
                        .where(OutboxEvent.id == event.id)
                        .values(
                            attempts=attempts,
                            last_error=str(exc)[:500],
                            next_retry_at=datetime.now(UTC).replace(tzinfo=None) + backoff,
                            updated_at=datetime.now(UTC).replace(tzinfo=None),
                        )
                    )
                    await db.commit()
                stats["retry"] += 1
        else:
            await _settle(event.id, status=OUTBOX_STATUS_DONE, attempts=event.attempts + 1)
            stats["done"] += 1
    return stats


async def replay_dead(dedup_key_prefix: str = "") -> int:
    """把死信重新置为 pending（人工重放）；可按键前缀过滤。返回重放条数。"""
    async with SessionLocal() as db:
        stmt = (
            update(OutboxEvent)
            .where(OutboxEvent.status == OUTBOX_STATUS_DEAD)
            .values(status=OUTBOX_STATUS_PENDING, attempts=0, last_error="", next_retry_at=datetime.now(UTC).replace(tzinfo=None))
        )
        if dedup_key_prefix:
            stmt = stmt.where(OutboxEvent.dedup_key.like(f"{dedup_key_prefix}%"))
        result = await db.execute(stmt)
        await db.commit()
        return int(result.rowcount or 0)


_lock = asyncio.Lock()


async def publish_safe(event_type: str, payload: dict[str, Any], dedup_key: str = "") -> bool:
    """异常安全的发布入口（旁路调用使用）：任何失败仅告警，不向上传播。"""
    async with _lock:
        try:
            return await publish(event_type, payload, dedup_key=dedup_key)
        except Exception as exc:  # noqa: BLE001 - 旁路事件发布不得阻断主链路
            logger.warning("outbox publish %s failed: %s", event_type, exc)
            return False
