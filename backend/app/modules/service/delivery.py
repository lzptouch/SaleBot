"""消息投递与离线补投。

在线时直接走 WebSocket；不在线时落 ``offline_message``，等用户下次连上或主动
拉取时补投。这样客服在客户离线期间发出的消息不会凭空消失，也不会因为 WS
重连而重复——``msg_id`` 上有唯一索引，补投与拉取都以它去重。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.bootstrap.models import OfflineMessage
from app.shared.db import SessionLocal, iso_utc, utcnow
from app.shared.ws import manager, ws_event


async def push_or_store(
    account_id: str,
    *,
    domain: str,
    ref_id: str,
    msg_id: str,
    content: str,
    message: dict[str, Any] | None = None,
    ref: dict[str, str] | None = None,
) -> dict[str, Any]:
    payload = ws_event("message.final", domain, {"message": message or {"msg_id": msg_id, "content": content}}, ref=ref or {"ref_id": ref_id})
    sent = await manager.send_account(account_id, payload) if account_id else 0
    if sent:
        return {"delivered": True, "channels": sent, "offline": False}
    if not account_id or not msg_id:
        return {"delivered": False, "channels": 0, "offline": False}
    async with SessionLocal() as db:
        existing = await db.scalar(select(OfflineMessage).where(OfflineMessage.msg_id == msg_id))
        if not existing:
            db.add(OfflineMessage(
                account_id=account_id,
                domain=domain,
                ref_id=ref_id,
                msg_id=msg_id,
                content=content[:2000],
                payload=message,
            ))
            from app.platform.push import service as mobile_push

            sender = str((message or {}).get("sender_role") or (message or {}).get("type") or "")
            if domain == "service":
                title = "售后客服有新回复" if sender == "agent" else "智能客服有新回复"
                deep_link = f"/chat/service/{ref_id}"
            else:
                title = "专属销售顾问有新消息" if sender in {"human_sent", "agent"} else "SaleBot 销售顾问有新消息"
                deep_link = "/chat/sales"
            # 离线才推送；在线会话继续只走 WebSocket，避免前台重复提醒。
            await mobile_push.enqueue_push(
                account_id=account_id,
                category="message",
                title=title,
                body="点击查看最新消息",
                deep_link=deep_link,
                dedup_key=f"chat:{domain}:{msg_id}",
                db=db,
            )
            await db.commit()
    return {"delivered": False, "channels": 0, "offline": True}


async def pending(account_id: str, *, ref_id: str = "", domain: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(OfflineMessage).where(OfflineMessage.account_id == account_id, OfflineMessage.status == "pending")
        if ref_id:
            stmt = stmt.where(OfflineMessage.ref_id == ref_id)
        if domain:
            stmt = stmt.where(OfflineMessage.domain == domain)
        rows = (await db.execute(stmt.order_by(OfflineMessage.created_at).limit(200))).scalars().all()
        return [
            {
                "id": row.id,
                "domain": row.domain,
                "ref_id": row.ref_id,
                "msg_id": row.msg_id,
                "content": row.content,
                "status": row.status,
                "created_at": iso_utc(row.created_at),
            }
            for row in rows
        ]


async def acknowledge(account_id: str, ids: list[str] | None = None, *, ref_id: str = "", all_pending: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        stmt = select(OfflineMessage).where(OfflineMessage.account_id == account_id, OfflineMessage.status.in_(["pending", "delivered"]))
        if ids:
            stmt = stmt.where(OfflineMessage.id.in_(ids))
        elif not all_pending:
            return {"acked": 0}
        if ref_id:
            stmt = stmt.where(OfflineMessage.ref_id == ref_id)
        rows = (await db.execute(stmt)).scalars().all()
        now = utcnow()
        for row in rows:
            row.status = "ack"
            row.ack_at = now
        await db.commit()
        return {"acked": len(rows)}


async def replay_for_account(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        rows = (await db.execute(
            select(OfflineMessage).where(OfflineMessage.account_id == account_id, OfflineMessage.status == "pending").order_by(OfflineMessage.created_at).limit(200)
        )).scalars().all()
        delivered = 0
        now = utcnow()
        for row in rows:
            ref = {"session_id": row.ref_id} if row.domain == "service" else {"thread_id": row.ref_id}
            ok = await manager.send_account(
                row.account_id,
                ws_event("message.final", row.domain, {"message": row.payload or {"msg_id": row.msg_id, "content": row.content}, "offline_id": row.id}, ref=ref),
            )
            if ok:
                row.status = "delivered"
                row.delivered_at = now
                delivered += 1
        await db.commit()
    return {"scanned": len(rows), "delivered": delivered}


async def replay_pending() -> dict[str, Any]:
    """把所有在线账号的待补投消息用 WS 推出，并标记 delivered。"""
    online_ids = manager.online_account_ids()
    scanned = delivered = 0
    for account_id in online_ids:
        result = await replay_for_account(account_id)
        scanned += result["scanned"]
        delivered += result["delivered"]
    return {"scanned": scanned, "delivered": delivered, "connections": manager.stats()["connections"]}


async def expire_offline() -> dict[str, int]:
    """将超过离线保留期的待补投消息标记为 expired。"""
    from datetime import timedelta

    from app.shared.config import settings


    cutoff = utcnow() - timedelta(seconds=settings.offline_ttl)
    async with SessionLocal() as db:
        rows = (await db.execute(select(OfflineMessage).where(OfflineMessage.status == "pending"))).scalars().all()
        expired = 0
        for row in rows:
            if row.created_at and row.created_at < cutoff:
                row.status = "expired"
                expired += 1
        await db.commit()
    return {"scanned": len(rows), "expired": expired}
