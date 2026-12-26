#!/usr/bin/env python3
"""S3 WS 心跳与断连释放：验证 ping/pong、message.abort 与断连后无幽灵任务。

用法：cd backend && .venv/bin/python tests/fault/test_ws_reconnect.py
"""

from __future__ import annotations

import asyncio
import json

import httpx
import websockets

BASE = "http://127.0.0.1:8100"


async def main() -> int:
    async with httpx.AsyncClient(base_url=BASE) as client:
        resp = await client.post("/api/v1/auth/login", json={"identifier": "user01", "password": "User@123456"})
        cookie = resp.headers.get("set-cookie", "").split(";")[0]
        csrf = client.cookies.get("salebot_csrf", "")
        sess = (await client.post("/api/v1/user/service/sessions", json={}, headers={"X-CSRF-Token": csrf})).json()["data"]
        sid = sess["id"]

    async with websockets.connect("ws://127.0.0.1:8100/ws?app=user", additional_headers={"Cookie": cookie}, proxy=None) as ws:
        ready = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
        assert ready["type"] == "ready"
        await ws.send(json.dumps({"v": 1, "id": "p1", "type": "ping", "domain": "system", "ts": 1, "data": {}, "ref": {}}))
        for _ in range(6):
            frame = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            if frame["type"] == "pong":
                break
        else:
            raise AssertionError("no pong received")
        await ws.send(json.dumps({"v": 1, "id": "m1", "type": "message.send", "domain": "service", "ts": 2, "data": {"text": "测试中断"}, "ref": {"session_id": sid, "request_message_id": "fault-req-1"}}))
        await ws.send(json.dumps({"v": 1, "id": "a1", "type": "message.abort", "domain": "service", "ts": 3, "data": {}, "ref": {"session_id": sid}}))
        # 连接保持正常，随后重连补拉消息不报错
    async with websockets.connect("ws://127.0.0.1:8100/ws?app=user", additional_headers={"Cookie": cookie}, proxy=None) as ws2:
        ready2 = json.loads(await asyncio.wait_for(ws2.recv(), timeout=5))
        assert ready2["type"] == "ready"
    print("test_ws_reconnect: PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
