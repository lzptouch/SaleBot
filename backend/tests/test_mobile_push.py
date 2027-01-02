"""移动推送：设备归属、通知偏好、mock 投递、去重/重试与事件生产。"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Account, OfflineMessage, OutboxEvent, UserMessage
from app.modules.mall import after_sale, notify
from app.modules.mall.models import MallAfterSaleLog, MallRefundRequest
from app.modules.service import delivery
from app.platform.audit.models import AuditLog
from app.platform.push import service as push
from app.platform.push.models import MobileDevice, MobilePushDelivery
from app.platform.push.providers import PushProviderError
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import make_account, tag


def _install() -> str:
    return f"install-{uuid.uuid4().hex}"


def _device(install_id: str, token: str) -> dict:
    return {
        "install_id": install_id,
        "platform": "ios",
        "app_version": "0.1.0",
        "push_provider": "mock",
        "push_token": token,
        "push_permission": "granted",
        "push_enabled": True,
    }


async def _push_events(account_id: str) -> list[OutboxEvent]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(OutboxEvent)
                .where(OutboxEvent.event_type == push.PUSH_EVENT)
                .order_by(OutboxEvent.id)
            )
        ).scalars().all()
    return [row for row in rows if str((row.payload or {}).get("account_id") or "") == account_id]


async def _cleanup_account(account_id: str) -> None:
    await push.purge_account_data(account_id)
    async with SessionLocal() as db:
        rows = (
            await db.execute(select(OutboxEvent).where(OutboxEvent.event_type == push.PUSH_EVENT))
        ).scalars().all()
        for row in rows:
            if str((row.payload or {}).get("account_id") or "") == account_id:
                await db.delete(row)
        forwarded = (
            await db.execute(
                select(OutboxEvent).where(
                    OutboxEvent.event_type == "audit.forward",
                    OutboxEvent.status == "pending",
                )
            )
        ).scalars().all()
        for row in forwarded:
            payload = row.payload or {}
            if payload.get("actor_id") == account_id or payload.get("resource_id") == account_id:
                await db.delete(row)
        await db.execute(delete(UserMessage).where(UserMessage.account_id == account_id))
        await db.execute(delete(OfflineMessage).where(OfflineMessage.account_id == account_id))
        await db.execute(delete(AuditLog).where(AuditLog.actor_id == account_id))
        await db.execute(delete(Account).where(Account.id == account_id))
        await db.commit()


@pytest.mark.asyncio
async def test_device_reassignment_prevents_old_account_push() -> None:
    first = await make_account("push", "first")
    second = await make_account("push", "second")
    install_id = _install()
    try:
        await push.register_device(first.id, _device(install_id, "mock-token-first"))
        await push.register_device(second.id, _device(install_id, "mock-token-second"))
        old = await push.dispatch_push(
            account_id=first.id,
            category="message",
            title="人工客服已接入",
            body="点击进入会话",
            deep_link="/chat/service/s_old",
            dedup_key=f"old-{tag()}",
        )
        assert old == {"skipped": "no_enabled_device", "sent": 0, "failed": 0}
        new = await push.dispatch_push(
            account_id=second.id,
            category="message",
            title="人工客服已接入",
            body="点击进入会话",
            deep_link="/chat/service/s_new",
            dedup_key=f"new-{tag()}",
        )
        assert new["sent"] == 1 and new["failed"] == 0
        async with SessionLocal() as db:
            device = await db.scalar(select(MobileDevice).where(MobileDevice.install_id == install_id))
            delivery_row = await db.scalar(
                select(MobilePushDelivery).where(MobilePushDelivery.account_id == second.id)
            )
        assert device is not None and device.account_id == second.id
        assert delivery_row is not None and delivery_row.status == "sent"
    finally:
        await _cleanup_account(first.id)
        await _cleanup_account(second.id)


@pytest.mark.asyncio
async def test_push_dedup_and_marketing_requires_separate_opt_in() -> None:
    account = await make_account("push", "dedup")
    install_id = _install()
    try:
        await push.register_device(account.id, _device(install_id, "mock-token-dedup"))
        message_key = f"message:{tag()}"
        first = await push.dispatch_push(
            account_id=account.id,
            category="message",
            title="售后客服有新回复",
            body="点击查看最新消息",
            deep_link="/chat/service/s_dedup",
            dedup_key=message_key,
        )
        second = await push.dispatch_push(
            account_id=account.id,
            category="message",
            title="售后客服有新回复",
            body="点击查看最新消息",
            deep_link="/chat/service/s_dedup",
            dedup_key=message_key,
        )
        assert first["sent"] == 1
        assert second["sent"] == 0 and second["already_sent"] == 1

        marketing = await push.dispatch_push(
            account_id=account.id,
            category="marketing",
            title="SaleBot 优惠活动",
            body="点击查看活动详情",
            deep_link="/mall",
            dedup_key=f"marketing-off:{tag()}",
        )
        assert marketing["skipped"] == "preference_disabled"

        updated = await push.update_preferences(account.id, {"marketing": True, "order": False})
        assert updated["marketing"] is True and updated["order"] is False
        with pytest.raises(DomainError) as locked:
            await push.update_preferences(account.id, {"system": False})
        assert locked.value.code == "VALIDATION_ERROR"
        opted_in = await push.dispatch_push(
            account_id=account.id,
            category="marketing",
            title="SaleBot 优惠活动",
            body="点击查看活动详情",
            deep_link="/mall",
            dedup_key=f"marketing-on:{tag()}",
        )
        order = await push.dispatch_push(
            account_id=account.id,
            category="order",
            title="订单已发货",
            body="点击查看订单详情",
            deep_link="/orders/ord_demo",
            dedup_key=f"order-off:{tag()}",
        )
        assert opted_in["sent"] == 1
        assert order["skipped"] == "preference_disabled"
        async with SessionLocal() as db:
            rows = (await db.execute(
                select(MobilePushDelivery).where(MobilePushDelivery.account_id == account.id)
            )).scalars().all()
        assert len(rows) == 2
        assert {row.status for row in rows} == {"sent"}
    finally:
        await _cleanup_account(account.id)


@pytest.mark.asyncio
async def test_push_retry_then_success_and_invalid_token_is_disabled() -> None:
    account = await make_account("push", "retry")
    install_id = _install()
    invalid_install = _install()
    try:
        await push.register_device(account.id, _device(install_id, "mock-retry-token"))
        dedup = f"retry:{tag()}"
        with pytest.raises(PushProviderError) as first_error:
            await push.dispatch_push(
                account_id=account.id,
                category="message",
                title="SaleBot 新消息",
                body="点击查看最新消息",
                deep_link="/chat/sales",
                dedup_key=dedup,
            )
        assert first_error.value.retryable is True
        async with SessionLocal() as db:
            row = await db.scalar(select(MobilePushDelivery).where(MobilePushDelivery.dedup_key == dedup))
        assert row is not None and row.status == "failed" and row.attempts == 1
        with pytest.raises(PushProviderError):
            await push.dispatch_push(
                account_id=account.id,
                category="message",
                title="SaleBot 新消息",
                body="点击查看最新消息",
                deep_link="/chat/sales",
                dedup_key=dedup,
            )
        async with SessionLocal() as db:
            row = await db.scalar(select(MobilePushDelivery).where(MobilePushDelivery.dedup_key == dedup))
        assert row is not None and row.attempts == 2

        await push.register_device(account.id, _device(install_id, "mock-token-valid"))
        result = await push.dispatch_push(
            account_id=account.id,
            category="message",
            title="SaleBot 新消息",
            body="点击查看最新消息",
            deep_link="/chat/sales",
            dedup_key=dedup,
        )
        assert result["sent"] == 1 and result["failed"] == 0
        async with SessionLocal() as db:
            row = await db.scalar(select(MobilePushDelivery).where(MobilePushDelivery.dedup_key == dedup))
        assert row is not None and row.status == "sent" and row.attempts == 3

        await push.register_device(account.id, _device(invalid_install, "mock-invalid-token"))
        invalid = await push.dispatch_push(
            account_id=account.id,
            category="message",
            title="SaleBot 新消息",
            body="点击查看最新消息",
            deep_link="/chat/sales",
            dedup_key=f"invalid:{tag()}",
        )
        assert invalid["sent"] == 1 and invalid["failed"] == 1 and invalid["retry"] == 0
        async with SessionLocal() as db:
            device = await db.scalar(select(MobileDevice).where(MobileDevice.install_id == invalid_install))
        assert device is not None and device.push_enabled is False and "失效" in device.push_error
    finally:
        await _cleanup_account(account.id)


@pytest.mark.asyncio
async def test_order_notification_and_chat_event_enqueue_minimal_push() -> None:
    account = await make_account("push", "events")
    install_id = _install()
    try:
        await push.register_device(account.id, _device(install_id, "mock-token-events"))
        order_key = f"order-notify:{tag()}"
        await notify.push_user_message(
            account.id,
            category="system",
            kind="order_paid",
            title="订单支付成功",
            content="订单详情中不应用于通知栏的完整业务内容",
            payload={"order_id": "ord_push_demo", "status": "paid"},
            dedup_key=order_key,
        )
        events = await _push_events(account.id)
        order_events = [row for row in events if (row.payload or {}).get("category") == "order"]
        assert len(order_events) == 1
        order_payload = order_events[0].payload
        assert order_payload["title"] == "订单支付成功"
        assert order_payload["body"] == "点击查看订单详情"
        assert order_payload["deep_link"] == "/orders/ord_push_demo"
        assert "完整业务内容" not in str(order_payload)
        await push.handle_push_event(order_payload)

        msg_id = f"msg_{uuid.uuid4().hex[:12]}"
        sensitive_text = "聊天正文包含手机号 13800000000，不应放入通知栏"
        result = await delivery.push_or_store(
            account.id,
            domain="service",
            ref_id="sess_push_demo",
            msg_id=msg_id,
            content=sensitive_text,
            message={"msg_id": msg_id, "sender_role": "agent", "content": sensitive_text},
            ref={"session_id": "sess_push_demo"},
        )
        assert result["offline"] is True
        events = await _push_events(account.id)
        chat_events = [
            row for row in events
            if (row.payload or {}).get("category") == "message"
            and (row.payload or {}).get("deep_link") == "/chat/service/sess_push_demo"
        ]
        assert len(chat_events) == 1
        chat_payload = chat_events[0].payload
        assert chat_payload["title"] == "售后客服有新回复"
        assert chat_payload["body"] == "点击查看最新消息"
        assert sensitive_text not in str(chat_payload)
        await push.handle_push_event(chat_payload)
        async with SessionLocal() as db:
            rows = (await db.execute(
                select(MobilePushDelivery).where(MobilePushDelivery.account_id == account.id)
            )).scalars().all()
        assert {row.category for row in rows} == {"order", "message"}
        assert all(row.status == "sent" for row in rows)
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(OfflineMessage).where(OfflineMessage.account_id == account.id))
            await db.commit()
        await _cleanup_account(account.id)


@pytest.mark.asyncio
async def test_after_sale_status_change_enqueues_push() -> None:
    account = await make_account("push", "aftersale")
    install_id = _install()
    request_id = f"refd_{uuid.uuid4().hex[:12]}"
    try:
        await push.register_device(account.id, _device(install_id, "mock-token-aftersale"))
        async with SessionLocal() as db:
            async with db.begin():
                db.add(
                    MallRefundRequest(
                        id=request_id,
                        refund_no=f"RFPUSH{uuid.uuid4().hex[:10].upper()}",
                        order_id="ord_refund_push",
                        order_item_id="oi_refund_push",
                        account_id=account.id,
                        type="refund_only",
                        amount=Decimal("10.00"),
                        reason="推送验收",
                        status="applied",
                    )
                )
                await db.flush()
                await after_sale.add_after_sale_log(
                    db,
                    request_id,
                    "approved",
                    note="商家批准",
                    operator_id="admin1",
                    operator_role="admin",
                )
        events = await _push_events(account.id)
        assert len(events) == 1
        payload = events[0].payload
        assert payload["category"] == "after_sale"
        assert payload["title"] == "售后申请已批准"
        assert payload["deep_link"] == f"/after-sales/{request_id}"
        result = await push.handle_push_event(payload)
        assert result["sent"] == 1
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(MallAfterSaleLog).where(MallAfterSaleLog.request_id == request_id))
            await db.execute(delete(MallRefundRequest).where(MallRefundRequest.id == request_id))
            await db.commit()
        await _cleanup_account(account.id)
