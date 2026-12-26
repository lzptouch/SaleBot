from __future__ import annotations

from typing import Any

from app.bootstrap.models import AuditLog
from app.shared.db import SessionLocal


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
        db.add(
            AuditLog(
                actor_id=actor_id,
                actor_role=actor_role,
                action=action,
                resource_type=resource_type,
                resource_id=resource_id,
                before_data=before,
                after_data=after,
                trace_id=trace_id,
            )
        )
        await db.commit()
