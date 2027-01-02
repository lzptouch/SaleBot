"""按业务域归属的 ORM 模型（表名与字段保持不变）。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id, utcnow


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


class MobileRefreshToken(Base, TimestampMixin):
    """用户 App 的刷新令牌；按 family 轮换，库内只保存带服务端密钥的摘要。"""

    __tablename__ = "mobile_refresh_tokens"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mrt"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    family_id: Mapped[str] = mapped_column(String(64), index=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    family_expires_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    rotated_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    revoked_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3))
    replaced_by_id: Mapped[str | None] = mapped_column(String(64))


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


class AccountIdentity(Base, TimestampMixin):
    """账号与外部渠道身份绑定。

    延续既有 ``mall_user_auth`` 表以兼容已上线数据；微信小程序登录、绑定和
    解绑由平台身份层负责，商城域只消费绑定结果（通知、支付 payer）。
    """

    __tablename__ = "mall_user_auth"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("muauth"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    provider: Mapped[str] = mapped_column(String(32), default="wechat_mini")
    openid: Mapped[str] = mapped_column(String(128), default="", index=True)
    unionid: Mapped[str] = mapped_column(String(128), default="")
    nickname: Mapped[str] = mapped_column(String(128), default="")
    avatar: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(16), default="on")
    __table_args__ = (
        UniqueConstraint("provider", "openid", name="uq_mall_user_auth_provider_openid"),
        UniqueConstraint("account_id", "provider", name="uq_mall_user_auth_account_provider"),
    )


class AccountDeletionRequest(Base, TimestampMixin):
    """用户注销申请：每账号一条当前状态，7 天冷静期后由调度任务执行。

    只记录流程状态和最短必要的说明；个人资料清理由既有隐私擦除处理器完成。
    """

    __tablename__ = "account_deletion_request"
    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    reason: Mapped[str] = mapped_column(String(255), default="")
    requested_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)
    scheduled_for: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow, index=True)
    cancelled_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    completed_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
    blocked_reason: Mapped[str] = mapped_column(String(255), default="")
    last_error: Mapped[str] = mapped_column(String(255), default="")


class PrivacyConsentReceipt(Base, TimestampMixin):
    """隐私政策同意回执：记录账号在某次安装上同意的版本与时间，不保存政策正文。"""

    __tablename__ = "privacy_consent_receipt"
    __table_args__ = (
        UniqueConstraint("account_id", "version", "install_id", name="uq_privacy_consent_account_version_install"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("pcs"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    install_id: Mapped[str] = mapped_column(String(128), default="")
    version: Mapped[str] = mapped_column(String(64))
    accepted_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3))
    source: Mapped[str] = mapped_column(String(16), default="mobile")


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
