"""微信小程序快捷登录、绑定与 MFA 集成测试。

测试使用真实 MySQL/Redis，但微信 code→openid 通过非生产 mock 开关完成；
不会请求微信公网接口。每个用例清理自己的临时账号与绑定。
"""

from __future__ import annotations

import socket
from contextlib import asynccontextmanager
from typing import AsyncIterator

import pyotp
import pytest

from app.modules.mall import settings as mall_settings
from app.shared.config import settings
from tests.helpers.mobile_auth import bearer, client, response_data, temp_account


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


@asynccontextmanager
async def mock_wechat_mini() -> AsyncIterator[None]:
    original = bool(await mall_settings.get_setting("mnp.mock", False))
    await mall_settings.save_group_settings("wechat", {"mnp.mock": True}, actor_id="test-wechat-mini")
    try:
        yield
    finally:
        await mall_settings.save_group_settings("wechat", {"mnp.mock": original}, actor_id="test-wechat-mini")


@pytest.mark.asyncio
async def test_unbound_user_must_bind_existing_account_and_can_reuse_wechat():
    async with mock_wechat_mini(), temp_account() as user, client() as api:
        code = f"wx-mini-{user['username']}"
        device_id = user["device_id"]
        first = await api.post(
            "/api/v1/auth/wechat/mini/login",
            json={"code": code, "device_id": device_id},
        )
        data = response_data(first)
        assert data["status"] == "needs_binding"
        assert data["binding_required"] is True
        assert data["bind_token"]
        assert "access_token" not in data and "refresh_token" not in data
        assert "openid" not in data and "session_key" not in data
        assert first.headers.get("cache-control") == "no-store"

        # 绑定必须重新验证凭证；错误密码不能绑定。
        wrong = await api.post(
            "/api/v1/auth/wechat/mini/bind",
            json={
                "bind_token": data["bind_token"],
                "identifier": user["username"],
                "password": "Wrong@Password123",
                "device_id": device_id,
            },
        )
        assert wrong.status_code == 401
        assert wrong.json()["code"] == "AUTH_INVALID_CREDENTIALS"

        # 失败后票据已消费，重新获取后使用正确凭证绑定。
        retry = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        bound = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/bind",
                json={
                    "bind_token": retry["bind_token"],
                    "identifier": user["username"],
                    "password": user["password"],
                    "device_id": device_id,
                },
            )
        )
        assert bound["status"] == "ok"
        assert bound["access_token"].startswith("mba_")
        assert bound["refresh_token"].startswith("mbr_")
        me = await api.get("/api/v1/auth/me", headers=bearer(bound["access_token"]))
        assert response_data(me)["account"]["id"] == user["id"]

        # 再次使用同一微信 code：直接签发会话，不返回绑定票据。
        again = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        assert again["status"] == "ok"
        assert again["access_token"].startswith("mba_")
        assert "bind_token" not in again

        # 另一个未绑定微信不会自动创建账号。
        other = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": f"{code}-other", "device_id": device_id},
            )
        )
        assert other["status"] == "needs_binding"

        binding = response_data(
            await api.get("/api/v1/auth/wechat/mini/binding", headers=bearer(bound["access_token"]))
        )
        assert binding["binding"]["provider"] == "wechat_mini"
        assert "****" in binding["binding"]["openid"]

        # 解绑必须重新验证密码；解绑后快捷登录回到待绑定。
        denied = await api.post(
            "/api/v1/auth/wechat/mini/unbind",
            headers=bearer(bound["access_token"]),
            json={"password": "Wrong@Password123"},
        )
        assert denied.status_code == 401
        unbound = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/unbind",
                headers=bearer(bound["access_token"]),
                json={"password": user["password"]},
            )
        )
        assert unbound["unbound"] is True
        after = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        assert after["status"] == "needs_binding"


@pytest.mark.asyncio
async def test_mfa_is_required_for_binding_and_quick_login():
    async with mock_wechat_mini(), temp_account(with_mfa=True) as user, client() as api:
        code = f"wx-mfa-{user['username']}"
        device_id = user["device_id"]
        first = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        no_mfa = await api.post(
            "/api/v1/auth/wechat/mini/bind",
            json={
                "bind_token": first["bind_token"],
                "identifier": user["username"],
                "password": user["password"],
                "device_id": device_id,
            },
        )
        assert no_mfa.status_code == 401
        assert no_mfa.json()["code"] == "AUTH_MFA_REQUIRED"

        retry = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        bound = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/bind",
                json={
                    "bind_token": retry["bind_token"],
                    "identifier": user["username"],
                    "password": user["password"],
                    "mfa_code": pyotp.TOTP(user["mfa_secret"]).now(),
                    "device_id": device_id,
                },
            )
        )
        assert bound["status"] == "ok"

        # 已绑定的微信用户再次快捷登录时，若账号启用了 MFA，仍必须通过 MFA。
        challenge = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        assert challenge["status"] == "mfa_required"
        assert challenge["mfa_required"] is True
        assert "access_token" not in challenge
        bad = await api.post(
            "/api/v1/auth/wechat/mini/mfa",
            json={"mfa_token": challenge["mfa_token"], "mfa_code": "000000", "device_id": device_id},
        )
        assert bad.status_code == 401
        # MFA 票据已被消费；重新发起挑战后完成验证。
        challenge2 = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": device_id},
            )
        )
        verified = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/mfa",
                json={
                    "mfa_token": challenge2["mfa_token"],
                    "mfa_code": pyotp.TOTP(user["mfa_secret"]).now(),
                    "device_id": device_id,
                },
            )
        )
        assert verified["status"] == "ok"
        assert verified["access_token"].startswith("mba_")


@pytest.mark.asyncio
async def test_wechat_binding_is_not_shared_between_accounts():
    """同一微信身份不能通过绑定票据落到第二个账号。"""
    async with mock_wechat_mini(), temp_account() as first, temp_account() as second, client() as api:
        code = f"wx-conflict-{first['username']}"
        bind_token = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/login",
                json={"code": code, "device_id": first["device_id"]},
            )
        )["bind_token"]
        ok = response_data(
            await api.post(
                "/api/v1/auth/wechat/mini/bind",
                json={
                    "bind_token": bind_token,
                    "identifier": first["username"],
                    "password": first["password"],
                    "device_id": first["device_id"],
                },
            )
        )
        assert ok["status"] == "ok"

        # 第二个账号对一个新 code 取得绑定票据；先通过测试内部票据构造同一 openid
        # 的绑定意图，模拟微信侧同一身份重放绑定。
        from app.platform.identity import wechat_mini

        token = await wechat_mini._issue_ticket(
            wechat_mini.BIND_PREFIX,
            {"openid": f"mock_{__import__('hashlib').sha1(code.encode()).hexdigest()[:24]}", "device_id": second["device_id"]},
        )
        conflict = await api.post(
            "/api/v1/auth/wechat/mini/bind",
            json={
                "bind_token": token,
                "identifier": second["username"],
                "password": second["password"],
                "device_id": second["device_id"],
            },
        )
        assert conflict.status_code == 409
        assert conflict.json()["code"] == "WECHAT_MINI_ALREADY_BOUND"
