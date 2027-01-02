"""小程序真实发货信息同步测试：协议字段、支付流水关联与失败关闭。"""

from __future__ import annotations

import json
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, AsyncIterator

import httpx
import pytest
from sqlalchemy import delete

from app.bootstrap.models import MallUserAuth, Order, OrderItem, Payment
from app.modules.mall import wechat, wechat_shipping
from app.modules.mall.models import MallDelivery, MallNotifyLog
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import cleanup, make_account, make_product, tag
from tests.helpers.wechat_config import wechat_settings


@asynccontextmanager
async def shipping_case(
    *,
    status: str = "shipped",
    provider_txn_id: str = "4200000000000000000000000001",
    openid: str = "openid-ship",
    logistics_no: str = "SF123456789",
    tracking_no: str = "SF123456789",
    company_code: str = "SF",
    with_delivery: bool = True,
    with_payment: bool = True,
    raw_payload: dict[str, Any] | None = None,
) -> AsyncIterator[dict[str, Any]]:
    account = await make_account("wxship", "ship")
    product_id, sku_id = await make_product("发货测试商品", delivery_type="express")
    order_id = gen_id("ord")
    order_no = f"SO-{tag('SHP')}"
    async with SessionLocal() as db:
        async with db.begin():
            db.add(
                Order(
                    id=order_id,
                    order_no=order_no,
                    account_id=account.id,
                    status=status,
                    total_amount=Decimal("66.00"),
                    pay_amount=Decimal("66.00"),
                    logistics_no=logistics_no,
                    shipped_at=utcnow() if status in {"shipped", "completed"} else None,
                    pay_method="wechat_pay",
                )
            )
            await db.flush()
            db.add(
                OrderItem(
                    id=gen_id("oi"),
                    order_id=order_id,
                    product_id=product_id,
                    sku_id=sku_id,
                    title="发货测试商品",
                    price=Decimal("66.00"),
                    quantity=1,
                    subtotal=Decimal("66.00"),
                )
            )
            if with_payment:
                db.add(
                    Payment(
                        payment_no=f"PAY-{gen_id('')}",
                        order_id=order_id,
                        order_no=order_no,
                        account_id=account.id,
                        amount=Decimal("66.00"),
                        method="wechat_pay",
                        channel="wechat_pay",
                        status="success",
                        provider_txn_id=provider_txn_id,
                        raw_payload=raw_payload if raw_payload is not None else {"channel": "wechat_pay"},
                    )
                )
            if with_delivery:
                db.add(
                    MallDelivery(
                        order_id=order_id,
                        company_code=company_code,
                        company_name="顺丰速运",
                        tracking_no=tracking_no,
                        status="shipped",
                        shipped_at=utcnow(),
                    )
                )
            if openid:
                db.add(
                    MallUserAuth(
                        account_id=account.id,
                        provider="wechat_mini",
                        openid=openid,
                        status="on",
                    )
                )
            await db.flush()
    try:
        yield {"account_id": account.id, "order_id": order_id, "order_no": order_no}
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(delete(MallDelivery).where(MallDelivery.order_id == order_id))
                await db.execute(delete(MallNotifyLog).where(MallNotifyLog.account_id == account.id))
                await db.execute(delete(MallUserAuth).where(MallUserAuth.account_id == account.id))
        await cleanup(account.id, product_ids=[product_id])


def _http_factory(handler):
    real_client = httpx.AsyncClient

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs.pop("timeout", None)
        return real_client(transport=httpx.MockTransport(handler))

    return factory


async def _load_order(order_id: str) -> Order:
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        assert order is not None
        return order


def _shipping_features() -> dict[str, Any]:
    return {"mall.features.wechat_ship_sync": True}


def _real_config() -> dict[str, Any]:
    return {
        "mnp.mock": False,
        "mnp.appid": "wx-ship-appid",
        "mnp.secret": "wx-ship-secret",
        "mnp.ship_sync_enabled": True,
    }


@pytest.mark.asyncio
async def test_real_shipping_sync_uses_transaction_id_and_logistics(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["token"] = request.url.params.get("access_token")
        seen["payload"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"errcode": 0, "errmsg": "ok"})

    async def fake_token(_cfg: dict[str, Any]) -> str:
        return "ship-access-token"

    monkeypatch.setattr(wechat, "_access_token", fake_token)
    monkeypatch.setattr(httpx, "AsyncClient", _http_factory(handler))
    async with shipping_case() as case, wechat_settings(wechat=_real_config(), features=_shipping_features()):
        order = await _load_order(case["order_id"])
        result = await wechat.sync_shipping_info(order)

    assert result["mock"] is False
    assert result["errcode"] == 0
    assert result["transaction_id"] == "4200000000000000000000000001"
    assert result["tracking_no"] == "SF123456789"
    assert seen["path"] == "/wxa/sec/order/upload_shipping_info"
    assert seen["token"] == "ship-access-token"
    payload = seen["payload"]
    assert payload["order_key"] == {
        "order_number_type": 2,
        "transaction_id": "4200000000000000000000000001",
    }
    assert payload["logistics_type"] == 1
    assert payload["delivery_mode"] == 1
    assert payload["shipping_list"] == [
        {
            "tracking_no": "SF123456789",
            "express_company": "SF",
            "item_desc": "发货测试商品",
        }
    ]
    assert payload["payer"] == {"openid": "openid-ship"}
    assert payload["upload_time"].endswith("+08:00")


@pytest.mark.asyncio
async def test_shipping_api_error_is_not_reported_as_success(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"errcode": 40001, "errmsg": "invalid credential"})

    async def fake_token(_cfg: dict[str, Any]) -> str:
        return "ship-access-token"

    monkeypatch.setattr(wechat, "_access_token", fake_token)
    monkeypatch.setattr(httpx, "AsyncClient", _http_factory(handler))
    async with shipping_case() as case, wechat_settings(wechat=_real_config(), features=_shipping_features()):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
    assert exc.value.code == "WECHAT_SHIP_SYNC_FAILED"


@pytest.mark.asyncio
async def test_shipping_missing_config_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    called = False

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json={"errcode": 0})

    monkeypatch.setattr(httpx, "AsyncClient", _http_factory(handler))
    async with shipping_case() as case, wechat_settings(
        wechat={**_real_config(), "mnp.appid": "", "mnp.secret": ""},
        features=_shipping_features(),
    ):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
    assert exc.value.code == "WECHAT_MINI_NOT_CONFIGURED"
    assert called is False


@pytest.mark.asyncio
async def test_shipping_missing_transaction_id_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("缺少 transaction_id 时不应请求微信")

    monkeypatch.setattr(httpx, "AsyncClient", _http_factory(handler))
    async with shipping_case(provider_txn_id="") as case, wechat_settings(
        wechat=_real_config(), features=_shipping_features()
    ):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
    assert exc.value.code == "WECHAT_SHIP_TRANSACTION_MISSING"


@pytest.mark.asyncio
async def test_shipping_prepay_id_cannot_replace_transaction_id(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_token(_cfg: dict[str, Any]) -> str:
        return "ship-access-token"

    monkeypatch.setattr(wechat, "_access_token", fake_token)
    async with shipping_case(
        provider_txn_id="wx-prepay-1",
        raw_payload={"prepay_id": "wx-prepay-1"},
    ) as case, wechat_settings(wechat=_real_config(), features=_shipping_features()):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
    assert exc.value.code == "WECHAT_SHIP_TRANSACTION_INVALID"


@pytest.mark.asyncio
async def test_shipping_missing_logistics_and_openid_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    async with shipping_case(openid="") as case, wechat_settings(
        wechat=_real_config(), features=_shipping_features()
    ):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
        assert exc.value.code == "WECHAT_MINI_NOT_BOUND"

    async with shipping_case(logistics_no="", with_delivery=False) as case, wechat_settings(
        wechat=_real_config(), features=_shipping_features()
    ):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
        assert exc.value.code == "WECHAT_SHIP_LOGISTICS_MISSING"


@pytest.mark.asyncio
async def test_shipping_requires_shipped_order(monkeypatch: pytest.MonkeyPatch) -> None:
    async with shipping_case(status="paid") as case, wechat_settings(
        wechat=_real_config(), features=_shipping_features()
    ):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
    assert exc.value.code == "WECHAT_SHIP_ORDER_NOT_SHIPPED"


@pytest.mark.asyncio
async def test_production_forbids_mock_shipping(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(wechat, "settings", SimpleNamespace(env="prod"))
    async with shipping_case() as case, wechat_settings(
        wechat={**_real_config(), "mnp.mock": True},
        features=_shipping_features(),
    ):
        order = await _load_order(case["order_id"])
        with pytest.raises(DomainError) as exc:
            await wechat.sync_shipping_info(order)
    assert exc.value.code == "WECHAT_MINI_MOCK_FORBIDDEN"


@pytest.mark.asyncio
async def test_mock_shipping_only_works_outside_production() -> None:
    async with shipping_case() as case, wechat_settings(
        wechat={**_real_config(), "mnp.mock": True},
        features=_shipping_features(),
    ):
        order = await _load_order(case["order_id"])
        result = await wechat.sync_shipping_info(order)
    assert result["mock"] is True
    assert result["provider_msg_id"].startswith("mock-ship-")


def test_shipping_payload_builder_rejects_missing_required_fields() -> None:
    with pytest.raises(DomainError) as exc:
        wechat_shipping.build_upload_shipping_info_payload(
            transaction_id="",
            openid="openid",
            tracking_no="SF1",
            express_company="SF",
            item_desc="商品",
        )
    assert exc.value.code == "WECHAT_SHIP_TRANSACTION_MISSING"
    with pytest.raises(DomainError) as exc:
        wechat_shipping.build_upload_shipping_info_payload(
            transaction_id="4200000001",
            openid="openid",
            tracking_no="",
            express_company="SF",
            item_desc="商品",
        )
    assert exc.value.code == "WECHAT_SHIP_LOGISTICS_MISSING"
