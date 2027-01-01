"""用户 App 移动令牌认证集成测试。

用例自造临时账号并在结束时清理，不依赖演示账号的 MFA/会话状态。
"""

from __future__ import annotations

import socket
import uuid
from contextlib import asynccontextmanager
from datetime import timedelta
from typing import Any, AsyncIterator

import httpx
import pyotp
import pytest
import pytest_asyncio
from sqlalchemy import delete, select

from app.bootstrap.models import (
    Account,
    AccountDeletionRequest,
    MobileDevice,
    MobileNotificationPreference,
    MobilePushDelivery,
    MobileRefreshToken,
    Ticket,
)
from app.main import app
from app.modules.mall import settings as mall_settings
from app.platform.identity import lifecycle
from app.platform.identity.auth import encrypt_text, hash_password, revoke_account_sessions
from app.platform.identity.mobile_auth import normalize_device_id
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.outbox import OutboxEvent
from app.shared.redis_client import redis_client

PASSWORD = "Mobile@Test123"


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not (_port_open(settings.mysql_host, settings.mysql_port) and _port_open(settings.redis_host, settings.redis_port)),
    reason="需要本机 MySQL 与 Redis；请先启动 deploy/docker/docker-compose.yml 并执行迁移",
)


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture(autouse=True)
async def _clear_login_rate_windows():
    # 集成测试可反复运行，不受上一轮登录窗口计数影响。
    await redis_client.delete(
        "rate:ip:127.0.0.1:/api/v1/auth/login",
        "rate:ip:127.0.0.1:/api/v1/auth/mobile/login",
        "rate:ip:127.0.0.1:/api/v1/auth/mobile/password/request",
        "rate:ip:127.0.0.1:/api/v1/auth/mobile/password/reset",
    )


@asynccontextmanager
async def _temp_account(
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
            await db.execute(delete(AccountDeletionRequest).where(AccountDeletionRequest.account_id == account_id))
            await db.execute(delete(Account).where(Account.id == account_id))
            await db.commit()


@asynccontextmanager
async def _mock_sms_enabled() -> AsyncIterator[None]:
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


async def _mobile_login(client: httpx.AsyncClient, user: dict[str, Any], **extra: Any) -> httpx.Response:
    payload = {
        "identifier": user["username"],
        "password": user["password"],
        "device_id": user["device_id"],
        **extra,
    }
    return await client.post("/api/v1/auth/mobile/login", json=payload)


def _data(response: httpx.Response) -> dict[str, Any]:
    assert response.status_code == 200, response.text
    return response.json()["data"]


@pytest.mark.asyncio
async def test_mobile_login_uses_bearer_and_web_cookies_keep_csrf():
    async with _temp_account() as user, _client() as client:
        login = await _mobile_login(client, user)
        data = _data(login)
        assert data["token_type"] == "Bearer"
        assert data["access_token"].startswith("mba_")
        assert data["refresh_token"].startswith("mbr_")
        assert data["expires_in"] > 0 and data["refresh_expires_in"] > 0
        assert data["account"]["id"] == user["id"]
        assert data["permissions"]
        assert "set-cookie" not in login.headers
        assert login.headers.get("cache-control") == "no-store"

        me = await client.get("/api/v1/auth/me", headers=_bearer(data["access_token"]))
        assert _data(me)["account"]["id"] == user["id"]

        # 移动 Bearer 写请求不依赖 CSRF token。
        mobile_patch = await client.patch(
            "/api/v1/auth/profile",
            headers=_bearer(data["access_token"]),
            json={"display_name": "移动端已更新"},
        )
        assert _data(mobile_patch)["display_name"] == "移动端已更新"

        # 原 Web Cookie 流程保持：登录给 Cookie，写请求缺 CSRF 仍拒绝。
        web_login = await client.post(
            "/api/v1/auth/login",
            json={"identifier": user["username"], "password": user["password"]},
        )
        assert web_login.status_code == 200, web_login.text
        sid = client.cookies.get("salebot_sid")
        csrf = client.cookies.get("salebot_csrf")
        assert sid and csrf

        no_csrf = await client.patch("/api/v1/auth/profile", json={"display_name": "应被 CSRF 拒绝"})
        assert no_csrf.status_code == 403
        assert no_csrf.json()["code"] == "CSRF_INVALID"

        # 兼容的 Bearer-SID 仍必须带 CSRF，不能被移动凭据分支绕过。
        async with _client() as bare:
            sid_without_csrf = await bare.patch(
                "/api/v1/auth/profile",
                headers=_bearer(sid),
                json={"display_name": "应被 CSRF 拒绝"},
            )
        assert sid_without_csrf.status_code == 403
        assert sid_without_csrf.json()["code"] == "CSRF_INVALID"

        with_csrf = await client.patch(
            "/api/v1/auth/profile",
            headers={"X-CSRF-Token": csrf},
            json={"display_name": "Web 正常更新"},
        )
        assert _data(with_csrf)["display_name"] == "Web 正常更新"


@pytest.mark.asyncio
async def test_refresh_rotates_and_replay_revokes_family():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        initial_access = initial["access_token"]
        initial_refresh = initial["refresh_token"]

        # 数据库中只有键控摘要，没有可直接使用的明文 refresh token。
        async with SessionLocal() as db:
            rows = (
                await db.execute(select(MobileRefreshToken).where(MobileRefreshToken.account_id == user["id"]))
            ).scalars().all()
            assert len(rows) == 1
            assert rows[0].token_hash != initial_refresh
            assert initial_refresh not in rows[0].token_hash
            device_id = rows[0].device_id

        rotated = _data(
            await client.post(
                "/api/v1/auth/mobile/refresh",
                json={"refresh_token": initial_refresh, "device_id": device_id},
            )
        )
        assert rotated["access_token"] != initial_access
        assert rotated["refresh_token"] != initial_refresh

        old_access = await client.get("/api/v1/auth/me", headers=_bearer(initial_access))
        assert old_access.status_code == 401
        new_access = await client.get("/api/v1/auth/me", headers=_bearer(rotated["access_token"]))
        assert _data(new_access)["account"]["id"] == user["id"]

        # 旧 refresh 重放：拒绝并撤销新的 refresh 与 access。
        replay = await client.post(
            "/api/v1/auth/mobile/refresh",
            json={"refresh_token": initial_refresh, "device_id": device_id},
        )
        assert replay.status_code == 401
        assert replay.json()["code"] == "AUTH_REFRESH_REUSED"

        after_replay = await client.get("/api/v1/auth/me", headers=_bearer(rotated["access_token"]))
        assert after_replay.status_code == 401
        new_refresh = await client.post(
            "/api/v1/auth/mobile/refresh",
            json={"refresh_token": rotated["refresh_token"], "device_id": device_id},
        )
        assert new_refresh.status_code == 401


@pytest.mark.asyncio
async def test_refresh_is_bound_to_device():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        other_device = await client.post(
            "/api/v1/auth/mobile/refresh",
            json={"refresh_token": initial["refresh_token"], "device_id": f"other-{uuid.uuid4().hex}"},
        )
        assert other_device.status_code == 401
        assert other_device.json()["code"] == "AUTH_REFRESH_REUSED"
        after = await client.post(
            "/api/v1/auth/mobile/refresh",
            json={"refresh_token": initial["refresh_token"], "device_id": user["device_id"]},
        )
        assert after.status_code == 401


@pytest.mark.asyncio
async def test_mobile_logout_and_revoke_all():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        logout = await client.post("/api/v1/auth/mobile/logout", headers=_bearer(initial["access_token"]))
        assert _data(logout)["logged_out"] is True
        assert (await client.get("/api/v1/auth/me", headers=_bearer(initial["access_token"]))).status_code == 401
        assert (
            await client.post(
                "/api/v1/auth/mobile/refresh",
                json={"refresh_token": initial["refresh_token"], "device_id": user["device_id"]},
            )
        ).status_code == 401

        # 全部退出同时覆盖 Web Cookie 会话。
        web_login = await client.post(
            "/api/v1/auth/login",
            json={"identifier": user["username"], "password": user["password"]},
        )
        assert web_login.status_code == 200
        second = _data(await _mobile_login(client, user))
        revoke_all = await client.post("/api/v1/auth/mobile/revoke-all", headers=_bearer(second["access_token"]))
        assert _data(revoke_all)["revoked"] >= 1
        assert (await client.get("/api/v1/auth/me")).status_code == 401
        assert (await client.get("/api/v1/auth/me", headers=_bearer(second["access_token"]))).status_code == 401


@pytest.mark.asyncio
async def test_password_change_revokes_mobile_tokens():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        changed = await client.post(
            "/api/v1/auth/password",
            headers=_bearer(initial["access_token"]),
            json={"old_password": user["password"], "new_password": "Mobile@Changed456"},
        )
        assert _data(changed)["relogin_required"] is True
        assert (await client.get("/api/v1/auth/me", headers=_bearer(initial["access_token"]))).status_code == 401
        assert (
            await client.post(
                "/api/v1/auth/mobile/refresh",
                json={"refresh_token": initial["refresh_token"], "device_id": user["device_id"]},
            )
        ).status_code == 401


@pytest.mark.asyncio
async def test_non_user_role_cannot_login_to_user_app():
    async with _temp_account(role="agent") as user, _client() as client:
        response = await _mobile_login(client, user)
        assert response.status_code == 403
        assert response.json()["code"] == "MOBILE_USER_ONLY"


@pytest.mark.asyncio
async def test_mobile_login_requires_enrolled_mfa_code():
    async with _temp_account(with_mfa=True) as user, _client() as client:
        missing = await _mobile_login(client, user)
        assert missing.status_code == 401
        assert missing.json()["code"] == "AUTH_MFA_REQUIRED"

        code = pyotp.TOTP(user["mfa_secret"]).now()
        ok = await _mobile_login(client, user, mfa_code=code)
        assert _data(ok)["account"]["id"] == user["id"]


@pytest.mark.asyncio
async def test_mobile_access_can_request_ws_ticket():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        ticket = await client.post("/api/v1/auth/ws-ticket", headers=_bearer(initial["access_token"]))
        data = _data(ticket)
        assert data["ticket"]
    assert data["expires_in"] == 60


@pytest.mark.asyncio
async def test_password_reset_via_bound_phone_is_one_time_and_revokes_sessions():
    phone = f"139{int(uuid.uuid4().hex[:8], 16) % 100000000:08d}"
    async with _mock_sms_enabled(), _temp_account(phone=phone) as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        requested = await client.post(
            "/api/v1/auth/mobile/password/request",
            json={"identifier": user["username"]},
        )
        requested_data = _data(requested)
        code = str(requested_data.get("debug_code") or "")
        assert requested_data["sent"] is True
        assert len(code) == 6
        # 不存在的账号同样返回成功，且不创建验证码（非生产调试码也不会出现）。
        unknown = await client.post(
            "/api/v1/auth/mobile/password/request",
            json={"identifier": f"missing-{uuid.uuid4().hex[:12]}"},
        )
        assert _data(unknown)["sent"] is True
        assert "debug_code" not in _data(unknown)

        wrong_code = "000000" if code != "000000" else "111111"
        wrong = await client.post(
            "/api/v1/auth/mobile/password/reset",
            json={"identifier": user["username"], "code": wrong_code, "new_password": "Mobile@Reset456"},
        )
        assert wrong.status_code == 409
        assert wrong.json()["code"] == "AUTH_PASSWORD_RESET_INVALID"

        reset = await client.post(
            "/api/v1/auth/mobile/password/reset",
            json={"identifier": user["username"], "code": code, "new_password": "Mobile@Reset456"},
        )
        assert _data(reset)["reset"] is True
        assert (await client.get("/api/v1/auth/me", headers=_bearer(initial["access_token"]))).status_code == 401
        assert (
            await client.post(
                "/api/v1/auth/mobile/refresh",
                json={"refresh_token": initial["refresh_token"], "device_id": user["device_id"]},
            )
        ).status_code == 401

        reused = await client.post(
            "/api/v1/auth/mobile/password/reset",
            json={"identifier": user["username"], "code": code, "new_password": "Mobile@Reset789"},
        )
        assert reused.status_code == 409
        assert (
            await client.post(
                "/api/v1/auth/mobile/login",
                json={"identifier": user["username"], "password": PASSWORD, "device_id": user["device_id"]},
            )
        ).status_code == 401
        relogin = await client.post(
            "/api/v1/auth/mobile/login",
            json={"identifier": user["username"], "password": "Mobile@Reset456", "device_id": user["device_id"]},
        )
        assert _data(relogin)["account"]["id"] == user["id"]


@pytest.mark.asyncio
async def test_password_reset_via_bound_email_uses_email_code(monkeypatch):
    email = f"mobile-{uuid.uuid4().hex[:10]}@example.com"
    sent: list[dict[str, str]] = []

    async def fake_send(to_email: str, subject: str, text: str) -> dict[str, Any]:
        # 模拟未配置 SMTP 的邮件通道：只记录联调信息，不声称真实送达。
        sent.append({"to": to_email, "subject": subject, "text": text})
        return {"sent": False, "logged_only": True}

    monkeypatch.setattr("app.modules.service.widget.send_email_outbound", fake_send)
    async with _temp_account(email=email) as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        requested = await client.post(
            "/api/v1/auth/mobile/password/request",
            json={"identifier": email},
        )
        requested_data = _data(requested)
        code = str(requested_data.get("debug_code") or "")
        assert requested_data["sent"] is True
        assert requested_data["provider"] == "mock"
        assert len(code) == 6
        assert sent and sent[0]["to"] == email and code in sent[0]["text"]

        wrong_code = "000000" if code != "000000" else "111111"
        wrong = await client.post(
            "/api/v1/auth/mobile/password/reset",
            json={"identifier": email, "code": wrong_code, "new_password": "Mobile@Reset456"},
        )
        assert wrong.status_code == 409
        assert wrong.json()["code"] == "AUTH_PASSWORD_RESET_INVALID"

        reset = await client.post(
            "/api/v1/auth/mobile/password/reset",
            json={"identifier": email, "code": code, "new_password": "Mobile@Reset456"},
        )
        assert _data(reset)["reset"] is True
        assert (await client.get("/api/v1/auth/me", headers=_bearer(initial["access_token"]))).status_code == 401

        reused = await client.post(
            "/api/v1/auth/mobile/password/reset",
            json={"identifier": email, "code": code, "new_password": "Mobile@Reset789"},
        )
        assert reused.status_code == 409
        relogin = await client.post(
            "/api/v1/auth/mobile/login",
            json={"identifier": email, "password": "Mobile@Reset456", "device_id": user["device_id"]},
        )
        assert _data(relogin)["account"]["id"] == user["id"]


@pytest.mark.asyncio
async def test_account_deletion_blocks_open_ticket_and_reports_blocker():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        ticket_id = gen_id("tk")
        async with SessionLocal() as db:
            db.add(Ticket(id=ticket_id, account_id=user["id"], title="注销阻断测试", content="未关闭工单", status="open"))
            await db.commit()
        try:
            status = await client.get("/api/v1/auth/account/deletion", headers=_bearer(initial["access_token"]))
            status_data = _data(status)
            assert status_data["status"] == "none"
            assert status_data["can_request"] is False
            assert [item["code"] for item in status_data["blockers"]] == ["open_tickets"]

            blocked = await client.post(
                "/api/v1/auth/account/deletion",
                headers=_bearer(initial["access_token"]),
                json={"password": PASSWORD, "reason": "测试阻断"},
            )
            assert blocked.status_code == 409
            assert blocked.json()["code"] == "ACCOUNT_DELETION_BLOCKED"
            assert blocked.json()["data"]["blockers"][0]["code"] == "open_tickets"
        finally:
            async with SessionLocal() as db:
                await db.execute(delete(Ticket).where(Ticket.id == ticket_id))
                await db.commit()


@pytest.mark.asyncio
async def test_account_deletion_request_is_cancellable_and_due_job_erases_account():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        headers = _bearer(initial["access_token"])
        before = _data(await client.get("/api/v1/auth/account/deletion", headers=headers))
        assert before["status"] == "none" and before["can_request"] is True

        wrong = await client.post(
            "/api/v1/auth/account/deletion",
            headers=headers,
            json={"password": "Wrong@Password123"},
        )
        assert wrong.status_code == 401

        requested = _data(
            await client.post(
                "/api/v1/auth/account/deletion",
                headers=headers,
                json={"password": PASSWORD, "reason": "移动端验收注销"},
            )
        )
        assert requested["status"] == "pending"
        assert requested["scheduled_for"] and requested["requested_at"]
        duplicate = _data(
            await client.post(
                "/api/v1/auth/account/deletion",
                headers=headers,
                json={"password": PASSWORD, "reason": "重复提交"},
            )
        )
        assert duplicate["scheduled_for"] == requested["scheduled_for"]

        cancelled = _data(await client.post("/api/v1/auth/account/deletion/cancel", headers=headers))
        assert cancelled["status"] == "cancelled"
        again = _data(
            await client.post(
                "/api/v1/auth/account/deletion",
                headers=headers,
                json={"password": PASSWORD, "reason": "再次申请"},
            )
        )
        assert again["status"] == "pending"

        async with SessionLocal() as db:
            row = await db.get(AccountDeletionRequest, user["id"])
            assert row is not None
            row.scheduled_for = utcnow() - timedelta(seconds=1)
            await db.commit()

        from app.bootstrap.purge import register_default_purge_handlers

        register_default_purge_handlers()
        result = await lifecycle.execute_due_deletions(limit=20, account_id=user["id"])
        assert result == {"due": 1, "deleted": 1, "blocked": 0, "failed": 0}
        assert (await client.get("/api/v1/auth/account/deletion", headers=headers)).status_code == 401

        async with SessionLocal() as db:
            account = await db.get(Account, user["id"])
            row = await db.get(AccountDeletionRequest, user["id"])
        assert account is not None and account.status == 0
        assert account.username.startswith("erased_")
        assert account.email is None and account.phone is None
        assert row is not None and row.status == "completed" and row.completed_at is not None


@pytest.mark.asyncio
async def test_device_id_validation():
    with pytest.raises(DomainError) as exc:
        normalize_device_id("short")
    assert exc.value.code == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_mobile_device_registration_is_bound_to_current_install_and_hides_token():
    async with _temp_account() as user, _client() as client:
        initial = _data(await _mobile_login(client, user))
        headers = _bearer(initial["access_token"])
        wrong_device = await client.post(
            "/api/v1/mobile/devices",
            headers=headers,
            json={"install_id": f"other-{uuid.uuid4().hex[:12]}", "platform": "ios", "app_version": "0.1.0"},
        )
        assert wrong_device.status_code == 403
        assert wrong_device.json()["code"] == "MOBILE_DEVICE_MISMATCH"

        raw_token = f"mock-token-{uuid.uuid4().hex}"
        registered = await client.post(
            "/api/v1/mobile/devices",
            headers=headers,
            json={
                "install_id": user["device_id"],
                "platform": "ios",
                "app_version": "0.1.0",
                "push_provider": "mock",
                "push_token": raw_token,
                "push_permission": "granted",
                "push_enabled": True,
            },
        )
        device = _data(registered)
        assert device["push_enabled"] is True
        assert device["push_token_registered"] is True
        assert "push_token" not in device and raw_token not in registered.text

        async with SessionLocal() as db:
            row = await db.scalar(select(MobileDevice).where(MobileDevice.install_id == user["device_id"]))
        assert row is not None and row.account_id == user["id"]
        assert row.push_token and row.push_token != raw_token and raw_token not in row.push_token
        assert row.push_permission == "granted"

        defaults = _data(await client.get("/api/v1/mobile/notification-preferences", headers=headers))
        assert defaults == {"message": True, "order": True, "after_sale": True, "system": True, "marketing": False}
        updated = _data(
            await client.patch(
                "/api/v1/mobile/notification-preferences",
                headers=headers,
                json={"marketing": True, "message": False},
            )
        )
        assert updated["marketing"] is True and updated["message"] is False
        assert updated["order"] is True
        invalid = await client.patch(
            "/api/v1/mobile/notification-preferences",
            headers=headers,
            json={"marketing": "yes"},
        )
        assert invalid.status_code == 422

        removed = await client.delete(
            f"/api/v1/mobile/devices/{user['device_id']}",
            headers=headers,
        )
        assert _data(removed)["deleted"] is True
        async with SessionLocal() as db:
            row = await db.scalar(select(MobileDevice).where(MobileDevice.install_id == user["device_id"]))
        assert row is None
