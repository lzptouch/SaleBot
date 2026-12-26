from __future__ import annotations

import asyncio
import time
import uuid
from collections import defaultdict
from typing import Any

from fastapi import WebSocket


class ConnectionManager:
    def __init__(self) -> None:
        self._by_account: dict[str, set[WebSocket]] = defaultdict(set)
        self._by_role: dict[str, set[WebSocket]] = defaultdict(set)
        self._meta: dict[WebSocket, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def connect(self, ws: WebSocket, account_id: str, roles: list[str]) -> None:
        await ws.accept()
        async with self._lock:
            self._by_account[account_id].add(ws)
            for role in roles:
                self._by_role[role].add(ws)
            self._meta[ws] = {"account_id": account_id, "roles": roles, "connected_at": time.time()}

    async def disconnect(self, ws: WebSocket) -> None:
        async with self._lock:
            meta = self._meta.pop(ws, None)
            if not meta:
                return
            self._by_account[meta["account_id"]].discard(ws)
            for role in meta["roles"]:
                self._by_role[role].discard(ws)

    async def send(self, ws: WebSocket, payload: dict[str, Any]) -> bool:
        try:
            await ws.send_json(payload)
            return True
        except Exception:
            await self.disconnect(ws)
            return False

    async def send_account(self, account_id: str, payload: dict[str, Any]) -> int:
        sockets = list(self._by_account.get(account_id, set()))
        results = await asyncio.gather(*(self.send(ws, payload) for ws in sockets), return_exceptions=True)
        return sum(1 for x in results if x is True)

    async def send_role(self, role: str, payload: dict[str, Any]) -> int:
        sockets = list(self._by_role.get(role, set()))
        results = await asyncio.gather(*(self.send(ws, payload) for ws in sockets), return_exceptions=True)
        return sum(1 for x in results if x is True)

    async def broadcast(self, payload: dict[str, Any]) -> int:
        sockets = list(self._meta)
        results = await asyncio.gather(*(self.send(ws, payload) for ws in sockets), return_exceptions=True)
        return sum(1 for x in results if x is True)

    def stats(self) -> dict[str, Any]:
        return {
            "connections": len(self._meta),
            "accounts": len([k for k, v in self._by_account.items() if v]),
            "by_role": {role: len(sockets) for role, sockets in self._by_role.items() if sockets},
        }

    def online_account_ids(self) -> set[str]:
        return {account_id for account_id, sockets in self._by_account.items() if sockets}


manager = ConnectionManager()


def ws_event(event_type: str, domain: str = "system", data: Any = None, **extra: Any) -> dict[str, Any]:
    return {
        "v": 1,
        "id": f"evt_{uuid.uuid4().hex[:16]}",
        "type": event_type,
        "domain": domain,
        "ts": int(time.time() * 1000),
        "data": data if data is not None else {},
        **extra,
    }
