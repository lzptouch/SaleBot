"""移动设备注册、通知偏好、推送分发/重试与账号隐私清理。"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.exc import IntegrityError

from app.platform.audit.service import audit
from app.platform.identity.auth import decrypt_text, encrypt_text
from app.platform.identity.mobile_auth import normalize_device_id
from app.platform.push.models import MobileDevice, MobileNotificationPreference, MobilePushDelivery
from app.platform.push.providers import PushEnvelope, PushProviderError, resolve_provider
from app.shared import outbox
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, iso_utc, utcnow
from app.shared.errors import DomainError

logger = logging.getLogger("salebot.mobile.push")

PUSH_EVENT = "mobile.push"
MAX_PUSH_ATTEMPTS = 5
PLATFORMS = {"ios", "android", "web"}
PERMISSIONS = {"granted", "denied", "undetermined", "unsupported"}
PROVIDERS = {"", "expo", "mock"}
PREF_FIELDS = ("message", "order", "after_sale", "system", "marketing")
PREF_DEFAULTS = {
    "message": True,
    "order": True,
    "after_sale": True,
    "system": True,
    "marketing": False,
}


def _preference_dict(row: MobileNotificationPreference | None) -> dict[str, bool]:
    if row is None:
        return dict(PREF_DEFAULTS)
    return {
        "message": bool(row.message_enabled),
        "order": bool(row.order_enabled),
        "after_sale": bool(row.after_sale_enabled),
        "system": bool(row.system_enabled),
        "marketing": bool(row.marketing_enabled),
    }


async def get_preferences(account_id: str) -> dict[str, bool]:
    async with SessionLocal() as db:
        row = await db.get(MobileNotificationPreference, account_id)
    return _preference_dict(row)


async def update_preferences(
    account_id: str,
    payload: dict[str, Any],
    actor_role: str = "user",
) -> dict[str, bool]:
    changes: dict[str, bool] = {}
    for category in PREF_FIELDS:
        if category not in payload:
            continue
        value = payload[category]
        if not isinstance(value, bool):
            raise DomainError("VALIDATION_ERROR", f"{category} 必须是布尔值", 422)
        changes[category] = value
    if not changes:
        return await get_preferences(account_id)
    if changes.get("system") is False:
        raise DomainError("VALIDATION_ERROR", "系统与安全通知不能关闭", 422)

    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MobileNotificationPreference, account_id)
            if row is None:
                row = MobileNotificationPreference(account_id=account_id)
                db.add(row)
            for category, value in changes.items():
                setattr(row, f"{category}_enabled", value)
            if "marketing" in changes:
                row.marketing_consent_at = utcnow() if changes["marketing"] else None
    preferences = await get_preferences(account_id)
    await audit(
        account_id,
        actor_role,
        "mobile.notification_preferences.update",
        "mobile_notification_preference",
        account_id,
        after={"changed": changes, "preferences": preferences},
    )
    return preferences


def device_public(row: MobileDevice) -> dict[str, Any]:
    """设备响应永不下发加密前的推送令牌。"""
    return {
        "id": row.id,
        "install_id": row.install_id,
        "platform": row.platform,
        "app_version": row.app_version,
        "push_provider": row.push_provider,
        "push_permission": row.push_permission,
        "push_enabled": bool(row.push_enabled),
        "push_token_registered": bool(row.push_token),
        "push_error": row.push_error,
        "last_seen_at": iso_utc(row.last_seen_at),
    }


def _permission_value(payload: dict[str, Any], platform: str) -> str:
    raw = payload.get("push_permission")
    value = str(raw).strip().lower() if raw is not None else ("unsupported" if platform == "web" else "undetermined")
    if value not in PERMISSIONS:
        raise DomainError("VALIDATION_ERROR", "push_permission 只能是 granted / denied / undetermined / unsupported", 422)
    return value


def _provider_value(payload: dict[str, Any]) -> str:
    value = str(payload.get("push_provider") or "").strip().lower()
    if value not in PROVIDERS:
        raise DomainError("VALIDATION_ERROR", "暂不支持该推送服务商", 422)
    if value == "mock" and settings.env == "prod" and str(settings.push_provider).lower() != "mock":
        raise DomainError("VALIDATION_ERROR", "生产环境不能注册 mock 推送通道", 422)
    return value


async def register_device(account_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """按 install_id 幂等注册/更新当前设备；同安装切换到新账号时覆盖归属。"""
    raw_install = str(payload.get("install_id") or "").strip()
    try:
        install_id = normalize_device_id(raw_install)
    except DomainError:
        raise DomainError("VALIDATION_ERROR", "install_id 必须为 8–128 位安装标识", 422) from None
    platform = str(payload.get("platform") or "").strip().lower()
    if platform not in PLATFORMS:
        raise DomainError("VALIDATION_ERROR", "platform 只能是 ios / android / web", 422)
    app_version = str(payload.get("app_version") or "")[:32]
    permission = _permission_value(payload, platform)
    provider = _provider_value(payload)
    push_error = str(payload.get("push_error") or "")[:255]
    token_provided = "push_token" in payload
    token_value = str(payload.get("push_token") or "").strip() if token_provided else ""
    if len(token_value) > 512:
        raise DomainError("VALIDATION_ERROR", "push_token 过长", 422)
    enabled_requested = bool(payload.get("push_enabled", False))

    now = utcnow()
    try:
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.scalar(select(MobileDevice).where(MobileDevice.install_id == install_id).with_for_update())
                if row is None:
                    row = MobileDevice(
                        id=gen_id("mdev"),
                        install_id=install_id,
                        account_id=account_id,
                        created_at=now,
                        updated_at=now,
                    )
                    db.add(row)
                row.account_id = account_id
                row.platform = platform
                row.app_version = app_version
                row.push_permission = permission
                row.push_error = push_error
                row.last_seen_at = now
                if "push_provider" in payload:
                    row.push_provider = provider
                if token_provided:
                    row.push_token = encrypt_text(token_value) if token_value else ""
                effective_token = token_value if token_provided else (decrypt_text(row.push_token) if row.push_token else "")
                row.push_enabled = bool(
                    enabled_requested
                    and permission == "granted"
                    and effective_token
                    and row.push_provider in {"expo", "mock"}
                )
                await db.flush()
                data = device_public(row)

    # 极端并发下两个实例同时首次插入同一 install_id：唯一约束失败后重试一次 upsert。
    except IntegrityError:
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.scalar(select(MobileDevice).where(MobileDevice.install_id == install_id).with_for_update())
                if row is None:
                    raise DomainError("MOBILE_DEVICE_REGISTER_FAILED", "设备注册失败，请重试", 409) from None
                row.account_id = account_id
                row.platform = platform
                row.app_version = app_version
                row.push_permission = permission
                row.push_error = push_error
                row.last_seen_at = now
                if "push_provider" in payload:
                    row.push_provider = provider
                if token_provided:
                    row.push_token = encrypt_text(token_value) if token_value else ""
                effective_token = token_value if token_provided else (decrypt_text(row.push_token) if row.push_token else "")
                row.push_enabled = bool(
                    enabled_requested
                    and permission == "granted"
                    and effective_token
                    and row.push_provider in {"expo", "mock"}
                )
                await db.flush()
                data = device_public(row)
    return data


async def unregister_device(account_id: str, device_ref: str, current_install_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.scalar(
            select(MobileDevice).where(
                MobileDevice.account_id == account_id,
                (MobileDevice.id == device_ref) | (MobileDevice.install_id == device_ref),
            )
        )
        if row is None:
            raise DomainError("MOBILE_DEVICE_NOT_FOUND", "当前账号下不存在该设备", 404)
        if current_install_id and row.install_id != current_install_id:
            raise DomainError("MOBILE_DEVICE_MISMATCH", "只能解绑当前登录设备", 403)
        await db.delete(row)
        await db.commit()
    return {"deleted": True}


def _safe_deep_link(value: Any, fallback: str = "/messages") -> str:
    text = str(value or "").strip()
    if text.startswith("/") and not text.startswith("//"):
        return text[:512]
    return fallback


async def _has_push_target(account_id: str, db: Any = None) -> bool:
    """没有已启用设备的账号不生成推送 outbox，避免无效事件和队列噪声。"""
    stmt = (
        select(MobileDevice.id)
        .where(
            MobileDevice.account_id == account_id,
            MobileDevice.push_enabled.is_(True),
            MobileDevice.push_token != "",
        )
        .limit(1)
    )
    if db is not None:
        return (await db.execute(stmt)).first() is not None
    async with SessionLocal() as session:
        return (await session.execute(stmt)).first() is not None


async def enqueue_push(
    *,
    account_id: str,
    category: str,
    title: str,
    body: str,
    deep_link: str,
    dedup_key: str,
    db: Any = None,
) -> bool:
    """写入 outbox；推送只给最小标题/通用正文/站内路由，不写聊天全文。"""
    if not account_id or category not in PREF_FIELDS or not dedup_key:
        return False
    if not await _has_push_target(account_id, db=db):
        return False
    payload = {
        "account_id": account_id,
        "category": category,
        "title": str(title or "SaleBot 通知")[:128],
        "body": str(body or "点击查看详情")[:255],
        "deep_link": _safe_deep_link(deep_link),
        "dedup_key": dedup_key[:191],
    }
    outbox_key = f"mobile-push:{dedup_key}"[:128]
    if db is not None:
        return await outbox.publish_in_session(db, PUSH_EVENT, payload, dedup_key=outbox_key)
    return await outbox.publish_safe(PUSH_EVENT, payload, dedup_key=outbox_key)


async def _mark_device_invalid(device_id: str, error: str) -> None:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MobileDevice, device_id)
            if row is not None:
                row.push_enabled = False
                row.push_error = error[:255]


async def _deliver_to_device(
    device: MobileDevice,
    *,
    account_id: str,
    category: str,
    title: str,
    body: str,
    deep_link: str,
    dedup_key: str,
) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(
                select(MobilePushDelivery)
                .where(MobilePushDelivery.device_id == device.id, MobilePushDelivery.dedup_key == dedup_key)
                .with_for_update()
            )
            if row is not None and row.status == "sent":
                return {"status": "already_sent", "retryable": False}
            if row is not None and row.attempts >= MAX_PUSH_ATTEMPTS:
                return {"status": "exhausted", "retryable": False}
            if row is None:
                row = MobilePushDelivery(
                    id=gen_id("mpush"),
                    account_id=account_id,
                    device_id=device.id,
                    dedup_key=dedup_key,
                )
                db.add(row)
            row.category = category
            row.title = title
            row.body = body
            row.deep_link = deep_link
            row.status = "pending"
            row.attempts = int(row.attempts or 0) + 1
            row.provider = device.push_provider
            row_id = row.id
            attempts = row.attempts

    envelope = PushEnvelope(
        account_id=account_id,
        category=category,
        title=title,
        body=body,
        deep_link=deep_link,
        dedup_key=dedup_key,
    )
    try:
        provider = resolve_provider(device.push_provider)
        token = decrypt_text(device.push_token) if device.push_token else ""
        result = await provider.send(token=token, message=envelope)
    except PushProviderError as exc:
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(MobilePushDelivery, row_id)
                if row is not None:
                    row.status = "failed"
                    row.error = exc.message[:255]
                    row.provider = exc.provider if hasattr(exc, "provider") else row.provider
        if exc.invalid_token:
            await _mark_device_invalid(device.id, "推送令牌已失效，请重新开启通知")
        retry = bool(exc.retryable and attempts < MAX_PUSH_ATTEMPTS)
        return {"status": "failed", "retryable": retry, "error": exc.message}
    except Exception as exc:  # noqa: BLE001 - 未知失败按可重试处理并记录
        logger.exception("push send failed device=%s", device.id)
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(MobilePushDelivery, row_id)
                if row is not None:
                    row.status = "failed"
                    row.error = str(exc)[:255]
        return {"status": "failed", "retryable": attempts < MAX_PUSH_ATTEMPTS, "error": str(exc)}

    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MobilePushDelivery, row_id)
            if row is not None:
                row.status = "sent"
                row.provider_message_id = result.provider_message_id[:128]
                row.sent_at = utcnow()
                row.error = ""
    return {"status": "sent", "retryable": False, "provider_message_id": result.provider_message_id}


async def dispatch_push(
    *,
    account_id: str,
    category: str,
    title: str,
    body: str,
    deep_link: str,
    dedup_key: str,
) -> dict[str, Any]:
    if category not in PREF_FIELDS:
        raise DomainError("VALIDATION_ERROR", "不支持的通知类别", 422)
    preferences = await get_preferences(account_id)
    if not preferences.get(category, False):
        return {"skipped": "preference_disabled", "sent": 0, "failed": 0}
    async with SessionLocal() as db:
        devices = list(
            (
                await db.execute(
                    select(MobileDevice).where(
                        MobileDevice.account_id == account_id,
                        MobileDevice.push_enabled.is_(True),
                        MobileDevice.push_token != "",
                    )
                )
            ).scalars().all()
        )
    if not devices:
        return {"skipped": "no_enabled_device", "sent": 0, "failed": 0}

    summary = {"sent": 0, "failed": 0, "already_sent": 0, "exhausted": 0, "retry": 0}
    safe_link = _safe_deep_link(deep_link)
    for device in devices:
        result = await _deliver_to_device(
            device,
            account_id=account_id,
            category=category,
            title=str(title or "SaleBot 通知")[:128],
            body=str(body or "点击查看详情")[:255],
            deep_link=safe_link,
            dedup_key=dedup_key[:191],
        )
        status = result.get("status") or "failed"
        summary[status] = summary.get(status, 0) + 1
        if result.get("retryable"):
            summary["retry"] += 1
    if summary["retry"]:
        # 让 outbox 保留事件并重试；成功设备会在下一次扫描时被唯一投递记录跳过。
        raise PushProviderError(f"{summary['retry']} 台设备推送失败，等待重试", retryable=True)
    return summary


async def handle_push_event(payload: dict[str, Any]) -> dict[str, Any]:
    return await dispatch_push(
        account_id=str(payload.get("account_id") or ""),
        category=str(payload.get("category") or ""),
        title=str(payload.get("title") or "SaleBot 通知"),
        body=str(payload.get("body") or "点击查看详情"),
        deep_link=str(payload.get("deep_link") or "/messages"),
        dedup_key=str(payload.get("dedup_key") or ""),
    )


async def purge_account_data(account_id: str) -> dict[str, int]:
    async with SessionLocal() as db:
        deliveries = await db.execute(delete(MobilePushDelivery).where(MobilePushDelivery.account_id == account_id))
        devices = await db.execute(delete(MobileDevice).where(MobileDevice.account_id == account_id))
        prefs = await db.execute(delete(MobileNotificationPreference).where(MobileNotificationPreference.account_id == account_id))
        await db.commit()
    return {
        "devices": int(devices.rowcount or 0),
        "push_deliveries": int(deliveries.rowcount or 0),
        "notification_preferences": int(prefs.rowcount or 0),
    }


outbox.register_handler(PUSH_EVENT, handle_push_event)
