"""阶段 1 解耦守卫测试：共享序列化、调度器注册表、隐私擦除注册表与销售转人工契约。"""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.bootstrap.jobs import register_default_jobs
from app.modules.sales import service as sales
from app.modules.service import handoff, service
from app.shared import privacy, scheduler
from app.shared.serialization import json_value, model_dict


def test_shared_serialization_handles_datetime_dict_and_orm() -> None:
    now = datetime(2026, 12, 14, 8, 0, tzinfo=UTC)
    obj = SimpleNamespace(_sa_instance_state=object(), name="测试", created_at=now, tags=["a", "b"])
    data = model_dict(obj)
    assert "_sa_instance_state" not in data
    assert data["created_at"] == "2026-12-14T08:00:00+00:00"
    assert json_value({"ts": now, "items": [now]})["items"][0] == "2026-12-14T08:00:00+00:00"
    # 兼容别名：历史调用方仍可从 sales / service 访问同一实现
    assert sales.json_value is json_value and sales.model_dict is model_dict
    assert service.model_dict is model_dict


@pytest.mark.asyncio
async def test_scheduler_registry_runs_registered_jobs_and_isolates_errors() -> None:
    scheduler.clear_jobs()
    calls: list[str] = []

    async def ok_job() -> dict[str, int]:
        calls.append("ok")
        return {"count": 1}

    async def bad_job() -> dict[str, int]:
        raise RuntimeError("boom")

    scheduler.register_job("ok", ok_job)
    scheduler.register_job("bad", bad_job)
    result = await scheduler.run_once()
    assert calls == ["ok"]
    assert result["ok"] == {"count": 1}
    assert result["bad"] == {"error": "boom"}
    scheduler.clear_jobs()


def test_default_jobs_registration_is_idempotent_and_ordered() -> None:
    scheduler.clear_jobs()
    register_default_jobs()
    register_default_jobs()
    assert scheduler.registered_jobs() == [
        "handoff",
        "pool_sweep",
        "pool_reclaim",
        "pool_reconcile",
        "pool_dispatch",
        "sales_delivery",
        "sla",
        "candidate",
        "offline",
        "replay",
        "mall_order_expire",
        "mall_payment_reconcile",
        "mall_marketing_expire",
        "mall_distribution_jobs",
        "mall_fulfillment_jobs",
        "mall_cart_remind",
        "mall_repurchase_remind",
        "hot_product_daily",
        "outbox_consumer",
        "account_deletion",
    ]
    scheduler.clear_jobs()


@pytest.mark.asyncio
async def test_privacy_purge_registry_dispatches_to_domain_handlers() -> None:
    privacy.clear_purge_handlers()
    purge_a = AsyncMock(return_value={"deleted": 2})
    purge_b = AsyncMock(return_value={"deleted": 3})
    privacy.register_purge_handler("a", purge_a)
    privacy.register_purge_handler("b", purge_b)
    report = await privacy.run_purge_handlers("acc_1")
    assert report == {"a": {"deleted": 2}, "b": {"deleted": 3}}
    purge_a.assert_awaited_once_with("acc_1")
    purge_b.assert_awaited_once_with("acc_1")
    privacy.clear_purge_handlers()


@pytest.mark.asyncio
async def test_sales_handoff_uses_public_handoff_contract(monkeypatch: pytest.MonkeyPatch) -> None:
    task = SimpleNamespace(id="ht_1", status="queued")
    create_mock = AsyncMock(return_value=task)
    assign_mock = AsyncMock(return_value=task)
    record_mock = AsyncMock()
    send_mock = AsyncMock()
    monkeypatch.setattr(handoff, "create_handoff_task", create_mock)
    monkeypatch.setattr(handoff, "assign_next", assign_mock)
    monkeypatch.setattr(sales.memory, "record_event", record_mock)
    monkeypatch.setattr(sales.manager, "send_role", send_mock)

    account = SimpleNamespace(id="acc_sales", primary_role="user")
    result = await sales.create_sales_handoff(account, "customer:acc_sales", "user_request")

    create_mock.assert_awaited_once_with("sales", "customer:acc_sales", account, "user_request")
    assign_mock.assert_awaited_once_with("ht_1")
    assert result["id"] == "ht_1"
    assert result["status"] == "queued"
