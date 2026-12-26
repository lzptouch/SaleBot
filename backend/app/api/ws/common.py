"""WebSocket 共享鉴权、安全打标与安全调用工具。"""

from __future__ import annotations

import json
import logging
from typing import Any

from fastapi import WebSocket
from starlette.websockets import WebSocketDisconnect, WebSocketDisconnected

from app.bootstrap.models import Account
from app.platform.audit.service import audit
from app.platform.identity.auth import cookie_names
from app.shared.config import settings
from app.shared.db import SessionLocal
from app.shared.metrics import inc
from app.shared.redis_client import redis_client
from app.shared.security.injection_detector import detect_injection
from app.shared.ws import manager, ws_event

logger = logging.getLogger("salebot.ws")

WS_EVENT_ROLES: dict[str, frozenset[str]] = {
    "agent.message": frozenset({"agent", "admin"}),
    "agent.accept": frozenset({"agent", "admin"}),
    "agent.decline": frozenset({"agent", "admin"}),
    "agent.transfer": frozenset({"agent", "admin"}),
    "agent.close": frozenset({"agent", "admin"}),
    "review.claim": frozenset({"reviewer", "admin"}),
}

FEEDBACK_FIELDS = frozenset({"message_id", "thread_id", "session_id", "rating", "comment"})


def _ws_role_allowed(event_type: str, roles: list[str]) -> bool:
    required = WS_EVENT_ROLES.get(event_type)
    return required is None or bool(required.intersection(roles))


async def tag_inbound_injection(account: Account, domain: str, text: str, ref: dict[str, Any]) -> bool:
    """入站提示词注入打标：写审计与指标，不阻断正常对话。"""
    if not settings.injection_tag_enabled or not text:
        return False
    try:
        report = detect_injection(text)
    except Exception:
        return False
    if not report.is_injection:
        return False
    inc("salebot_security_injection_total", {"action": "tagged", "domain": domain})
    resource_id = str(ref.get("thread_id") or ref.get("session_id") or account.id)
    await audit(
        account.id,
        account.primary_role,
        "injection.detected",
        "message",
        resource_id,
        after={
            "domain": domain,
            "score": report.score,
            "threshold": report.threshold,
            "categories": sorted({m.category for m in report.matches}),
            "decoded_hits": report.decoded_hits,
        },
    )
    return True


async def ws_account(ws: WebSocket) -> Account | None:
    sid_name, _ = cookie_names(ws.query_params.get("app"))
    sid = ws.cookies.get(sid_name) or ws.cookies.get("salebot_sid")
    account_id = ""
    if sid:
        raw = await redis_client.get(f"auth:sid:{sid}")
        if raw:
            data = json.loads(raw)
            if data.get("restricted"):
                return None
            account_id = data["account_id"]
    ticket = ws.query_params.get("ticket", "")
    if not account_id and ticket:
        key = f"auth:ws-ticket:{ticket}"
        account_id = await redis_client.get(key) or ""
        if account_id:
            await redis_client.delete(key)
    if not account_id:
        return None
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        return account if account and account.status == 1 else None


async def safe_call(ws: WebSocket, func, *args: Any) -> Any:
    try:
        return await func(*args)
    except (WebSocketDisconnect, WebSocketDisconnected):
        raise
    except Exception as exc:
        code = getattr(exc, "code", "INTERNAL_ERROR")
        message = getattr(exc, "message", str(exc))
        try:
            await manager.send(ws, ws_event("error", "system", {"code": code, "message": message}))
        except Exception as err:
            logger.debug("suppressed %s: %s", type(err).__name__, err)
        return None


