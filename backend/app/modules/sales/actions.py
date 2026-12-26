"""销售行动层：报价单、跟进任务与预约演示。"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import (
    Account,
    CustomerProfile,
    Product,
    SalesAppointment,
    SalesFollowUp,
    SalesQuote,
)
from app.modules.sales.service import append_sales_message
from app.platform.audit.service import audit
from app.shared.db import SessionLocal, gen_id, iso_utc, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import json_value, model_dict
from app.shared.ws import manager, ws_event


def _parse_dt(value: Any, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed
    except (ValueError, TypeError) as exc:
        raise DomainError("VALIDATION_ERROR", f"{field} 必须是合法 ISO 时间", 422) from exc


async def _assert_customer(db, account_id: str) -> None:
    if not await db.get(Account, account_id) and not await db.get(CustomerProfile, account_id):
        raise DomainError("ACCOUNT_NOT_FOUND", "客户不存在", 404)


async def create_quote(payload: dict[str, Any], actor: Account) -> dict[str, Any]:
    account_id = str(payload.get("account_id") or "").strip()
    thread_id = str(payload.get("thread_id") or f"customer:{account_id}").strip()
    title = str(payload.get("title") or "SaleBot 方案报价").strip()
    raw_items = payload.get("items") or []
    if not account_id or not isinstance(raw_items, list) or not raw_items:
        raise DomainError("VALIDATION_ERROR", "报价必须包含客户与至少一项商品", 422)
    async with SessionLocal() as db:
        await _assert_customer(db, account_id)
        items: list[dict[str, Any]] = []
        total = 0.0
        for item in raw_items[:20]:
            product = await db.get(Product, str(item.get("product_id") or ""))
            if not product:
                product = await db.scalar(select(Product).where(Product.sku == str(item.get("sku") or "")))
            if not product or product.status != "on":
                raise DomainError("PRODUCT_NOT_FOUND", "报价包含不存在或已下架的商品", 422)
            quantity = max(1, min(999, int(item.get("quantity", 1))))
            subtotal = round(float(product.price) * quantity, 2)
            total = round(total + subtotal, 2)
            items.append({"product_id": product.id, "sku": product.sku, "title": product.title, "unit_price": float(product.price), "quantity": quantity, "subtotal": subtotal})
        quote = SalesQuote(
            quote_no=f"Q{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}",
            account_id=account_id,
            thread_id=thread_id,
            title=title,
            items=items,
            total_amount=total,
            status="sent",
            note=str(payload.get("note") or "")[:500],
            created_by=actor.id,
        )
        db.add(quote)
        await db.commit()
        await db.refresh(quote)
    lines = "；".join(f"{i['title']} × {i['quantity']}" for i in items)
    await append_sales_message(thread_id, "human_sent", f"已为您生成方案报价「{title}」（{quote.quote_no}）：{lines}，合计 ¥{total:.2f}。您可在销售会话下方的「方案与预约」中查看并确认。", sender_id=actor.id)
    await manager.send_account(account_id, ws_event("sales.quote.created", "sales", {"quote_id": quote.id, "quote_no": quote.quote_no, "total_amount": total}, ref={"thread_id": thread_id}))
    await audit(actor.id, actor.primary_role, "sales.quote.create", "sales_quote", quote.id, after={"quote_no": quote.quote_no, "total": total})
    return model_dict(quote)


async def create_follow_up(payload: dict[str, Any], actor: Account) -> dict[str, Any]:
    account_id = str(payload.get("account_id") or "").strip()
    title = str(payload.get("title") or "").strip()
    if not account_id or not title:
        raise DomainError("VALIDATION_ERROR", "跟进任务必须包含客户与标题", 422)
    due_at = _parse_dt(payload["due_at"], "due_at") if payload.get("due_at") else None
    async with SessionLocal() as db:
        await _assert_customer(db, account_id)
        task = SalesFollowUp(
            account_id=account_id,
            thread_id=str(payload.get("thread_id") or f"customer:{account_id}"),
            title=title,
            due_at=due_at,
            status="pending",
            owner_id=str(payload.get("owner_id") or actor.id),
            note=str(payload.get("note") or "")[:500],
        )
        db.add(task)
        await db.commit()
        await db.refresh(task)
    await audit(actor.id, actor.primary_role, "sales.followup.create", "sales_followup", task.id, after={"title": title})
    return model_dict(task)


async def create_appointment(payload: dict[str, Any], actor: Account) -> dict[str, Any]:
    account_id = str(payload.get("account_id") or "").strip()
    title = str(payload.get("title") or "产品演示预约").strip()
    if not account_id or not payload.get("start_at"):
        raise DomainError("VALIDATION_ERROR", "预约必须包含客户与开始时间", 422)
    start_at = _parse_dt(payload["start_at"], "start_at")
    duration = max(15, min(240, int(payload.get("duration_minutes", 30))))
    async with SessionLocal() as db:
        await _assert_customer(db, account_id)
        appointment = SalesAppointment(
            account_id=account_id,
            thread_id=str(payload.get("thread_id") or f"customer:{account_id}"),
            title=title,
            start_at=start_at,
            duration_minutes=duration,
            status="scheduled",
            created_by=actor.id,
            note=str(payload.get("note") or "")[:500],
        )
        db.add(appointment)
        await db.commit()
        await db.refresh(appointment)
    await manager.send_account(account_id, ws_event("sales.appointment.created", "sales", {"appointment_id": appointment.id, "start_at": iso_utc(start_at)}, ref={"thread_id": appointment.thread_id}))
    await audit(actor.id, actor.primary_role, "sales.appointment.create", "sales_appointment", appointment.id, after={"start_at": iso_utc(start_at)})
    return model_dict(appointment)


async def list_customer_actions(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        quotes = (await db.execute(select(SalesQuote).where(SalesQuote.account_id == account_id).order_by(SalesQuote.created_at.desc()).limit(20))).scalars().all()
        followups = (await db.execute(select(SalesFollowUp).where(SalesFollowUp.account_id == account_id).order_by(SalesFollowUp.created_at.desc()).limit(20))).scalars().all()
        appointments = (await db.execute(select(SalesAppointment).where(SalesAppointment.account_id == account_id).order_by(SalesAppointment.start_at.desc()).limit(20))).scalars().all()
        return {
            "quotes": [json_value(model_dict(x)) for x in quotes],
            "followups": [json_value(model_dict(x)) for x in followups],
            "appointments": [json_value(model_dict(x)) for x in appointments],
        }


async def accept_quote(account: Account, quote_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        quote = await db.get(SalesQuote, quote_id)
        if not quote or quote.account_id != account.id:
            raise DomainError("QUOTE_NOT_FOUND", "报价单不存在", 404)
        if quote.status == "accepted":
            return model_dict(quote)
        if quote.status != "sent":
            raise DomainError("QUOTE_NOT_ACCEPTABLE", "当前报价单状态不可确认", 409)
        quote.status = "accepted"
        quote.accepted_at = utcnow()
        await db.commit()
        await db.refresh(quote)
    await audit(account.id, account.primary_role, "sales.quote.accept", "sales_quote", quote_id)
    return model_dict(quote)


async def complete_follow_up(actor: Account, followup_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        task = await db.get(SalesFollowUp, followup_id)
        if not task or (task.owner_id != actor.id and actor.primary_role != "admin"):
            raise DomainError("FOLLOWUP_NOT_FOUND", "跟进任务不存在", 404)
        task.status = "done"
        await db.commit()
        await db.refresh(task)
    return model_dict(task)


async def sales_action_stats() -> dict[str, int]:
    async with SessionLocal() as db:
        quotes = await db.scalar(select(func_count()).select_from(SalesQuote))
        accepted = await db.scalar(select(func_count()).select_from(SalesQuote).where(SalesQuote.status == "accepted"))
        pending_followups = await db.scalar(select(func_count()).select_from(SalesFollowUp).where(SalesFollowUp.status == "pending"))
        appointments = await db.scalar(select(func_count()).select_from(SalesAppointment).where(SalesAppointment.status == "scheduled"))
    return {"quotes": int(quotes or 0), "accepted_quotes": int(accepted or 0), "pending_followups": int(pending_followups or 0), "scheduled_appointments": int(appointments or 0)}


def func_count():
    from sqlalchemy import func

    return func.count()


__all__ = [
    "accept_quote",
    "complete_follow_up",
    "create_appointment",
    "create_follow_up",
    "create_quote",
    "list_customer_actions",
    "sales_action_stats",
]
