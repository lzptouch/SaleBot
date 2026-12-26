"""跨域公共转人工用例与排队超时补偿（客服域提供，销售域复用）。"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import Account, AssignmentRecord, HandoffEvent, HandoffTask, QueueEntry
from app.modules.service import assignment, help_center
from app.modules.service.pool import pool_service
from app.platform import memory
from app.platform.identity.auth import account_public
from app.shared.config import settings
from app.shared.db import SessionLocal, iso_utc, utcnow
from app.shared.serialization import model_dict
from app.shared.ws import manager, ws_event


async def create_handoff_task(
    domain: str,
    ref_id: str,
    account: Account,
    reason: str,
    *,
    risk_level: str = "",
    source: str = "user_request",
) -> HandoffTask:
    """创建跨域转人工任务（domain 为 service 或 sales），并按 SLA 策略计算首响截止时间。"""
    async with SessionLocal() as db:
        existing = await db.scalar(
            select(HandoffTask).where(
                HandoffTask.domain == domain,
                HandoffTask.ref_id == ref_id,
                HandoffTask.status.in_(["pending", "queued", "assigned", "accepted"]),
            )
        )
        if existing:
            return existing
        task = HandoffTask(
            domain=domain,
            ref_id=ref_id,
            account_id=account.id,
            reason=reason,
            source=source,
            risk_level=risk_level,
            status="queued",
            first_response_due_at=help_center.first_response_deadline(await help_center.get_sla_policy()),
        )
        db.add(task)
        await db.flush()
        db.add(QueueEntry(task_id=task.id, domain=domain, ref_id=ref_id))
        db.add(HandoffEvent(task_id=task.id, event_type="transfer_req", payload={"reason": reason}, operator_role=account.primary_role, operator_id=account.id))
        await db.commit()
        await db.refresh(task)
        return task


async def assign_next(task_id: str) -> HandoffTask:
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task or task.status != "queued":
            return task
        await pool_service.enqueue(task, await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id)))
        selected, scored, strategy_info = await assignment.select_agent()
        if not selected:
            await db.commit()
            return task
        mode = "confirm_accept" if settings.handoff_confirm_accept_enabled else "auto_accept"
        if not await pool_service.commit_assignment(task, selected, mode=mode):
            await db.commit()
            await db.refresh(task)
            return task
        await db.commit()
        await db.refresh(task)
        queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
        candidates_payload = [
            {
                "agent_id": item["agent_id"],
                "score": item["score"],
                "load": item["load"],
                "capacity": item["capacity"],
                "idle_seconds": item["idle_seconds"],
                "decline_count": item["decline_count"],
                "load_score": item["load_score"],
                "idle_score": item["idle_score"],
                "decline_score": item["decline_score"],
                "jitter": item["jitter"],
            }
            for item in scored
        ]
        db.add(AssignmentRecord(
            task_id=task.id,
            candidates=candidates_payload,
            scores={"weights": strategy_info["strategy"], "selected": selected.id, "selected_detail": candidates_payload[0] if candidates_payload else {}},
            policy_version=assignment.POLICY_VERSION,
            mode=mode,
            result="assigned" if mode == "confirm_accept" else "accepted",
            reason="加权打分分配，等待客服确认" if mode == "confirm_accept" else "加权打分自动分配",
        ))
        db.add(HandoffEvent(
            task_id=task.id,
            event_type="assigned" if mode == "confirm_accept" else "accepted",
            payload={"agent_id": selected.id, "auto": True, "mode": mode},
            operator_role="system",
            operator_id="",
        ))
        await db.commit()
    accept_deadline = iso_utc(queue.accept_deadline) if queue and queue.accept_deadline else None
    await manager.send_account(
        selected.id,
        ws_event(
            "agent.assigned",
            task.domain,
            {
                "task_id": task.id,
                "ref_id": task.ref_id,
                "mode": mode,
                "accept_deadline": accept_deadline,
                "intent": task.reason,
                "risk_level": task.risk_level,
            },
        ),
    )
    await manager.send_account(task.account_id, ws_event("agent.assigned", task.domain, {"task_id": task.id, "agent": account_public(selected)}))
    return task


async def scan_handoff_timeouts() -> dict[str, Any]:
    cutoff = utcnow() - timedelta(seconds=settings.handoff_timeout)
    expired: list[dict[str, str]] = []
    async with SessionLocal() as db:
        rows = (await db.execute(select(HandoffTask).where(HandoffTask.status == "queued"))).scalars().all()
        for task in rows:
            if not task.created_at or task.created_at > cutoff:
                continue
            task.status = "expired"
            queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
            if queue:
                queue.status = "timeout"
                queue.timeout_at = utcnow()
            expired.append({"task_id": task.id, "domain": task.domain, "ref_id": task.ref_id})
        await db.commit()
    for item in expired:
        await memory.record_event(
            domain=item["domain"],
            ref_id=item["ref_id"],
            account_id="",
            event_type="handoff_timeout",
            content=f"排队超过 {settings.handoff_timeout} 秒，任务已过期",
            payload=item,
            actor_role="system",
        )
    if expired:
        await manager.send_role("agent", ws_event("queue.timeout", "service", {"tasks": expired, "count": len(expired)}))
    return {"scanned": len(rows), "expired": len(expired)}


__all__ = ["assign_next", "create_handoff_task", "model_dict", "scan_handoff_timeouts"]
