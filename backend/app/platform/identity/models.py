"""按业务域归属的 ORM 模型（表名与字段保持不变）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    String,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id


class Account(Base, TimestampMixin):
    __tablename__ = "accounts"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("acc"))
    username: Mapped[str] = mapped_column(String(32), unique=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True)
    phone: Mapped[str | None] = mapped_column(String(32), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    password_algo: Mapped[str] = mapped_column(String(16), default="argon2id")
    display_name: Mapped[str] = mapped_column(String(128), default="")
    avatar: Mapped[str] = mapped_column(String(255), default="")
    roles: Mapped[list] = mapped_column(JSON, default=list)
    primary_role: Mapped[str] = mapped_column(String(16), index=True)
    status: Mapped[int] = mapped_column(default=1, index=True)
    failed_count: Mapped[int] = mapped_column(default=0)
    locked_until: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    mfa_secret: Mapped[str] = mapped_column(String(255), default="")
    mfa_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    work_no: Mapped[str | None] = mapped_column(String(32), unique=True)
    dept_id: Mapped[str] = mapped_column(String(32), default="")
    max_concurrent: Mapped[int] = mapped_column(default=3)
    decline_count: Mapped[int] = mapped_column(default=0)
    last_login_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    last_login_ip: Mapped[str] = mapped_column(String(64), default="")

class CustomerProfile(Base, TimestampMixin):
    __tablename__ = "customer_profiles"
    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    nickname: Mapped[str] = mapped_column(String(64), default="")
    vip_level: Mapped[int] = mapped_column(default=0)
    vip_expire_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    tags: Mapped[list | None] = mapped_column(JSON)
    blacklist_until: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    blacklist_reason: Mapped[str] = mapped_column(String(255), default="")
    remark: Mapped[str] = mapped_column(String(255), default="")
    last_channel_code: Mapped[str] = mapped_column(String(32), default="")
    last_active_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))

class Role(Base, TimestampMixin):
    __tablename__ = "role"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: gen_id("role"))
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(String(255), default="")
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=True)

class Permission(Base, TimestampMixin):
    __tablename__ = "permission"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: gen_id("perm"))
    code: Mapped[str] = mapped_column(String(64), unique=True)
    resource: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(64), default="")

class RolePermission(Base, TimestampMixin):
    __tablename__ = "role_permissions"
    role_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    permission_id: Mapped[str] = mapped_column(String(32), primary_key=True)
