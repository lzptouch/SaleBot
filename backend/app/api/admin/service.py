from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.bootstrap.models import (
    Account,
    HandoffTask,
    ServiceMessage,
    ServiceSession,
)
from app.modules.service import assignment, delivery, help_center, service
from app.platform.audit.service import audit
from app.platform.identity.auth import require_permission
from app.platform.operations import service as operations
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok
from app.shared.ws import manager

router = APIRouter(prefix="/api/v1/admin", tags=["管理员端-客服"])


@router.get("/handoff/tasks")
async def handoff_tasks(domain: str = "", status: str = "", account: Account = Depends(require_permission("monitor:read"))):
    async with SessionLocal() as db:
        stmt = select(HandoffTask)
        if domain:
            stmt = stmt.where(HandoffTask.domain == domain)
        if status:
            stmt = stmt.where(HandoffTask.status == status)
        items = (await db.execute(stmt.order_by(HandoffTask.created_at.desc()).limit(200))).scalars().all()
        return ok([service.model_dict(x) for x in items])


@router.get("/handoff/tasks/{task_id}")
async def handoff_task_detail(task_id: str, account: Account = Depends(require_permission("monitor:read"))):
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task:
            raise DomainError("HANDOFF_NOT_FOUND", "任务不存在", 404)
        return ok(service.model_dict(task))


@router.post("/handoff/tasks/{task_id}/reassign")
async def handoff_reassign(task_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.transfer"))):
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task:
            raise DomainError("HANDOFF_NOT_FOUND", "任务不存在", 404)
        task.assignee_id = payload.get("target_id", "")
        if task.status == "queued":
            task.status = "assigned"
        if task.domain == "service":
            session = await db.get(ServiceSession, task.ref_id)
            if session:
                session.assignee_id = task.assignee_id
        await db.commit()
    await audit(account.id, "admin", "handoff.reassign", "handoff_task", task_id, after=payload)
    return ok(service.model_dict(task))


@router.get("/service/sessions/{session_id}")
async def service_session(session_id: str, account: Account = Depends(require_permission("service:session.read.all"))):
    session = await service.get_session(session_id)
    async with SessionLocal() as db:
        messages = (await db.execute(select(ServiceMessage).where(ServiceMessage.session_id == session_id).order_by(ServiceMessage.seq))).scalars().all()
    return ok({"session": service.model_dict(session), "messages": [service.model_dict(x) for x in messages]})


@router.post("/service/sessions/{session_id}/force-close")
async def force_close(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.close"))):
    return ok(await service.close_session(account, session_id, payload.get("reason", "管理员强制结束"), force=True))


@router.post("/service/sessions/{session_id}/return-ai")
async def return_session_to_ai(session_id: str, account: Account = Depends(require_permission("service:session.transfer"))):
    return ok(await service.return_to_ai(session_id, account))


@router.post("/service/sessions/{session_id}/transfer")
async def admin_transfer(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.transfer"))):
    session = await service.get_session(session_id)
    session.assignee_id = payload.get("target_id", "")
    async with SessionLocal() as db:
        db.add(session)
        await db.commit()
    await audit(account.id, "admin", "session.transfer", "service_session", session_id, after=payload)
    return ok(service.model_dict(session))


@router.post("/service/sessions/{session_id}/messages")
async def admin_send_service(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.write"))):
    session = await service.get_session(session_id)
    message = await service.append_message(session, "agent", account.id, payload.get("text", ""))
    await delivery.push_or_store(
        session.account_id,
        domain="service",
        ref_id=session_id,
        msg_id=message.id,
        content=message.content,
        message=service.model_dict(message),
        ref={"session_id": session_id},
    )
    await audit(account.id, "admin", "session.admin_message", "service_session", session_id)
    return ok(service.model_dict(message))


@router.get("/tickets")
async def tickets(status: str = "", account: Account = Depends(require_permission("ticket:read"))):
    return ok(await operations.list_tickets(account, admin=True, status=status))


@router.post("/tickets")
async def create_ticket(payload: dict[str, Any], account: Account = Depends(require_permission("ticket:create"))):
    return ok(service.model_dict(await operations.create_ticket(account, payload)))


@router.get("/tickets/sla-breaches")
async def ticket_sla_breaches(limit: int = 100, account: Account = Depends(require_permission("ticket:read"))):
    return ok(await operations.sla_breaches(limit))


@router.get("/tickets/{ticket_id}")
async def ticket_detail(ticket_id: str, account: Account = Depends(require_permission("ticket:read"))):
    return ok(await operations.ticket_detail(ticket_id, account, internal=True))


@router.patch("/tickets/{ticket_id}")
async def update_ticket(ticket_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("ticket:update"))):
    return ok(service.model_dict(await operations.update_ticket(ticket_id, account, payload)))


@router.post("/tickets/{ticket_id}/assign")
async def assign_ticket(ticket_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("ticket:assign"))):
    return ok(service.model_dict(await operations.update_ticket(ticket_id, account, {"assignee_id": payload.get("assignee_id", ""), "status": "assigned"})))


@router.post("/tickets/{ticket_id}/comments")
async def ticket_comment(ticket_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("ticket:update"))):
    return ok(await operations.add_ticket_comment(ticket_id, account, payload.get("content", ""), payload.get("visibility", "internal")))


@router.get("/csat/summary")
async def csat_summary(account: Account = Depends(require_permission("csat:read"))):
    return ok(await operations.csat_summary())


@router.get("/csat/responses")
async def csat_responses(account: Account = Depends(require_permission("csat:read"))):
    return ok((await operations.csat_summary())["items"])


@router.get("/monitor/dashboard")
async def monitor_dashboard(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await operations.dashboard())


@router.get("/monitor/online-agents")
async def monitor_agents(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await service.online_agents())


@router.get("/monitor/sessions")
async def monitor_sessions(account: Account = Depends(require_permission("monitor:read"))):
    async with SessionLocal() as db:
        items = (await db.execute(select(ServiceSession).order_by(ServiceSession.last_active.desc()).limit(100))).scalars().all()
        return ok([service.model_dict(x) for x in items])


@router.get("/monitor/sessions/{session_id}/messages")
async def monitor_messages(session_id: str, account: Account = Depends(require_permission("monitor:read"))):
    async with SessionLocal() as db:
        items = (await db.execute(select(ServiceMessage).where(ServiceMessage.session_id == session_id).order_by(ServiceMessage.seq))).scalars().all()
        return ok([service.model_dict(x) for x in items])


@router.get("/csat/agents/stats")
async def csat_agent_stats(account: Account = Depends(require_permission("csat:read"))):
    return ok(await operations.csat_agent_stats())


@router.get("/assignments")
async def assignments(result: str = "", limit: int = 50, account: Account = Depends(require_permission("monitor:read"))):
    return ok(await assignment.records(limit=limit, result=result))


@router.get("/assignments/stats")
async def assignment_stats(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await assignment.stats())


@router.get("/assignments/load")
async def assignment_load(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await assignment.load_overview())


@router.get("/assignments/strategy")
async def assignment_strategy(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await assignment.load_strategy())


@router.put("/assignments/strategy")
async def update_assignment_strategy(payload: dict[str, Any], account: Account = Depends(require_permission("service:session.transfer"))):
    result = await assignment.save_strategy(payload, account.id)
    await audit(account.id, "admin", "assignment.strategy_update", "system_config", assignment.STRATEGY_KEY, after=result)
    return ok(result)


@router.post("/assignments/{session_id}/reassign")
async def reassign_session(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.transfer"))):
    target_id = str(payload.get("target_id", "")).strip()
    if not target_id:
        raise DomainError("VALIDATION_ERROR", "target_id 必填", 422)
    result = await assignment.reassign(session_id, target_id, account)
    await manager.send_account(result["assignee_id"], {"type": "agent.assigned", "domain": "service", "data": result})
    await audit(account.id, "admin", "assignment.reassign", "service_session", session_id, after=result)
    return ok(result)


@router.get("/help/articles")
async def admin_help_articles(q: str = "", status: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("monitor:read"))):
    return ok(await help_center.list_articles(q=q, status=status, page=page, page_size=page_size))


@router.post("/help/articles")
async def create_help_article(payload: dict[str, Any], account: Account = Depends(require_permission("role:manage"))):
    return ok(await help_center.save_article(payload, account.id))


@router.patch("/help/articles/{article_id}")
async def update_help_article(article_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("role:manage"))):
    return ok(await help_center.save_article({**payload, "id": article_id}, account.id))


@router.delete("/help/articles/{article_id}")
async def delete_help_article(article_id: str, account: Account = Depends(require_permission("role:manage"))):
    return ok(await help_center.delete_article(article_id, account.id))


@router.get("/sla/policy")
async def get_sla_policy(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await help_center.get_sla_policy())


@router.put("/sla/policy")
async def update_sla_policy(payload: dict[str, Any], account: Account = Depends(require_permission("service:session.transfer"))):
    return ok(await help_center.save_sla_policy(payload, account.id))


@router.post("/sla/scan")
async def run_sla_scan(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await help_center.scan_sla())


@router.get("/service/quality-board")
async def sessions_quality_sorted(
    min_score: int = 0,
    limit: int = 50,
    account: Account = Depends(require_permission("monitor:read")),
):
    """已评分会话按质检分升序（差者优先）；支持最低分过滤（W2-1）。"""
    from app.bootstrap.models import ServiceSession

    limit = max(1, min(200, limit))
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(ServiceSession)
                .where(ServiceSession.quality.is_not(None))
                .order_by(ServiceSession.created_at.desc())
                .limit(500)
            )
        ).scalars().all()
    scored = [
        {"session_id": s.id, "account_id": s.account_id, "assignee_id": s.assignee_id, "quality": s.quality}
        for s in rows
        if isinstance(s.quality, dict) and int(s.quality.get("score", 0)) >= min_score
    ]
    scored.sort(key=lambda item: (item["quality"].get("score", 0), item["session_id"]))
    return ok({"items": scored[:limit], "total": len(scored)})


@router.get("/service/quality/{session_id}")
async def session_quality(session_id: str, account: Account = Depends(require_permission("monitor:read"))):
    """单会话质检评分（W2-1）；未评分返回 null。"""
    from app.bootstrap.models import ServiceSession

    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session:
            raise DomainError("NOT_FOUND", "会话不存在", 404)
        return ok({"session_id": session_id, "quality": session.quality})


@router.get("/service/efficiency")
async def service_efficiency(days: int = 7, account: Account = Depends(require_permission("monitor:read"))):
    """客服效率指标（W2-3）：FCR/首响/解决时长/CSAT + 按坐席切片。"""
    from app.modules.service.efficiency import compute_efficiency

    return ok(await compute_efficiency(days))


@router.get("/service/problem-clusters")
async def service_problem_clusters(days: int = 7, top_n: int = 10, account: Account = Depends(require_permission("monitor:read"))):
    """问题聚类 Top-N（W2-8）：意图优先 + 关键词规则兜底，含占比/解决时长/CSAT。"""
    from app.modules.service.clusters import build_clusters

    return ok(await build_clusters(days, top_n))
