"""微信内容安全（文本同步 / 图片异步）与聊天、评价接入测试。"""

from __future__ import annotations

import hashlib
import json
import time
from contextlib import asynccontextmanager
from decimal import Decimal
from types import SimpleNamespace
from typing import Any, AsyncIterator, Callable

import httpx
import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import MallUserAuth, Order, OrderItem, ServiceMessage, ServiceSession
from app.modules.mall import content_security, review
from app.modules.mall.models import MallContentSecurityCheck
from app.modules.service import service as service_module
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.mongo import collection
from tests.helpers.mall_phase3 import cleanup, make_account, make_product
from tests.helpers.wechat_config import wechat_settings

APPID = "wx-sec-appid"
TOKEN = "sec-callback-token"
OPENID = "openid-sec-user"


def _features() -> dict[str, Any]:
    return {"mall.features.wechat_content_security": True}


def _real_config() -> dict[str, Any]:
    return {
        "mnp.mock": False,
        "mnp.appid": APPID,
        "mnp.secret": "wx-sec-secret",
        "mnp.security_token": TOKEN,
        "mnp.content_security_enabled": True,
    }


def _http_factory(handler: Callable[[httpx.Request], httpx.Response]):
    real_client = httpx.AsyncClient

    def factory(*args: Any, **kwargs: Any) -> httpx.AsyncClient:
        kwargs.pop("timeout", None)
        return real_client(transport=httpx.MockTransport(handler))

    return factory


async def _bind(account_id: str) -> None:
    async with SessionLocal() as db:
        async with db.begin():
            db.add(
                MallUserAuth(
                    account_id=account_id,
                    provider="wechat_mini",
                    openid=OPENID,
                    status="on",
                )
            )


async def _cleanup_aux(account_id: str) -> None:
    async with SessionLocal() as db:
        async with db.begin():
            await db.execute(delete(MallContentSecurityCheck).where(MallContentSecurityCheck.account_id == account_id))
            session_ids = list(
                (
                    await db.execute(select(ServiceSession.id).where(ServiceSession.account_id == account_id))
                )
                .scalars()
                .all()
            )
            if session_ids:
                await db.execute(delete(ServiceMessage).where(ServiceMessage.session_id.in_(session_ids)))
            await db.execute(delete(ServiceSession).where(ServiceSession.account_id == account_id))
            await db.execute(delete(MallUserAuth).where(MallUserAuth.account_id == account_id))
    await collection("sales_messages").delete_many({"thread_id": f"customer:{account_id}"})
    await collection("conversations").delete_many({"thread_id": f"customer:{account_id}"})


@asynccontextmanager
async def account_case() -> AsyncIterator[Any]:
    account = await make_account("wxsec", "user")
    try:
        yield account
    finally:
        await _cleanup_aux(account.id)
        await cleanup(account.id)


@asynccontextmanager
async def review_case() -> AsyncIterator[dict[str, Any]]:
    account = await make_account("wxrev", "user")
    product_id, sku_id = await make_product("内容安全评价商品", delivery_type="virtual")
    order_id = gen_id("ord")
    item_id = gen_id("oi")
    async with SessionLocal() as db:
        async with db.begin():
            db.add(
                Order(
                    id=order_id,
                    order_no=f"SO-{gen_id('')}",
                    account_id=account.id,
                    status="completed",
                    completed_at=utcnow(),
                    total_amount=Decimal("10.00"),
                    pay_amount=Decimal("10.00"),
                )
            )
            await db.flush()
            db.add(
                OrderItem(
                    id=item_id,
                    order_id=order_id,
                    product_id=product_id,
                    sku_id=sku_id,
                    title="内容安全评价商品",
                    price=Decimal("10.00"),
                    quantity=1,
                    subtotal=Decimal("10.00"),
                )
            )
            db.add(
                MallUserAuth(
                    account_id=account.id,
                    provider="wechat_mini",
                    openid=OPENID,
                    status="on",
                )
            )
            await db.flush()
    try:
        yield {"account": account, "product_id": product_id, "order_id": order_id, "item_id": item_id}
    finally:
        await _cleanup_aux(account.id)
        await cleanup(account.id, product_ids=[product_id])


def _callback_xml(trace_id: str, suggest: str, *, label: int = 100, errcode: int = 0) -> str:
    result = json.dumps({"suggest": suggest, "label": label})
    return (
        "<xml>"
        "<ToUserName><![CDATA[gh_test]]></ToUserName>"
        "<FromUserName><![CDATA[openid-sec-user]]></FromUserName>"
        f"<CreateTime>{int(time.time())}</CreateTime>"
        "<MsgType><![CDATA[event]]></MsgType>"
        "<Event><![CDATA[wxa_media_check]]></Event>"
        f"<appid><![CDATA[{APPID}]]></appid>"
        f"<trace_id><![CDATA[{trace_id}]]></trace_id>"
        "<version>2</version>"
        f"<errcode>{errcode}</errcode><errmsg><![CDATA[ok]]></errmsg>"
        f"<result><![CDATA[{result}]]></result>"
        "</xml>"
    )


def _signed(token: str = TOKEN, *, timestamp: str | None = None, nonce: str = "nonce-sec") -> dict[str, str]:
    ts = timestamp or str(int(time.time()))
    signature = hashlib.sha1("".join(sorted([token, ts, nonce])).encode("utf-8")).hexdigest()
    return {"signature": signature, "timestamp": ts, "nonce": nonce}


def _path_handler(
    *,
    text_suggest: str = "pass",
    media_trace: str = "trace-media-1",
    seen: dict[str, Any] | None = None,
) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        if seen is not None:
            seen[request.url.path] = payload
        if request.url.path == "/wxa/msg_sec_check":
            return httpx.Response(
                200,
                json={
                    "errcode": 0,
                    "errmsg": "ok",
                    "result": {"suggest": text_suggest, "label": 100},
                    "trace_id": "trace-text-1",
                },
            )
        if request.url.path == "/wxa/media_check_async":
            return httpx.Response(
                200,
                json={"errcode": 0, "errmsg": "ok", "trace_id": media_trace},
            )
        raise AssertionError(f"unexpected wechat path: {request.url.path}")

    return handler


@pytest.mark.asyncio
async def test_text_check_calls_msg_sec_check_v2_and_audits_without_body(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    async with account_case() as account, wechat_settings(wechat=_real_config(), features=_features()):
        await _bind(account.id)
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(httpx, "AsyncClient", _http_factory(_path_handler(seen=seen)))
        result = await content_security.check_text(
            account.id,
            "hello",
            business_type="service_message",
            local_rules=False,
        )
        assert result["allowed"] is True and result["suggestion"] == "pass"
        assert result["mock"] is False
        async with SessionLocal() as db:
            row = await db.get(MallContentSecurityCheck, result["check_id"])
            assert row is not None
            assert row.media_type == "text"
            assert row.status == "pass"
            assert row.content_hash == hashlib.sha256(b"hello").hexdigest()
            assert row.trace_id is None
            stored = json.dumps(row.provider_payload or {}, ensure_ascii=False)
            assert "hello" not in stored
            assert "hello" not in (row.error or "")
    payload = seen["/wxa/msg_sec_check"]
    assert payload["content"] == "hello"
    assert payload["version"] == 2
    assert payload["scene"] == 4
    assert payload["openid"] == OPENID


def _async_value(value: Any):
    async def getter(*args: Any, **kwargs: Any) -> Any:
        return value

    return getter


async def _fake_token(*args: Any, **kwargs: Any) -> str:
    return "sec-token"


@pytest.mark.asyncio
async def test_text_risk_rejects_before_writing_service_message(monkeypatch: pytest.MonkeyPatch) -> None:
    async with account_case() as account, wechat_settings(wechat=_real_config(), features=_features()):
        await _bind(account.id)
        session = await service_module.create_session(account)
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            _http_factory(_path_handler(text_suggest="risky")),
        )
        with pytest.raises(DomainError) as exc:
            await service_module.request_service_message(account, session.id, "正常文本")
        assert exc.value.code == "WECHAT_CONTENT_REJECTED"
        async with SessionLocal() as db:
            count = await db.scalar(
                select(ServiceMessage.id).where(ServiceMessage.session_id == session.id).limit(1)
            )
            assert count is None


@pytest.mark.asyncio
async def test_text_check_timeout_records_error_and_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timeout", request=request)

    async with account_case() as account, wechat_settings(wechat=_real_config(), features=_features()):
        await _bind(account.id)
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(httpx, "AsyncClient", _http_factory(handler))
        with pytest.raises(DomainError) as exc:
            await content_security.check_text(
                account.id,
                "hello",
                business_type="service_message",
                local_rules=False,
            )
        assert exc.value.code == "WECHAT_CONTENT_UNAVAILABLE"
        async with SessionLocal() as db:
            rows = list(
                (
                    await db.execute(
                        select(MallContentSecurityCheck).where(
                            MallContentSecurityCheck.account_id == account.id
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert rows and rows[-1].status == "error"


@pytest.mark.asyncio
async def test_content_security_missing_config_and_production_mock_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with account_case() as account, wechat_settings(
        wechat={**_real_config(), "mnp.appid": "", "mnp.secret": ""},
        features=_features(),
    ):
        with pytest.raises(DomainError) as exc:
            await content_security.check_text(
                account.id,
                "hello",
                business_type="service_message",
                local_rules=False,
            )
        assert exc.value.code == "WECHAT_CONTENT_NOT_CONFIGURED"

    monkeypatch.setattr(content_security, "settings", SimpleNamespace(env="prod"))
    async with account_case() as account, wechat_settings(
        wechat={**_real_config(), "mnp.mock": True},
        features=_features(),
    ):
        with pytest.raises(DomainError) as exc:
            await content_security.check_text(
                account.id,
                "hello",
                business_type="service_message",
                local_rules=False,
            )
        assert exc.value.code == "WECHAT_CONTENT_MOCK_FORBIDDEN"


@pytest.mark.asyncio
async def test_local_rules_reject_without_calling_wechat(monkeypatch: pytest.MonkeyPatch) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise AssertionError("本地规则已拦截时不应请求微信")

    async with account_case() as account, wechat_settings(wechat=_real_config(), features=_features()):
        monkeypatch.setattr(httpx, "AsyncClient", _http_factory(handler))
        result = await content_security.check_text(
            account.id,
            "加我微信私下转账",
            business_type="service_message",
        )
    assert result["suggestion"] == "risky"
    assert result["allowed"] is False


@pytest.mark.asyncio
async def test_media_check_submit_then_verified_callback_updates_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, Any] = {}
    async with account_case() as account, wechat_settings(wechat=_real_config(), features=_features()):
        await _bind(account.id)
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(httpx, "AsyncClient", _http_factory(_path_handler(seen=seen)))
        check = await content_security.submit_image_check(
            account.id,
            "https://cdn.example.com/chat.jpg",
            business_type="standalone",
            context={"text": "hello"},
        )
        assert check["status"] == "pending"
        assert check["trace_id"] == "trace-media-1"
        payload = seen["/wxa/media_check_async"]
        assert payload["media_url"] == "https://cdn.example.com/chat.jpg"
        assert payload["media_type"] == 2
        assert payload["version"] == 2
        assert payload["scene"] == 4
        assert payload["openid"] == OPENID

        params = _signed()
        result = await content_security.handle_media_check_callback(
            _callback_xml(check["trace_id"], "pass"),
            **params,
        )
        assert result["updated"] is True and result["status"] == "pass"
        async with SessionLocal() as db:
            row = await db.get(MallContentSecurityCheck, check["id"])
            assert row is not None
            assert row.status == "pass"
            assert row.suggestion == "pass"
            assert row.label == "100"
            assert row.provider_payload["callback"]["trace_id"] == check["trace_id"]


@pytest.mark.asyncio
async def test_callback_rejects_invalid_signature_and_stale_timestamp(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    body = _callback_xml("trace-unknown", "pass")
    params = _signed()
    bad = {**params, "signature": "0" * 40}
    async with wechat_settings(wechat=_real_config(), features=_features()):
        with pytest.raises(DomainError) as exc:
            await content_security.handle_media_check_callback(body, **bad)
        assert exc.value.code == "WECHAT_CONTENT_SIGNATURE_INVALID"
        stale = _signed(timestamp=str(int(time.time()) - 3600))
        with pytest.raises(DomainError) as exc:
            await content_security.handle_media_check_callback(body, **stale)
        assert exc.value.code == "WECHAT_CONTENT_CALLBACK_EXPIRED"


@pytest.mark.asyncio
async def test_chat_image_pending_and_risky_callback_never_stores_message(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with account_case() as account, wechat_settings(wechat=_real_config(), features=_features()):
        await _bind(account.id)
        session = await service_module.create_session(account)
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            _http_factory(_path_handler(media_trace="trace-chat-image")),
        )
        image = {
            "url": "https://cdn.example.com/chat-image.jpg",
            "filename": "chat-image.jpg",
            "mime": "image/jpeg",
        }
        result = await service_module.request_service_message(
            account,
            session.id,
            "看看这张图",
            image=image,
        )
        assert result["status"] == "moderation_pending"
        assert result["pending"] is True
        assert result["message"] is None
        async with SessionLocal() as db:
            stored = await db.scalar(
                select(ServiceMessage.id).where(ServiceMessage.session_id == session.id).limit(1)
            )
            assert stored is None
        params = _signed()
        await content_security.handle_media_check_callback(
            _callback_xml("trace-chat-image", "risky", label=20001),
            **params,
        )
        async with SessionLocal() as db:
            stored = await db.scalar(
                select(ServiceMessage.id).where(ServiceMessage.session_id == session.id).limit(1)
            )
            assert stored is None
            check = await db.scalar(
                select(MallContentSecurityCheck).where(
                    MallContentSecurityCheck.trace_id == "trace-chat-image"
                )
            )
            assert check is not None and check.status == "risky"


@pytest.mark.asyncio
async def test_review_images_are_not_public_until_callback_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with review_case() as case, wechat_settings(wechat=_real_config(), features=_features()):
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            _http_factory(_path_handler(media_trace="trace-review-image")),
        )
        created = await review.create_review(
            case["account"].id,
            case["order_id"],
            {
                "order_item_id": case["item_id"],
                "rating": 5,
                "content": "很好用",
                "images": ["https://cdn.example.com/review.jpg"],
            },
        )
        assert created["status"] == "pending"
        listing = await review.list_product_reviews(case["product_id"])
        assert listing["total"] == 0

        await content_security.handle_media_check_callback(
            _callback_xml("trace-review-image", "pass"),
            **_signed(),
        )
        async with SessionLocal() as db:
            row = await db.get(review.MallReview, created["id"])
            assert row is not None and row.status == "visible"
        listing = await review.list_product_reviews(case["product_id"])
        assert listing["total"] == 1


@pytest.mark.asyncio
async def test_review_risky_image_callback_hides_review(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async with review_case() as case, wechat_settings(wechat=_real_config(), features=_features()):
        monkeypatch.setattr("app.modules.mall.wechat._access_token", _fake_token)
        monkeypatch.setattr(
            httpx,
            "AsyncClient",
            _http_factory(_path_handler(media_trace="trace-review-risky")),
        )
        created = await review.create_review(
            case["account"].id,
            case["order_id"],
            {
                "order_item_id": case["item_id"],
                "rating": 5,
                "content": "很好用",
                "images": ["https://cdn.example.com/review-risky.jpg"],
            },
        )
        assert created["status"] == "pending"
        await content_security.handle_media_check_callback(
            _callback_xml("trace-review-risky", "risky", label=20001),
            **_signed(),
        )
        async with SessionLocal() as db:
            row = await db.get(review.MallReview, created["id"])
            assert row is not None and row.status == "hidden"
        listing = await review.list_product_reviews(case["product_id"])
        assert listing["total"] == 0
