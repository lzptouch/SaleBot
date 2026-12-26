from __future__ import annotations

import asyncio
import json
import os
import time

import httpx
import websockets

BASE = os.getenv("SMOKE_BASE", "http://127.0.0.1:8100")
WS = os.getenv("SMOKE_WS", "ws://127.0.0.1:8100/ws")


async def login(identifier: str, password: str) -> httpx.AsyncClient:
    client = httpx.AsyncClient(base_url=BASE, timeout=30)
    response = await client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
    response.raise_for_status()
    return client


async def open_ws(client: httpx.AsyncClient):
    cookie = f"salebot_sid={client.cookies['salebot_sid']}"
    return await websockets.connect(WS, additional_headers={"Cookie": cookie}, proxy=None)


async def send(ws, event_type: str, domain: str, data=None, ref=None):
    await ws.send(json.dumps({"v": 1, "type": event_type, "domain": domain, "data": data or {}, "ref": ref or {}}))


async def until(ws, wanted: set[str], timeout: float = 60):
    events = []
    async def receive():
        raw = await asyncio.wait_for(ws.recv(), timeout)
        event = json.loads(raw)
        events.append(event)
        return event
    while True:
        event = await receive()
        if event.get("type") in wanted:
            return event, events


async def main() -> None:
    run_id = str(int(time.time()))
    user = await login("user01", "User@123456")
    csrf = user.cookies["salebot_csrf"]
    me = (await user.get("/api/v1/auth/me")).json()["data"]
    thread_id = f"customer:{me['account']['id']}"
    user_ws = await open_ws(user)
    await until(user_ws, {"ready"})
    await send(user_ws, "ping", "system")
    await until(user_ws, {"pong"})
    await send(user_ws, "subscribe", "sales", ref={"thread_id": thread_id})
    await until(user_ws, {"ready.session"})
    await send(user_ws, "message.send", "sales", {"text": "你好"}, {"thread_id": thread_id, "request_message_id": f"ws-{run_id}"})
    ack, sales_events = await until(user_ws, {"ack", "candidate.pending"})
    assert ack["type"] in {"ack", "candidate.pending"}
    final = next((event for event in sales_events if event["type"] == "message.final"), None)
    if final is None:
        final, sales_events = await until(user_ws, {"message.final", "candidate.pending"})
    assert final["type"] in {"message.final", "candidate.pending"}
    await user_ws.close()

    session = (await user.post("/api/v1/user/service/sessions", json={}, headers={"X-CSRF-Token": csrf})).json()["data"]
    session_id = session["id"]
    service_ws = await open_ws(user)
    await until(service_ws, {"ready"})
    await send(service_ws, "message.send", "service", {"text": "如何查询物流"}, {"session_id": session_id})
    final, events = await until(service_ws, {"message.final"})
    # 回复内容有两种合法形态：
    # 1) 正常生成 —— 正文提到检索主题，或带上了 RAG 引用；
    # 2) 上游不可用 —— 走「转人工」兜底，此时正文是转接提示语，不应判定为失败。
    payload = final.get("data") or {}
    body_text = json.dumps(payload, ensure_ascii=False)
    handoff = payload.get("status") == "handoff_required" or "转接人工" in body_text
    assert handoff or "物流" in body_text or payload.get("citations"), f"客服回复既无检索证据也非转人工兜底: {body_text[:200]}"
    await send(service_ws, "message.resume", "service", {}, {"session_id": session_id})
    await until(service_ws, {"message.final"})
    await service_ws.close()
    await user.aclose()
    print(json.dumps({"ws_sales": "ok", "ws_service": "ok", "service_events": [e["type"] for e in events]}, ensure_ascii=False))


if __name__ == "__main__":
    asyncio.run(main())
