"""按业务域归属的 ORM 模型（表名与字段保持不变）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id, utcnow


class SystemConfig(Base, TimestampMixin):
    __tablename__ = "system_config"
    config_key: Mapped[str] = mapped_column(String(128), primary_key=True)
    config_value: Mapped[str] = mapped_column(Text, default="")
    value_type: Mapped[str] = mapped_column(String(16), default="string")
    category: Mapped[str] = mapped_column(String(32), default="platform")
    description: Mapped[str] = mapped_column(String(255), default="")
    is_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    version: Mapped[int] = mapped_column(default=1)
    updated_by: Mapped[str] = mapped_column(String(64), default="")

class SystemNotice(Base, TimestampMixin):
    __tablename__ = "system_notice"
    id: Mapped[str] = mapped_column(String(40), primary_key=True, default=lambda: gen_id("nt"))
    title: Mapped[str] = mapped_column(String(128))
    content: Mapped[str] = mapped_column(Text)
    level: Mapped[str] = mapped_column(String(16), default="info")
    status: Mapped[str] = mapped_column(String(16), default="published")
    created_by: Mapped[str] = mapped_column(String(64), default="")
    published_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    revoked_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class Note(Base, TimestampMixin):
    __tablename__ = "notes"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("note"))
    domain: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[str] = mapped_column(String(128), index=True)
    account_id: Mapped[str] = mapped_column(String(64), default="")
    author_id: Mapped[str] = mapped_column(String(64))
    content: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(String(16), default="internal")

class MonitorMetric(Base):
    __tablename__ = "monitor_metric"
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    metric_key: Mapped[str] = mapped_column(String(64), index=True)
    metric_value: Mapped[float] = mapped_column(Float)
    dimension: Mapped[str] = mapped_column(String(64), default="")
    bucket_ts: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow, index=True)

class DashboardSnapshot(Base, TimestampMixin):
    __tablename__ = "dashboard_snapshot"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    snapshot_type: Mapped[str] = mapped_column(String(16))
    bucket_date: Mapped[str] = mapped_column(String(16))
    bucket_hour: Mapped[int] = mapped_column(default=0)
    metric_key: Mapped[str] = mapped_column(String(64))
    metric_value: Mapped[float] = mapped_column(Float, default=0)
    dimension: Mapped[str] = mapped_column(String(64), default="")
    __table_args__ = (UniqueConstraint("snapshot_type", "bucket_date", "bucket_hour", "metric_key", name="uq_snapshot"),)
