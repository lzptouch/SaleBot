"""统一 WebSocket 连接生命周期与事件分发路由。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from app.api.ws import sales_handlers, service_handlers
from app.api.ws.common import FEEDBACK_FIELDS, _ws_role_allowed, ws_account
from app.modules.service import delivery, pool
from app.shared.cancellation import CancelPolicy, cancel_all
from app.shared.config import settings
from app.shared.context import account_id_var
from app.shared.mongo import collection
from app.shared.ws import manager, ws_event

logger = logging.getLogger("salebot.ws")

router = APIRouter(tags=["WebSocket"])


@router.websocket("/ws")
async def websocket_endpoint(ws: WebSocket):
    origin = (ws.headers.get("origin") or "").rstrip("/")
    if origin and not any(origin == item.rstrip("/") for item in settings.cors_origins):
        await ws.close(code=4003)
        return
    account = await ws_account(ws)
    if not account:
        await ws.close(code=4001)
        return
    account_id_var.set(account.id)
    await manager.connect(ws, account.id, account.roles)
    await manager.send(ws, ws_event("ready", "system", {"account_id": account.id, "roles": account.roles}))
    in_flight: dict[str, asyncio.Task[Any]] = {}
    try:
        await delivery.replay_for_account(account.id)
    except Exception as err:
        logger.debug("suppressed %s: %s", type(err).__name__, err)
    try:
        while True:
            frame = await ws.receive_json()
            event_type = frame.get("type", "")
            domain = frame.get("domain", "service")
            data = frame.get("data") or {}
            ref = frame.get("ref") or {}
            if not _ws_role_allowed(event_type, account.roles):
                await manager.send(ws, ws_event("error", "system", {"code": "FORBIDDEN", "message": f"当前角色无权发送 {event_type}"}))
                continue
            if event_type == "ping":
                if "agent" in account.roles:
                    await pool.pool_service.heartbeat(account.id)
                await manager.send(ws, ws_event("pong"))
            elif event_type == "subscribe":
                await manager.send(ws, ws_event("ready.session", domain, {"subscribed": True, "ref": ref}))
            elif event_type == "message.send" and domain == "sales":
                await sales_handlers.handle_sales_message(ws, account, data, ref)
            elif event_type == "message.send" and domain == "service":
                await service_handlers.handle_service_message(ws, account, data, ref, in_flight)
            elif event_type == "message.abort":
                await service_handlers.handle_message_abort(ws, data, ref, in_flight)
            elif event_type == "message.resume":
                await service_handlers.handle_message_resume(ws, account, ref)
            elif event_type == "handoff.request":
                if domain == "sales":
                    await sales_handlers.handle_sales_handoff(ws, account, ref)
                else:
                    await service_handlers.handle_service_handoff(ws, account, ref)
            elif event_type == "handoff.cancel":
                await service_handlers.handle_handoff_cancel(ws, account, ref)
            elif event_type == "session.close":
                await service_handlers.handle_session_close(ws, account, data, ref)
            elif event_type == "feedback.submit":
                clean_feedback = {k: v for k, v in data.items() if k in FEEDBACK_FIELDS}
                await collection("message_feedback").insert_one({**clean_feedback, "account_id": account.id})
                await manager.send(ws, ws_event("ack", domain, {"stored": True}))
            elif event_type == "agent.message":
                if domain == "sales":
                    await sales_handlers.handle_sales_agent_message(ws, account, data, ref)
                else:
                    await service_handlers.handle_service_agent_message(ws, account, data, ref)
            elif event_type in {"agent.accept", "agent.decline", "agent.transfer", "agent.close"}:
                await service_handlers.handle_agent_task_action(ws, account, event_type, data, ref)
            elif event_type == "review.claim":
                await sales_handlers.handle_review_claim(ws, account, ref)
            else:
                await manager.send(ws, ws_event("error", "system", {"code": "UNKNOWN_TYPE", "message": f"未知消息类型 {event_type}"}))
    except WebSocketDisconnect as err:
        logger.debug("suppressed %s: %s", type(err).__name__, err)
    finally:
        if in_flight:
            await cancel_all(list(in_flight.values()), CancelPolicy(drain=0.0, grace=0.2))
        try:
            await manager.disconnect(ws)
        except Exception as err:
            logger.debug("suppressed %s: %s", type(err).__name__, err)
