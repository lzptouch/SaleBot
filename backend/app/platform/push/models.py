"""移动推送设备、通知偏好与投递记录。"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, String, UniqueConstraint
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column

from app.shared.db import Base, TimestampMixin, gen_id, utcnow


class MobileDevice(Base, TimestampMixin):
    """一台安装的设备；install_id 全局唯一，登录切换时转到新账号。"""

    __tablename__ = "mobile_device"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mdev"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    install_id: Mapped[str] = mapped_column(String(128), unique=True)
    platform: Mapped[str] = mapped_column(String(16), default="")
    app_version: Mapped[str] = mapped_column(String(32), default="")
    push_provider: Mapped[str] = mapped_column(String(16), default="")
    # 推送令牌是投递地址，按现有字段加密方案存储，不返回给客户端。
    push_token: Mapped[str] = mapped_column(String(1024), default="")
    push_permission: Mapped[str] = mapped_column(String(16), default="undetermined")
    push_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    push_error: Mapped[str] = mapped_column(String(255), default="")
    last_seen_at: Mapped[datetime] = mapped_column(DATETIME(fsp=3), default=utcnow)


class MobileNotificationPreference(Base, TimestampMixin):
    """账号级通知类别开关；营销推送默认关闭并记录同意时间。"""

    __tablename__ = "mobile_notification_preference"
    account_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    message_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    order_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    after_sale_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    system_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    marketing_enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    marketing_consent_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)


class MobilePushDelivery(Base, TimestampMixin):
    """设备级投递记录：设备 + 业务去重键唯一，失败可由 outbox 重试。"""

    __tablename__ = "mobile_push_delivery"
    __table_args__ = (UniqueConstraint("device_id", "dedup_key", name="uq_mobile_push_delivery_device_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: gen_id("mpush"))
    account_id: Mapped[str] = mapped_column(String(64), index=True)
    device_id: Mapped[str] = mapped_column(String(64), index=True)
    dedup_key: Mapped[str] = mapped_column(String(191))
    category: Mapped[str] = mapped_column(String(16), default="")
    title: Mapped[str] = mapped_column(String(128), default="")
    body: Mapped[str] = mapped_column(String(255), default="")
    deep_link: Mapped[str] = mapped_column(String(512), default="")
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)
    provider: Mapped[str] = mapped_column(String(16), default="")
    provider_message_id: Mapped[str] = mapped_column(String(128), default="")
    attempts: Mapped[int] = mapped_column(default=0)
    error: Mapped[str] = mapped_column(String(255), default="")
    sent_at: Mapped[datetime | None] = mapped_column(DATETIME(fsp=3), default=None)
