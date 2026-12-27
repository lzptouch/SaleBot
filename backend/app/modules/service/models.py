"""按业务域归属的 ORM 模型（表名与字段保持不变）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    Computed,
    Float,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id, utcnow


class ServiceSession(Base, TimestampMixin):
    __tablename__ = "service_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("sess"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(16), default="hub")
    channel: Mapped[str] = mapped_column(String(16), default="web", index=True)
    stage: Mapped[str] = mapped_column(String(16), default="bot", index=True)
    status: Mapped[str] = mapped_column(String(16), default="active", index=True)
    intent: Mapped[str] = mapped_column(String(32), default="")
    intent_confidence: Mapped[float] = mapped_column(Float, default=0)
    last_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    user_last_read_seq: Mapped[int] = mapped_column(BigInteger, default=0)
    assignee_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    handoff_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    assigned_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    last_active: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    close_reason: Mapped[str] = mapped_column(String(255), default="")
    summary: Mapped[dict | None] = mapped_column(JSON)
    quality: Mapped[dict | None] = mapped_column(JSON)
    # W2-7 会话扩展元数据（如 Widget pre-chat 表单收集的访客资料）
    meta: Mapped[dict | None] = mapped_column("session_meta", JSON)
    csat_response_id: Mapped[str | None] = mapped_column(String(64))
    ticket_id: Mapped[str | None] = mapped_column(String(64))

class ServiceMessage(Base):
    __tablename__ = "service_messages"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("msg"))
    session_id: Mapped[str] = mapped_column(String(64), index=True)
    seq: Mapped[int] = mapped_column(BigInteger)
    sender_role: Mapped[str] = mapped_column(String(16))
    sender_id: Mapped[str] = mapped_column(String(64), default="")
    msg_type: Mapped[str] = mapped_column(String(16), default="text")
    content: Mapped[str] = mapped_column(Text)
    citations: Mapped[list | None] = mapped_column(JSON)
    cards: Mapped[list | None] = mapped_column(JSON)
    extra_data: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    __table_args__ = (UniqueConstraint("session_id", "seq", name="uniq_session_seq"),)

class HandoffTask(Base, TimestampMixin):
    __tablename__ = "handoff_tasks"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ho"))
    domain: Mapped[str] = mapped_column(String(16), index=True)
    ref_id: Mapped[str] = mapped_column(String(128), index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    reason: Mapped[str] = mapped_column(String(64), default="")
    risk_level: Mapped[str] = mapped_column(String(16), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    source: Mapped[str] = mapped_column(String(32), default="")
    assignee_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    resolution: Mapped[str] = mapped_column(String(500), default="")
    extra: Mapped[dict | None] = mapped_column("metadata", JSON)
    active_key: Mapped[str | None] = mapped_column(
        String(160),
        Computed(
            "CASE WHEN status IN ('pending','queued','assigned','accepted') "
            "THEN CONCAT(domain, ':', ref_id) ELSE NULL END",
            persisted=True,
        ),
        unique=True,
    )
    assigned_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    accepted_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    resolved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    first_response_due_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    first_response_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    sla_breached_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class QueueEntry(Base, TimestampMixin):
    __tablename__ = "queue_entries"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("q"))
    task_id: Mapped[str] = mapped_column(String(64), unique=True)
    domain: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[str] = mapped_column(String(128), index=True)
    queue_name: Mapped[str] = mapped_column(String(32), default="default")
    priority: Mapped[int] = mapped_column(default=100)
    priority_score: Mapped[float] = mapped_column(Float, default=100)
    enqueue_time: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    assign_time: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    assignee_id: Mapped[str] = mapped_column(String(64), default="")
    status: Mapped[str] = mapped_column(String(16), default="waiting", index=True)
    accept_deadline: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    timeout_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    timeout_notified: Mapped[bool] = mapped_column(Boolean, default=False)

class HandoffEvent(Base):
    __tablename__ = "handoff_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("evt"))
    task_id: Mapped[str] = mapped_column(String(64), index=True)
    event_type: Mapped[str] = mapped_column(String(32))
    payload: Mapped[dict | None] = mapped_column(JSON)
    operator_role: Mapped[str] = mapped_column(String(16), default="")
    operator_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)

class AssignmentRecord(Base):
    __tablename__ = "assignment_records"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("asg"))
    task_id: Mapped[str] = mapped_column(String(64), index=True)
    candidates: Mapped[list | None] = mapped_column(JSON)
    scores: Mapped[dict | None] = mapped_column(JSON)
    policy_version: Mapped[str] = mapped_column(String(32), default="v1")
    mode: Mapped[str] = mapped_column(String(32), default="auto_accept")
    result: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(255), default="")
    operator_id: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)

class Ticket(Base, TimestampMixin):
    __tablename__ = "ticket"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("tk"))
    domain: Mapped[str] = mapped_column(String(16), default="service")
    ref_id: Mapped[str] = mapped_column(String(128), default="", index=True)
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(32), default="inquiry")
    title: Mapped[str] = mapped_column(String(255))
    content: Mapped[str] = mapped_column(Text, default="")
    assignee_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    created_by: Mapped[str] = mapped_column(String(64), default="")
    priority: Mapped[str] = mapped_column(String(16), default="normal")
    status: Mapped[str] = mapped_column(String(16), default="open", index=True)
    resolution: Mapped[str] = mapped_column(Text, default="")
    cancel_reason: Mapped[str] = mapped_column(String(255), default="")
    resolved_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    closed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    sla_due_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    first_response_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    sla_breached_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class TicketComment(Base, TimestampMixin):
    __tablename__ = "ticket_comment"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("tcm"))
    ticket_id: Mapped[str] = mapped_column(String(64), index=True)
    author_id: Mapped[str] = mapped_column(String(64), default="")
    author_role: Mapped[str] = mapped_column(String(16), default="")
    content: Mapped[str] = mapped_column(Text)
    visibility: Mapped[str] = mapped_column(String(16), default="public")

class CsatSurvey(Base, TimestampMixin):
    __tablename__ = "csat_survey"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("cs"))
    scene: Mapped[str] = mapped_column(String(32), default="service")
    title: Mapped[str] = mapped_column(String(128), default="服务满意度评价")
    status: Mapped[str] = mapped_column(String(16), default="active")

class CsatResponse(Base, TimestampMixin):
    __tablename__ = "csat_responses"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("csr"))
    domain: Mapped[str] = mapped_column(String(16), default="service")
    ref_id: Mapped[str] = mapped_column(String(128))
    account_id: Mapped[str] = mapped_column(String(64))
    agent_id: Mapped[str] = mapped_column(String(64), default="")
    score: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    __table_args__ = (UniqueConstraint("domain", "ref_id", name="uq_csat_ref"),)

class CsatSummary(Base, TimestampMixin):
    __tablename__ = "csat_summary"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("csm"))
    domain: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[str] = mapped_column(String(128), unique=True)
    score: Mapped[int] = mapped_column(Integer)
    comment: Mapped[str] = mapped_column(Text, default="")
    response_id: Mapped[str] = mapped_column(String(64))

class OfflineMessage(Base, TimestampMixin):
    __tablename__ = "offline_message"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("off"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    domain: Mapped[str] = mapped_column(String(16))
    ref_id: Mapped[str] = mapped_column(String(128), default="")
    msg_id: Mapped[str] = mapped_column(String(64), unique=True)
    content: Mapped[str] = mapped_column(Text)
    payload: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    delivered_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    ack_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class AgentSessionHistory(Base, TimestampMixin):
    __tablename__ = "agent_session_history"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("ash"))
    session_id: Mapped[str] = mapped_column(String(64), unique=True)
    domain: Mapped[str] = mapped_column(String(16), default="service")
    agent_id: Mapped[str] = mapped_column(String(64), index=True)
    account_id: Mapped[str] = mapped_column(String(64))
    message_count: Mapped[int] = mapped_column(default=0)
    duration_seconds: Mapped[int] = mapped_column(default=0)
    transfer_count: Mapped[int] = mapped_column(default=0)
    csat_score: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str] = mapped_column(Text, default="")
    closed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class HelpArticle(Base, TimestampMixin):
    __tablename__ = "help_articles"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("help"))
    slug: Mapped[str] = mapped_column(String(160), unique=True)
    title: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(64), default="通用", index=True)
    summary: Mapped[str] = mapped_column(String(500), default="")
    content: Mapped[str] = mapped_column(Text)
    keywords: Mapped[list | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(16), default="published", index=True)
    view_count: Mapped[int] = mapped_column(default=0)
    helpful_count: Mapped[int] = mapped_column(default=0)
    created_by: Mapped[str] = mapped_column(String(64), default="")
