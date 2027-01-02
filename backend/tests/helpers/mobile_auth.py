"""移动认证集成测试共用夹具：临时账号、ASGI 客户端、登录与短信配置上下文。"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

import httpx
import pyotp
from sqlalchemy import delete, select

from app.bootstrap.models import (
    Account,
    AccountDeletionRequest,
    MallUserAuth,
    MobileDevice,
    MobileNotificationPreference,
    MobilePushDelivery,
    MobileRefreshToken,
)
from app.main import app
from app.modules.mall import settings as mall_settings
from app.platform.identity.auth import encrypt_text, hash_password, revoke_account_sessions
from app.platform.identity.models import PrivacyConsentReceipt
from app.shared.db import SessionLocal, gen_id
from app.shared.outbox import OutboxEvent

PASSWORD = "Mobile@Test123"


def client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@asynccontextmanager
async def temp_account(
    *,
    role: str = "user",
    with_mfa: bool = False,
    phone: str | None = None,
    email: str | None = None,
) -> AsyncIterator[dict[str, Any]]:
    account_id = gen_id("acc")
    username = f"mobiletest_{uuid.uuid4().hex[:12]}"
    device_id = f"device-{uuid.uuid4().hex}"
    secret = pyotp.random_base32() if with_mfa else ""
    async with SessionLocal() as db:
        db.add(
            Account(
                id=account_id,
                username=username,
                display_name=f"移动端测试 {username[-4:]}",
                email=email,
                phone=phone,
                password_hash=hash_password(PASSWORD),
                roles=[role],
                primary_role=role,
                mfa_secret=encrypt_text(secret) if secret else "",
                mfa_enabled=with_mfa,
            )
        )
        await db.commit()
    try:
        yield {
            "id": account_id,
            "username": username,
            "password": PASSWORD,
            "device_id": device_id,
            "mfa_secret": secret,
        }
    finally:
        await revoke_account_sessions(account_id)
        async with SessionLocal() as db:
            forwarded = (
                await db.execute(
                    select(OutboxEvent).where(
                        OutboxEvent.event_type == "audit.forward",
                        OutboxEvent.status == "pending",
                    )
                )
            ).scalars().all()
            for event in forwarded:
                payload = event.payload or {}
                if payload.get("actor_id") == account_id or payload.get("resource_id") == account_id:
                    await db.delete(event)
            await db.execute(delete(MobilePushDelivery).where(MobilePushDelivery.account_id == account_id))
            await db.execute(delete(MobileDevice).where(MobileDevice.account_id == account_id))
            await db.execute(delete(MobileNotificationPreference).where(MobileNotificationPreference.account_id == account_id))
            await db.execute(delete(MobileRefreshToken).where(MobileRefreshToken.account_id == account_id))
            await db.execute(delete(PrivacyConsentReceipt).where(PrivacyConsentReceipt.account_id == account_id))
            await db.execute(delete(MallUserAuth).where(MallUserAuth.account_id == account_id))
            await db.execute(delete(AccountDeletionRequest).where(AccountDeletionRequest.account_id == account_id))
            await db.execute(delete(Account).where(Account.id == account_id))
            await db.commit()


@asynccontextmanager
async def mock_sms_enabled() -> AsyncIterator[None]:
    """测试期间开启 mock 短信并恢复后台原配置（不读写敏感字段）。"""
    original = await mall_settings.get_group_settings("sms")
    restore = {item["key"]: item["value"] for item in original["items"] if not item["sensitive"]}
    await mall_settings.save_group_settings(
        "sms",
        {
            **restore,
            "sms.enabled": True,
            "sms.provider": "mock",
            "sms.rate_limit_seconds": 10,
            "sms.daily_limit": 100,
        },
        actor_id="test-mobile-reset",
    )
    try:
        yield
    finally:
        await mall_settings.save_group_settings("sms", restore, actor_id="test-mobile-reset")


async def mobile_login(client: httpx.AsyncClient, user: dict[str, Any], **extra: Any) -> httpx.Response:
    payload = {
        "identifier": user["username"],
        "password": user["password"],
        "device_id": user["device_id"],
        **extra,
    }
    return await client.post("/api/v1/auth/mobile/login", json=payload)


def response_data(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()["data"]
