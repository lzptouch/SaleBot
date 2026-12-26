"""图像识别域 ORM 模型（MySQL 方言，替代源系统 PostgreSQL 4 表）。"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    DECIMAL,
    JSON,
    BigInteger,
    Boolean,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin


class ImageAnalysis(Base, TimestampMixin):
    """分析结果主表（单图 = md5；多图 = m_{N}_{avg32}）。"""

    __tablename__ = "image_analysis"
    __table_args__ = (
        UniqueConstraint("image_id", name="uk_image_analysis_image_id"),
        Index("idx_image_analysis_account", "account_id"),
        Index("idx_image_analysis_request", "request_id"),
        Index("idx_image_analysis_thread", "thread_id"),
        Index("idx_image_analysis_trace", "trace_id"),
        Index("idx_image_analysis_created", "created_at"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    image_id: Mapped[str] = mapped_column(String(128), nullable=False)
    account_id: Mapped[str] = mapped_column(String(64), nullable=False)
    thread_id: Mapped[str | None] = mapped_column(String(128))
    request_id: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="user")
    description: Mapped[str | None] = mapped_column(Text)
    trade_result: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    model_name: Mapped[str | None] = mapped_column(String(128))
    matched: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    error: Mapped[str | None] = mapped_column(String(512))


class ImageRequestLog(Base):
    """请求审计日志（同步写，拿到自增 id 供全链路关联）。"""

    __tablename__ = "image_request_logs"
    __table_args__ = (
        Index("idx_image_req_logs_created", "created_at"),
        Index("idx_image_req_logs_msg", "message_id"),
        Index("idx_image_req_logs_acct", "account_id"),
        Index("idx_image_req_logs_trace", "trace_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), server_default=text("CURRENT_TIMESTAMP(3)"))
    account_id: Mapped[str | None] = mapped_column(String(64))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    message_id: Mapped[str | None] = mapped_column(String(128))
    filename: Mapped[list[str] | None] = mapped_column(JSON)
    image_count: Mapped[int] = mapped_column(Integer, default=1)
    image_metadata: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    transaction_type: Mapped[str | None] = mapped_column(String(32))
    share_price: Mapped[Decimal | None] = mapped_column(DECIMAL(18, 6))
    share: Mapped[Decimal | None] = mapped_column(DECIMAL(18, 6))
    amount: Mapped[Decimal | None] = mapped_column(DECIMAL(20, 6))
    currency: Mapped[str | None] = mapped_column(String(16))
    cycle: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    description: Mapped[str | None] = mapped_column(Text)


class ImageResponseLog(Base):
    """响应审计日志（deferred 后置写，对响应延迟零贡献）。"""

    __tablename__ = "image_response_logs"
    __table_args__ = (
        Index("idx_image_resp_logs_created", "created_at"),
        Index("idx_image_resp_logs_req", "request_id"),
        Index("idx_image_resp_logs_trace", "trace_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    request_id: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), server_default=text("CURRENT_TIMESTAMP(3)"))
    trace_id: Mapped[str | None] = mapped_column(String(64))
    transaction_type: Mapped[str | None] = mapped_column(String(32))
    target: Mapped[str | None] = mapped_column(String(128))
    share_price: Mapped[Decimal | None] = mapped_column(DECIMAL(18, 6))
    share: Mapped[Decimal | None] = mapped_column(DECIMAL(18, 6))
    amount: Mapped[Decimal | None] = mapped_column(DECIMAL(20, 6))
    currency: Mapped[str | None] = mapped_column(String(16))
    cycle: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    description: Mapped[str | None] = mapped_column(Text)
    error_detail: Mapped[str | None] = mapped_column(Text)
    is_success: Mapped[bool | None] = mapped_column(Boolean)
    image_count: Mapped[int] = mapped_column(Integer, default=1)
    image_metadata: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    latency_ms: Mapped[int | None] = mapped_column(Integer)
