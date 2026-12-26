from __future__ import annotations

import json
import logging
from typing import Any

from app.bootstrap.models import AuditLog
from app.shared import outbox
from app.shared.config import settings
from app.shared.db import SessionLocal
from app.shared.metrics import inc

logger = logging.getLogger("salebot.audit")

EVENT_AUDIT_FORWARD = "audit.forward"


def get_sinks() -> list[str]:
    """审计推送目标（AUDIT_FORWARD_SINKS）：JSON 数组或逗号分隔；空 = 不推送。"""
    raw = settings.audit_forward_sinks.strip()
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return [str(u).strip() for u in parsed if str(u).strip()] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return [u.strip() for u in raw.split(",") if u.strip()]


async def _post_sink(url: str, payload: dict[str, Any]) -> None:
    """向单个 sink POST 审计事件；失败抛异常以触发 outbox 重试。"""
    import httpx

    async with httpx.AsyncClient(timeout=5.0) as client:
        response = await client.post(url, json=payload)
        response.raise_for_status()


async def forward_audit_event(payload: dict[str, Any]) -> None:
    """outbox 消费 handler：逐个 sink 推送，任一失败抛错重试（全部成功才 done）。"""
    for url in get_sinks():
        try:
            await _post_sink(url, payload)
        except Exception as exc:  # noqa: BLE001 - 由 outbox 退避重试
            inc("salebot_audit_forward_total", {"status": "error"})
            logger.warning("audit forward to %s failed: %s", url, exc)
            raise
        else:
            inc("salebot_audit_forward_total", {"status": "ok"})


async def audit(
    actor_id: str,
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: str = "",
    before: Any = None,
    after: Any = None,
    trace_id: str = "",
) -> None:
    async with SessionLocal() as db:
        log = AuditLog(
            actor_id=actor_id,
            actor_role=actor_role,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            before_data=before,
            after_data=after,
            trace_id=trace_id,
        )
        db.add(log)
        await db.commit()
        await db.refresh(log)
        audit_id = log.id
    # W5-3：旁路发 outbox（异常安全、不阻断主链路），消费 job 异步推送 sinks
    await outbox.publish_safe(
        EVENT_AUDIT_FORWARD,
        {
            "audit_id": audit_id,
            "actor_id": actor_id,
            "actor_role": actor_role,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "trace_id": trace_id,
        },
        dedup_key=f"audit-{audit_id}",
    )


# handler 随模块导入注册（消费 job 由调度循环驱动，见 shared.outbox）
outbox.register_handler(EVENT_AUDIT_FORWARD, forward_audit_event)
