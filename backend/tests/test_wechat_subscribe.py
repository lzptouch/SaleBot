"""场景化小程序订阅消息测试。"""

from __future__ import annotations

import socket
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import AsyncIterator

import pytest
from sqlalchemy import delete, select

import app.modules.mall.wechat as wechat_module
from app.bootstrap.models import MallNotifyLog, MallUserAuth
from app.modules.mall import settings as mall_settings
from app.modules.mall import wechat
from app.shared.config import settings
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from tests.helpers.mobile_auth import bearer, client, mobile_login, response_data, temp_account


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=0.5):
            return True
    except OSError:
        return False


pytestmark = pytest.mark.skipif(
    not (_port_open(settings.mysql_host, settings.mysql_port) and _port_open(settings.redis_host, settings.redis_port)),
    reason="需要本机 MySQL 与 Redis",
)


@asynccontextmanager
async def wechat_scene_config(templates: dict) -> AsyncIterator[None]:
    original_mock = bool(await mall_settings.get_setting("mnp.mock", False))
    original_templates = await mall_settings.get_setting("mnp.subscribe_templates", {})
    original_legacy = str(await mall_settings.get_setting("mnp.subscribe_template_id", "") or "")
    await mall_settings.save_group_settings(
        "wechat",
        {"mnp.mock": True, "mnp.subscribe_templates": templates},
        actor_id="test-wechat-subscribe",
    )
    try:
        yield
    finally:
        await mall_settings.save_group_settings(
            "wechat",
            {
                "mnp.mock": original_mock,
                "mnp.subscribe_templates": original_templates,
                "mnp.subscribe_template_id": original_legacy,
            },
            actor_id="test-wechat-subscribe",
        )


async def _bind(account_id: str, code: str) -> None:
    async with SessionLocal() as db:
        db.add(MallUserAuth(account_id=account_id, provider="wechat_mini", openid="openid-" + code))
        await db.commit()


@pytest.mark.asyncio
async def test_scene_template_mapping_renders_fields_and_page() -> None:
    templates = {
        "order_shipped": {
            "template_id": "TPL-SHIP",
            "page": "packages/order/detail?order_id={order_id}",
            "fields": {
                "thing1": "{title}",
                "character_string2": "{order_no}",
                "phrase3": "{status}",
            },
        }
    }
    async with temp_account() as user, wechat_scene_config(templates):
        await _bind(user["id"], user["username"])
        sent = await wechat.send_subscribe_message(
            user["id"],
            title="您的订单已经发货，请留意物流信息",
            content="已发货",
            scene="order_shipped",
            params={"order_id": "order-1", "order_no": "SO-2027-000001", "status": "已发货"},
        )
        assert sent["mock"] is True
        assert sent["template_id"] == "TPL-SHIP"
        assert sent["page"] == "packages/order/detail?order_id=order-1"
        assert sent["data"]["thing1"]["value"] == "您的订单已经发货，请留意物流信息"[:20]
        assert sent["data"]["character_string2"]["value"] == "SO-2027-000001"
        assert sent["data"]["phrase3"]["value"] == "已发货"


@pytest.mark.asyncio
async def test_client_can_fetch_scene_templates_for_request_subscribe_message() -> None:
    templates = {"order_shipped": {"template_id": "TPL-SHIP", "page": "packages/order/detail?order_id={order_id}"}}
    async with temp_account() as user, wechat_scene_config(templates), client() as api:
        tokens = response_data(await mobile_login(api, user))
        response = await api.get(
            "/api/v1/miniapp/subscribe/templates",
            headers=bearer(tokens["access_token"]),
        )
        data = response_data(response)
        assert data["items"]["order_shipped"]["template_id"] == "TPL-SHIP"
        assert "{order_id}" in data["items"]["order_shipped"]["page"]


@pytest.mark.asyncio
async def test_production_requires_scene_template_and_forbids_mock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    templates = {"order_shipped": {"template_id": "TPL-SHIP"}}
    async with temp_account() as user, wechat_scene_config(templates):
        await _bind(user["id"], user["username"])
        original_settings = wechat_module.settings
        try:
            # 生产禁止 mock。
            monkeypatch.setattr(wechat_module, "settings", SimpleNamespace(env="prod"))
            with pytest.raises(DomainError) as mock_error:
                await wechat.send_subscribe_message(
                    user["id"], title="发货", content="已发货", scene="order_shipped"
                )
            assert mock_error.value.code == "WECHAT_MINI_MOCK_FORBIDDEN"

            # 生产未配置业务场景模板时，不允许退回通用 thing1/thing2 旧模板。
            await mall_settings.save_group_settings(
                "wechat",
                {"mnp.mock": False, "mnp.subscribe_template_id": "LEGACY", "mnp.subscribe_templates": {}},
                actor_id="test-wechat-subscribe",
            )
            with pytest.raises(DomainError) as template_error:
                await wechat.send_subscribe_message(
                    user["id"], title="发货", content="已发货", scene="order_shipped"
                )
            assert template_error.value.code == "WECHAT_MINI_TEMPLATE_NOT_CONFIGURED"
        finally:
            monkeypatch.setattr(wechat_module, "settings", original_settings)


@pytest.mark.asyncio
async def test_client_authorization_result_is_recorded_without_granting_send_permission() -> None:
    async with temp_account() as user, client() as api:
        tokens = response_data(await mobile_login(api, user))
        response = await api.post(
            "/api/v1/miniapp/subscribe/authorizations",
            headers=bearer(tokens["access_token"]),
            json={"results": {"TPL-SHIP": "accept", "TPL-REFUND": "reject"}},
        )
        data = response_data(response)
        assert data["channel"] == "wechat_auth"
        assert data["status"] == "recorded"
        assert data["payload"]["results"] == {"TPL-SHIP": "accept", "TPL-REFUND": "reject"}
        async with SessionLocal() as db:
            row = await db.scalar(
                select(MallNotifyLog).where(
                    MallNotifyLog.account_id == user["id"],
                    MallNotifyLog.channel == "wechat_auth",
                )
            )
            assert row is not None and row.scene == "wechat_subscribe_authorization"
        invalid = await api.post(
            "/api/v1/miniapp/subscribe/authorizations",
            headers=bearer(tokens["access_token"]),
            json={"results": {"TPL-SHIP": "maybe"}},
        )
        assert invalid.status_code == 422
        async with SessionLocal() as db:
            await db.execute(
                delete(MallNotifyLog).where(
                    MallNotifyLog.account_id == user["id"],
                    MallNotifyLog.channel == "wechat_auth",
                )
            )
            await db.commit()
