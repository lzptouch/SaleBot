"""WebSocket 客服域事件处理器（含流式生成、取消与坐席任务操作）。"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect

from app.api.ws.common import safe_call, tag_inbound_injection
from app.bootstrap.models import Account
from app.modules.service import service
from app.shared.cancellation import CancelPolicy, cancel_all
from app.shared.ws import manager, ws_event

logger = logging.getLogger("salebot.ws.service")


def _make_delta(ws: WebSocket, session_id: str):
    async def _delta(content: str) -> None:
        await manager.send(ws, ws_event("message.delta", "service", {"content": content}, ref={"session_id": session_id}))
    return _delta


async def _run_service(ws: WebSocket, account: Account, session_id: str, req_id: str, user_text: str) -> None:
    try:
        result = await safe_call(ws, service.request_service_message, account, session_id, user_text, _make_delta(ws, session_id), None, req_id)
        if not result:
            return
        await manager.send(ws, ws_event("ack", "service", {"status": result["status"]}, ref={"session_id": session_id}))
        if result.get("status") == "handoff_required":
            await manager.send(ws, ws_event("handoff.updated", "service", result.get("task"), ref={"session_id": session_id}))
        message = result.get("message")
        if message and result.get("status") in {"succeeded", "handoff_required"}:
            if result.get("status") == "handoff_required":
                # 流式已出 token 但命中合规/转人工：下发替换帧清空预览，再以 final 收尾
                await manager.send(ws, ws_event("message.replaced", "service", {"message": message, "content": message.get("content", "")}, ref={"session_id": session_id}))
            await manager.send(ws, ws_event("message.final", "service", {"message": message, "citations": result.get("citations", []), "cards": result.get("cards", [])}, ref={"session_id": session_id}))
    except (WebSocketDisconnect, asyncio.CancelledError):
        raise
    except Exception as err:
        logger.debug("suppressed %s: %s", type(err).__name__, err)


async def handle_service_message(ws: WebSocket, account: Account, data: dict[str, Any], ref: dict[str, Any], in_flight: dict[str, asyncio.Task[Any]]) -> None:
    session_id = ref.get("session_id") or data.get("session_id", "")
    await tag_inbound_injection(account, "service", data.get("text", ""), {**ref, "session_id": session_id})
    if not session_id:
        session = await service.create_session(account)
        session_id = session.id
    await manager.send(ws, ws_event("typing", "service", {}, ref={"session_id": session_id}))
    req_id = str(ref.get("request_message_id") or data.get("request_message_id") or "")
    gen_task = asyncio.create_task(_run_service(ws, account, session_id, req_id, data.get("text", "")))
    in_flight[session_id] = gen_task
    gen_task.add_done_callback(lambda _t, sid=session_id: in_flight.pop(sid, None))


async def handle_message_abort(ws: WebSocket, data: dict[str, Any], ref: dict[str, Any], in_flight: dict[str, asyncio.Task[Any]]) -> None:
    sid = ref.get("session_id") or data.get("session_id", "")
    task = in_flight.get(sid)
    if task and not task.done():
        await cancel_all([task], CancelPolicy(drain=0.0, grace=0.3))
        await manager.send(ws, ws_event("message.final", "service", {"aborted": True}, ref={"session_id": sid}))


async def handle_message_resume(ws: WebSocket, account: Account, ref: dict[str, Any]) -> None:
    messages = await safe_call(ws, service.session_messages, ref.get("session_id", ""), account)
    if messages is not None:
        await manager.send(ws, ws_event("message.final", "service", {"messages": messages}, ref=ref))


async def handle_service_handoff(ws: WebSocket, account: Account, ref: dict[str, Any]) -> None:
    session = await service.get_session(ref.get("session_id", ""))
    result = await safe_call(ws, service.create_handoff, session, account, "user_request")
    if result:
        await manager.send(ws, ws_event("handoff.updated", "service", result))


async def handle_handoff_cancel(ws: WebSocket, account: Account, ref: dict[str, Any]) -> None:
    result = await safe_call(ws, service.cancel_handoff, account, ref.get("session_id", ""))
    if result:
        await manager.send(ws, ws_event("handoff.updated", "service", result))


async def handle_session_close(ws: WebSocket, account: Account, data: dict[str, Any], ref: dict[str, Any]) -> None:
    result = await safe_call(ws, service.close_session, account, ref.get("session_id", ""), data.get("reason", "用户结束"))
    if result:
        await manager.send(ws, ws_event("session.closed", "service", result))


async def handle_service_agent_message(ws: WebSocket, account: Account, data: dict[str, Any], ref: dict[str, Any]) -> None:
    result = await safe_call(ws, service.send_agent_message, account, ref.get("session_id", ""), data.get("text", ""))
    if result:
        await manager.send(ws, ws_event("message.final", "service", {"message": result}, ref=ref))


async def handle_agent_task_action(ws: WebSocket, account: Account, event_type: str, data: dict[str, Any], ref: dict[str, Any]) -> None:
    if event_type == "agent.accept":
        result = await safe_call(ws, service.accept_task, account, ref.get("task_id", ""))
        if result:
            await manager.send(ws, ws_event("handoff.updated", result["domain"], result))
    elif event_type == "agent.decline":
        result = await safe_call(ws, service.decline_task, account, ref.get("task_id", ""))
        if result:
            await manager.send(ws, ws_event("handoff.updated", "service", result))
    elif event_type == "agent.transfer":
        result = await safe_call(ws, service.transfer_task, account, ref.get("task_id", ""), data.get("target_id", ""))
        if result:
            await manager.send(ws, ws_event("handoff.updated", "service", result))
    elif event_type == "agent.close":
        result = await safe_call(ws, service.resolve_task, account, ref.get("task_id", ""), data.get("resolution", "已解决"))
        if result:
            await manager.send(ws, ws_event("handoff.updated", result["domain"], result))
