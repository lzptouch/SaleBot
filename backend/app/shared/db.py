from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy import text
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from app.shared.config import settings


class Base(DeclarativeBase):
    pass


# MySQL 会话时区固定为 UTC：server_default CURRENT_TIMESTAMP(3) 与 Python 侧 utcnow() 写入同一基准，
# 避免同一行出现两套时间（历史故障：DB 容器 TZ=Asia/Shanghai，created_at 比 paid_at 快 8 小时）。
engine = create_async_engine(
    settings.database_url,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
    connect_args={"init_command": "SET time_zone = '+00:00'"},
)
SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


def utcnow() -> datetime:
    """无时区的 UTC 时间（写库用，MySQL DATETIME 不带时区）。"""
    return datetime.now(UTC).replace(tzinfo=None)


def utcnow_iso() -> str:
    """带时区的 UTC ISO 串（对外输出用，前端据此换算本地时间）。"""
    return datetime.now(UTC).isoformat()


def iso_utc(value: datetime | None) -> str | None:
    """把库里的 naive UTC 时间转成带时区的 ISO 串；已是 aware 的按 UTC 归一。"""
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat()


def gen_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:20]}"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), server_default=text("CURRENT_TIMESTAMP(3)"))
    updated_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), server_default=text("CURRENT_TIMESTAMP(3)"), onupdate=text("CURRENT_TIMESTAMP(3)"))


