"""WebSocket 销售域事件处理器。"""

from __future__ import annotations

from typing import Any

from fastapi import WebSocket

from app.api.ws.common import safe_call, tag_inbound_injection
from app.bootstrap.models import Account
from app.modules.sales import service as sales
from app.shared.ws import manager, ws_event


async def handle_sales_message(ws: WebSocket, account: Account, data: dict[str, Any], ref: dict[str, Any]) -> None:
    text = data.get("text", "")
    await tag_inbound_injection(account, "sales", text, ref)
    result = await safe_call(ws, sales.send_sales_message, account, text, ref.get("request_message_id", ""))
    if result:
        candidate = result["candidate"]
        await manager.send(ws, ws_event("ack", "sales", {"status": candidate["status"], "candidate_id": candidate["candidate_id"], "request_message_id": candidate.get("request_message_id")}))
        if candidate["status"] not in {"delivered", "approved"}:
            await manager.send(ws, ws_event("candidate.pending", "sales", {"candidate_id": candidate["candidate_id"], "status": candidate["status"]}))


async def handle_sales_handoff(ws: WebSocket, account: Account, ref: dict[str, Any]) -> None:
    thread_id = ref.get("thread_id") or f"customer:{account.id}"
    if thread_id != f"customer:{account.id}" and "admin" not in account.roles:
        await manager.send(ws, ws_event("error", "system", {"code": "FORBIDDEN", "message": "不能操作他人的销售会话"}))
        return
    result = await safe_call(ws, sales.create_sales_handoff, account, thread_id)
    if result:
        await manager.send(ws, ws_event("handoff.updated", "sales", result))


async def handle_sales_agent_message(ws: WebSocket, account: Account, data: dict[str, Any], ref: dict[str, Any]) -> None:
    result = await safe_call(ws, sales.send_sales_agent_message, account, ref.get("thread_id", ""), data.get("text", ""))
    if result:
        await manager.send(ws, ws_event("message.final", "sales", {"message": result}, ref=ref))


async def handle_review_claim(ws: WebSocket, account: Account, ref: dict[str, Any]) -> None:
    result = await safe_call(ws, sales.claim_candidate, ref.get("candidate_id", ""), account)
    if result:
        await manager.send(ws, ws_event("candidate.pending", "review", result))
