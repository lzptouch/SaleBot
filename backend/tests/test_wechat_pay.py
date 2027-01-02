"""微信支付 v3 适配器单元与订单集成测试。"""

from __future__ import annotations

import base64
import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.x509.oid import NameOID
from sqlalchemy import delete, select

from app.bootstrap.models import MallUserAuth, Order, OrderItem, Payment, Product
from app.modules.mall import checkout, refund, states, wechat_pay
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import (
    MallPointAccount,
    MallPointFlow,
    MallRefundOrder,
    MallRefundRequest,
    ProductSku,
)
from app.modules.mall.payments import get_channel
from app.modules.mall.wechat_pay import (
    WeChatPayClient,
    WeChatPayConfig,
    money_to_fen,
)
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from tests.helpers.mobile_auth import (
    bearer,
    client,
    mobile_login,
    response_data,
    temp_account,
)


def _keypair() -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode("ascii")
    return key, pem


def _certificate(key: rsa.RSAPrivateKey, serial: int = 0x1234) -> str:
    now = datetime.now(UTC)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "SaleBot Test WeChat Pay")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(serial)
        .not_valid_before(now - timedelta(minutes=1))
        .not_valid_after(now + timedelta(days=2))
        .sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM).decode("ascii")


@pytest.fixture()
def pay_config() -> SimpleNamespace:
    merchant_key, merchant_pem = _keypair()
    platform_key, _platform_pem = _keypair()
    cert_pem = _certificate(platform_key)
    cfg = WeChatPayConfig(
        appid="wx-test-appid",
        mchid="1900000001",
        serial_no="MERCHANT-SERIAL",
        private_key=merchant_pem,
        apiv3_key="0123456789abcdef0123456789abcdef",
        platform_cert=cert_pem,
        notify_url="https://api.example.com/api/v1/miniapp/wechat/pay/notify",
        refund_notify_url="https://api.example.com/api/v1/miniapp/wechat/refund/notify",
        http_timeout=5,
    )
    return SimpleNamespace(config=cfg, merchant_key=merchant_key, platform_key=platform_key, cert_serial="1234")


def _callback_fixture(config: WeChatPayConfig, platform_key: rsa.RSAPrivateKey, *,
                       trade_state: str = "SUCCESS", total: int = 6600,
                       out_trade_no: str = "SO-TEST-1", appid: str | None = None,
                       mchid: str | None = None) -> tuple[dict[str, str], bytes]:
    resource = {
        "appid": appid or config.appid,
        "mchid": mchid or config.mchid,
        "out_trade_no": out_trade_no,
        "transaction_id": "4200000000000000001",
        "trade_state": trade_state,
        "amount": {"total": total, "payer_total": total, "currency": "CNY"},
    }
    nonce = "123456789012"
    associated = "transaction"
    ciphertext = AESGCM(config.apiv3_key.encode("utf-8")).encrypt(
        nonce.encode("utf-8"),
        json.dumps(resource, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
        associated.encode("utf-8"),
    )
    body = json.dumps(
        {
            "id": "evt-1",
            "event_type": "TRANSACTION.SUCCESS",
            "resource_type": "encrypt-resource",
            "resource": {
                "algorithm": "AEAD_AES_256_GCM",
                "ciphertext": base64.b64encode(ciphertext).decode("ascii"),
                "associated_data": associated,
                "nonce": nonce,
            },
        },
        ensure_ascii=False,
        separators=(",", ":"),
    )
    timestamp = str(int(datetime.now(UTC).timestamp()))
    header_nonce = "header-nonce"
    signature = platform_key.sign(
        f"{timestamp}\n{header_nonce}\n{body}\n".encode("utf-8"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    headers = {
        "Wechatpay-Timestamp": timestamp,
        "Wechatpay-Nonce": header_nonce,
        "Wechatpay-Signature": base64.b64encode(signature).decode("ascii"),
        "Wechatpay-Serial": "1234",
    }
    return headers, body.encode("utf-8")


def test_jsapi_params_are_signed_by_merchant_key(pay_config: SimpleNamespace) -> None:
    cfg = pay_config.config
    client = WeChatPayClient(cfg, clock=lambda: 1_700_000_000)
    params = client.build_jsapi_pay_params("wx-prepay-1")
    assert params["appId"] == cfg.appid
    assert params["package"] == "prepay_id=wx-prepay-1"
    assert params["signType"] == "RSA"
    message = f"{params['appId']}\n{params['timeStamp']}\n{params['nonceStr']}\n{params['package']}\n"
    pay_config.merchant_key.public_key().verify(
        base64.b64decode(params["paySign"]),
        message.encode("utf-8"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )


@pytest.mark.asyncio
async def test_prepay_calls_wechat_v3_with_expected_body(pay_config: SimpleNamespace) -> None:
    seen: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        seen["auth"] = request.headers.get("authorization", "")
        seen["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"prepay_id": "wx-prepay-123"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = WeChatPayClient(pay_config.config, http_client=http)
        prepay_id = await client.prepay_jsapi(
            out_trade_no="SO-1",
            description="订单",
            amount_fen=6600,
            openid="openid-1",
        )
    assert prepay_id == "wx-prepay-123"
    assert seen["path"] == "/v3/pay/transactions/jsapi"
    assert str(seen["auth"]).startswith("WECHATPAY2-SHA256-RSA2048 ")
    assert seen["body"] == {
        "appid": "wx-test-appid",
        "mchid": "1900000001",
        "description": "订单",
        "out_trade_no": "SO-1",
        "notify_url": "https://api.example.com/api/v1/miniapp/wechat/pay/notify",
        "amount": {"total": 6600, "currency": "CNY"},
        "payer": {"openid": "openid-1"},
    }


def test_callback_is_verified_and_decrypted(pay_config: SimpleNamespace) -> None:
    cfg = pay_config.config
    headers, body = _callback_fixture(cfg, pay_config.platform_key)
    result = WeChatPayClient(cfg).verify_and_decrypt(headers, body)
    assert result["event_type"] == "TRANSACTION.SUCCESS"
    assert result["resource"]["out_trade_no"] == "SO-TEST-1"
    assert result["resource"]["amount"]["total"] == 6600

    tampered = {**headers, "Wechatpay-Signature": "invalid"}
    with pytest.raises(DomainError) as exc:
        WeChatPayClient(cfg).verify_and_decrypt(tampered, body)
    assert exc.value.code == "WECHAT_PAY_NOTIFY_INVALID"


def test_callback_rejects_wrong_serial_and_stale_timestamp(pay_config: SimpleNamespace) -> None:
    cfg = pay_config.config
    headers, body = _callback_fixture(cfg, pay_config.platform_key)
    wrong_serial = {**headers, "Wechatpay-Serial": "9999"}
    with pytest.raises(DomainError) as exc:
        WeChatPayClient(cfg).verify_and_decrypt(wrong_serial, body)
    assert exc.value.code == "WECHAT_PAY_NOTIFY_INVALID"

    # 使用过期时间戳重新签名，验证时间窗口保护。
    stale_ts = str(int(datetime.now(UTC).timestamp()) - 600)
    stale_body = body.decode("utf-8")
    sig = pay_config.platform_key.sign(
        f"{stale_ts}\n{headers['Wechatpay-Nonce']}\n{stale_body}\n".encode("utf-8"),
        padding.PKCS1v15(),
        hashes.SHA256(),
    )
    stale_headers = {
        **headers,
        "Wechatpay-Timestamp": stale_ts,
        "Wechatpay-Signature": base64.b64encode(sig).decode("ascii"),
    }
    with pytest.raises(DomainError) as exc:
        WeChatPayClient(cfg).verify_and_decrypt(stale_headers, body)
    assert exc.value.code == "WECHAT_PAY_NOTIFY_INVALID"


def test_money_to_fen_rounding_and_negative_rejection() -> None:
    assert money_to_fen("66.00") == 6600
    assert money_to_fen(Decimal("0.01")) == 1
    with pytest.raises(DomainError):
        money_to_fen("-1.00")


class _FakeClient:
    def __init__(self, pay_config: SimpleNamespace) -> None:
        self.config = pay_config.config
        self.prepay_calls = 0

    async def prepay_jsapi(self, **kwargs):
        self.prepay_calls += 1
        return "wx-prepay-fake"

    def build_jsapi_pay_params(self, prepay_id: str):
        return {"prepay_id": prepay_id, "paySign": "fake-sign"}

    async def query_transaction(self, out_trade_no: str):
        return {
            "appid": self.config.appid,
            "mchid": self.config.mchid,
            "out_trade_no": out_trade_no,
            "transaction_id": "wx-txn-1",
            "trade_state": "SUCCESS",
            "amount": {"total": 6600, "currency": "CNY"},
        }

    async def create_refund(self, **kwargs):
        return {"refund_id": "wx-refund-1", "status": "PROCESSING"}

    def verify_and_decrypt(self, headers, raw_body):
        payload = json.loads(raw_body)
        return {"event_type": payload["event_type"], "resource": payload["resource"]}


async def _make_product(tag: str, price: str = "66.00") -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=f"MINI-SKU-{tag}",
                title=f"小程序支付测试-{tag}",
                price=Decimal(price),
                min_price=Decimal(price),
                stock=10,
                status="on",
                delivery_type="virtual",
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(
                product_id=product.id,
                code=f"MINI-CODE-{tag}",
                spec_text="标准",
                price=Decimal(price),
                stock=10,
            )
            db.add(sku)
            await db.flush()
            return product.id, sku.id


async def _cleanup(account_id: str, product_id: str) -> None:
    async with SessionLocal() as db:
        order_ids = (await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all()
        if order_ids:
            await db.execute(delete(MallRefundOrder).where(MallRefundOrder.order_id.in_(order_ids)))
            await db.execute(delete(MallRefundRequest).where(MallRefundRequest.order_id.in_(order_ids)))
            await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
            await db.execute(delete(Payment).where(Payment.order_id.in_(order_ids)))
            await db.execute(delete(Order).where(Order.id.in_(order_ids)))
        await db.execute(delete(MallPointFlow).where(MallPointFlow.account_id == account_id))
        await db.execute(delete(MallPointAccount).where(MallPointAccount.account_id == account_id))
        await db.execute(delete(ProductSku).where(ProductSku.product_id == product_id))
        await db.execute(delete(Product).where(Product.id == product_id))
        await db.commit()


async def _prepare_order(user: dict, product_id: str, sku_id: str) -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            db.add(
                MallUserAuth(
                    account_id=user["id"],
                    provider="wechat_mini",
                    openid=f"openid-{user['id']}",
                )
            )
            await db.flush()
    created = await checkout.create_order(
        user["id"],
        [{"sku_id": sku_id, "product_id": product_id, "quantity": 1}],
        request_id=f"mini-{uuid.uuid4().hex[:10]}",
        order_source="wechat_mini",
    )
    return created["order"]["id"], created["order"]["order_no"]


@pytest.mark.asyncio
async def test_miniapp_pay_endpoint_returns_pay_params_and_is_idempotent(
    monkeypatch: pytest.MonkeyPatch, pay_config: SimpleNamespace
) -> None:
    fake = _FakeClient(pay_config)
    monkeypatch.setattr(wechat_pay, "get_client", lambda: fake)
    monkeypatch.setattr(wechat_pay, "config_from_settings", lambda: pay_config.config)
    async with temp_account() as user, client() as api:
        product_id, sku_id = await _make_product(user["username"])
        try:
            order_id, order_no = await _prepare_order(user, product_id, sku_id)
            tokens = response_data(await mobile_login(api, user))
            first = response_data(
                await api.post(
                    f"/api/v1/miniapp/orders/{order_id}/pay",
                    headers=bearer(tokens["access_token"]),
                )
            )
            assert first["pending"] is True
            assert first["payment"]["channel"] == "wechat_pay"
            assert first["payment"]["method"] == "wechat_pay"
            assert first["pay_params"]["prepay_id"] == "wx-prepay-fake"
            # 未收到服务端回调/查询前订单仍是待支付。
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)
                assert order.status == states.ORDER_CREATED
            again = response_data(
                await api.post(
                    f"/api/v1/miniapp/orders/{order_id}/pay",
                    headers=bearer(tokens["access_token"]),
                )
            )
            assert again["idempotent"] is True
            assert again["pay_params"]["prepay_id"] == "wx-prepay-fake"
            assert fake.prepay_calls == 1
        finally:
            await _cleanup(user["id"], product_id)


@pytest.mark.asyncio
async def test_miniapp_payment_sync_and_callback_settle_once(
    monkeypatch: pytest.MonkeyPatch, pay_config: SimpleNamespace
) -> None:
    fake = _FakeClient(pay_config)
    monkeypatch.setattr(wechat_pay, "get_client", lambda: fake)
    monkeypatch.setattr(wechat_pay, "config_from_settings", lambda: pay_config.config)
    async with temp_account() as user, client() as api:
        product_id, sku_id = await _make_product(user["username"])
        try:
            order_id, order_no = await _prepare_order(user, product_id, sku_id)
            tokens = response_data(await mobile_login(api, user))
            await api.post(
                f"/api/v1/miniapp/orders/{order_id}/pay",
                headers=bearer(tokens["access_token"]),
            )
            synced = response_data(
                await api.post(
                    f"/api/v1/miniapp/orders/{order_id}/pay/sync",
                    headers=bearer(tokens["access_token"]),
                )
            )
            assert synced["paid"] is True
            assert synced["order"]["status"] == states.ORDER_COMPLETED

            # 回调重复到达：已完成的订单不重复推进、不重复记账。
            payload = {
                "event_type": "TRANSACTION.SUCCESS",
                "resource": {
                    "appid": pay_config.config.appid,
                    "mchid": pay_config.config.mchid,
                    "out_trade_no": order_no,
                    "transaction_id": "wx-txn-1",
                    "trade_state": "SUCCESS",
                    "amount": {"total": 6600},
                },
            }
            sent = await api.post(
                "/api/v1/miniapp/wechat/pay/notify",
                content=json.dumps(payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            assert sent.status_code == 200
            assert sent.json()["code"] == "SUCCESS"
            async with SessionLocal() as db:
                assert len((await db.execute(select(Payment).where(Payment.order_id == order_id))).scalars().all()) == 1
        finally:
            await _cleanup(user["id"], product_id)


@pytest.mark.asyncio
async def test_production_blocks_sandbox_channels(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.modules.mall.payments as payments_module

    monkeypatch.setattr(payments_module, "settings", SimpleNamespace(env="prod"))
    with pytest.raises(DomainError) as exc:
        get_channel("wechat")
    assert exc.value.code == "MALL_PAYMENT_SANDBOX_FORBIDDEN"
    with pytest.raises(DomainError) as exc:
        get_channel("mock")
    assert exc.value.code == "MALL_PAYMENT_SANDBOX_FORBIDDEN"


@pytest.mark.asyncio
async def test_wechat_refund_waits_for_channel_success(
    monkeypatch: pytest.MonkeyPatch, pay_config: SimpleNamespace
) -> None:
    fake = _FakeClient(pay_config)
    monkeypatch.setattr(wechat_pay, "get_client", lambda: fake)
    monkeypatch.setattr(wechat_pay, "config_from_settings", lambda: pay_config.config)
    async with temp_account() as user, client() as api:
        product_id, sku_id = await _make_product(user["username"])
        try:
            order_id, order_no = await _prepare_order(user, product_id, sku_id)
            tokens = response_data(await mobile_login(api, user))
            await api.post(
                f"/api/v1/miniapp/orders/{order_id}/pay",
                headers=bearer(tokens["access_token"]),
            )
            await api.post(
                f"/api/v1/miniapp/orders/{order_id}/pay/sync",
                headers=bearer(tokens["access_token"]),
            )
            async with SessionLocal() as db:
                item = (await db.execute(select(OrderItem).where(OrderItem.order_id == order_id))).scalars().one()
                item_id = item.id
            request = await refund.create_request(
                user["id"],
                order_id,
                {"order_item_id": item_id, "type": "refund_only", "amount": "66.00", "reason": "测试退款"},
            )
            reviewed = await refund.review_request(request["id"], "approve")
            # 微信退款受理为 PROCESSING，此时不能把售后标记为已退款。
            assert reviewed["status"] == "approved"
            async with SessionLocal() as db:
                refund_row = await db.scalar(
                    select(MallRefundOrder).where(MallRefundOrder.request_id == request["id"])
                )
                assert refund_row is not None and refund_row.status == "processing"
                assert refund_row.channel_refund_no == "wx-refund-1"
            callback = {
                "event_type": "REFUND.SUCCESS",
                "resource": {
                    "mchid": pay_config.config.mchid,
                    "out_trade_no": order_no,
                    "out_refund_no": refund_row.refund_no,
                    "refund_id": "wx-refund-1",
                    "refund_status": "SUCCESS",
                    "amount": {"refund": 6600, "total": 6600},
                },
            }
            sent = await api.post(
                "/api/v1/miniapp/wechat/refund/notify",
                content=json.dumps(callback).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            assert sent.status_code == 200
            assert sent.json()["code"] == "SUCCESS"
            async with SessionLocal() as db:
                request_row = await db.get(MallRefundRequest, request["id"])
                refund_row = await db.get(MallRefundOrder, refund_row.id)
                assert request_row.status == "refunded"
                assert refund_row.status == "success"
            # 重复回调幂等。
            again = await api.post(
                "/api/v1/miniapp/wechat/refund/notify",
                content=json.dumps(callback).encode("utf-8"),
                headers={"Content-Type": "application/json"},
            )
            assert again.status_code == 200
        finally:
            await _cleanup(user["id"], product_id)


@pytest.mark.asyncio
async def test_production_blocks_mock_wechat_login(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.modules.mall.wechat as wechat_module

    monkeypatch.setattr(wechat_module, "settings", SimpleNamespace(env="prod"))
    async with temp_account():
        original = bool(await mall_settings.get_setting("mnp.mock", False))
        await mall_settings.save_group_settings("wechat", {"mnp.mock": True}, actor_id="test-wechat-pay")
        try:
            with pytest.raises(DomainError) as exc:
                await wechat_module.miniapp_code_to_session("code-prod")
            assert exc.value.code == "WECHAT_MINI_MOCK_FORBIDDEN"
        finally:
            await mall_settings.save_group_settings("wechat", {"mnp.mock": original}, actor_id="test-wechat-pay")
