from __future__ import annotations

import ast
import csv
import io
import operator
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, or_, select

from app.bootstrap.models import (
    Account,
    AuditLog,
    CartItem,
    CsatResponse,
    CsatSummary,
    CsatSurvey,
    CustomerProfile,
    DashboardSnapshot,
    HandoffTask,
    Note,
    OfflineMessage,
    Order,
    OrderItem,
    Product,
    SalesCandidate,
    ServiceMessage,
    ServiceSession,
    SystemConfig,
    SystemNotice,
    Ticket,
    TicketComment,
)
from app.modules.sales import phase
from app.modules.sales.service import thread_messages
from app.platform.audit.service import audit
from app.platform.compliance import service as compliance
from app.platform.evaluation import service as evaluation
from app.platform.identity.auth import account_public
from app.shared.db import SessionLocal, gen_id, iso_utc, utcnow, utcnow_iso
from app.shared.errors import DomainError
from app.shared.mongo import collection
from app.shared.rag import rag_service
from app.shared.serialization import model_dict
from app.shared.ws import manager, ws_event

TICKET_TRANSITIONS = {
    "open": {"assigned", "in_progress", "cancelled"},
    "assigned": {"in_progress", "cancelled"},
    "in_progress": {"resolved", "cancelled"},
    "resolved": {"closed", "reopened"},
    "closed": {"reopened"},
    "reopened": {"in_progress", "cancelled"},
    "cancelled": set(),
}
SLA_HOURS = {"critical": 2, "urgent": 4, "high": 8, "normal": 24, "low": 72}


async def create_ticket(account: Account, payload: dict[str, Any]) -> Ticket:
    title = str(payload.get("title", "")).strip()
    if not title:
        raise DomainError("VALIDATION_ERROR", "工单标题必填", 422)
    priority = payload.get("priority", "normal")
    ticket = Ticket(
        domain=payload.get("domain", "service"),
        ref_id=payload.get("ref_id", ""),
        account_id=account.id,
        type=payload.get("type", "inquiry"),
        title=title,
        content=payload.get("content", ""),
        created_by=account.id,
        priority=priority,
        sla_due_at=utcnow() + timedelta(hours=SLA_HOURS.get(priority, 24)),
    )
    async with SessionLocal() as db:
        db.add(ticket)
        await db.commit()
        await db.refresh(ticket)
    await audit(account.id, account.primary_role, "ticket.create", "ticket", ticket.id, after={"title": title})
    return ticket


async def list_tickets(account: Account, *, admin: bool = False, agent: bool = False, status: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(Ticket)
        if not admin and not agent:
            stmt = stmt.where(Ticket.account_id == account.id)
        elif agent:
            stmt = stmt.where(or_(Ticket.assignee_id == account.id, Ticket.created_by == account.id))
        if status:
            stmt = stmt.where(Ticket.status == status)
        result = await db.execute(stmt.order_by(Ticket.created_at.desc()).limit(200))
        return [model_dict(x) for x in result.scalars().all()]


async def ticket_detail(ticket_id: str, account: Account, *, internal: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        ticket = await db.get(Ticket, ticket_id)
        if not ticket:
            raise DomainError("TICKET_NOT_FOUND", "工单不存在", 404)
        if not internal and ticket.account_id != account.id:
            raise DomainError("FORBIDDEN", "不能访问他人工单", 403)
        comments = (await db.execute(select(TicketComment).where(TicketComment.ticket_id == ticket_id).order_by(TicketComment.created_at))).scalars().all()
        if not internal:
            comments = [c for c in comments if c.visibility == "public"]
        return {"ticket": model_dict(ticket), "comments": [model_dict(c) for c in comments]}


async def update_ticket(ticket_id: str, account: Account, payload: dict[str, Any]) -> Ticket:
    async with SessionLocal() as db:
        ticket = await db.get(Ticket, ticket_id)
        if not ticket:
            raise DomainError("TICKET_NOT_FOUND", "工单不存在", 404)
        if "assignee_id" in payload:
            ticket.assignee_id = payload["assignee_id"]
            if ticket.status == "open":
                ticket.status = "assigned"
        if "status" in payload:
            new_status = payload["status"]
            if new_status != ticket.status and new_status not in TICKET_TRANSITIONS.get(ticket.status, set()):
                raise DomainError("TICKET_INVALID_TRANSITION", f"不允许从 {ticket.status} 迁移到 {new_status}", 409)
            if new_status == "closed" and not (payload.get("resolution") or ticket.resolution):
                raise DomainError("VALIDATION_ERROR", "关闭工单必须填写结论", 422)
            ticket.status = new_status
            if new_status == "resolved":
                ticket.resolved_at = utcnow()
            if new_status == "closed":
                ticket.closed_at = utcnow()
        for key in ["priority", "resolution", "cancel_reason", "title", "content"]:
            if key in payload:
                setattr(ticket, key, payload[key])
        db.add(TicketComment(ticket_id=ticket_id, author_id=account.id, author_role=account.primary_role, content=f"状态更新为 {ticket.status}", visibility="internal"))
        await db.commit()
        await db.refresh(ticket)
    await audit(account.id, account.primary_role, "ticket.update", "ticket", ticket_id, after=payload)
    return ticket


async def add_ticket_comment(ticket_id: str, account: Account, content: str, visibility: str = "public") -> dict[str, Any]:
    if not content.strip():
        raise DomainError("VALIDATION_ERROR", "评论不能为空", 422)
    async with SessionLocal() as db:
        ticket = await db.get(Ticket, ticket_id)
        if not ticket:
            raise DomainError("TICKET_NOT_FOUND", "工单不存在", 404)
        if ticket.account_id != account.id and account.primary_role == "user":
            raise DomainError("FORBIDDEN", "不能评论他人工单", 403)
        if account.primary_role in {"agent", "admin"} and ticket.first_response_at is None:
            ticket.first_response_at = utcnow()
        comment = TicketComment(ticket_id=ticket_id, author_id=account.id, author_role=account.primary_role, content=content.strip(), visibility=visibility)
        db.add(comment)
        await db.commit()
        await db.refresh(comment)
        return model_dict(comment)


async def csat_invite(domain: str, ref_id: str, account: Account) -> dict[str, Any]:
    async with SessionLocal() as db:
        survey = await db.scalar(select(CsatSurvey).where(CsatSurvey.scene.in_([domain, "service"]), CsatSurvey.status == "active"))
        if not survey:
            survey = CsatSurvey(scene=domain)
            db.add(survey)
            await db.commit()
        return {"survey_id": survey.id, "title": survey.title, "domain": domain, "ref_id": ref_id, "invited": True}


async def submit_csat(account: Account, domain: str, ref_id: str, score: int, comment: str = "") -> dict[str, Any]:
    if not 1 <= score <= 5:
        raise DomainError("VALIDATION_ERROR", "评分必须是 1 到 5", 422)
    async with SessionLocal() as db:
        existing = await db.scalar(select(CsatResponse).where(CsatResponse.domain == domain, CsatResponse.ref_id == ref_id))
        if existing:
            raise DomainError("CSAT_DUPLICATE", "该会话已评价", 409)
        response = CsatResponse(domain=domain, ref_id=ref_id, account_id=account.id, score=score, comment=comment)
        db.add(response)
        await db.flush()
        db.add(CsatSummary(domain=domain, ref_id=ref_id, score=score, comment=comment, response_id=response.id))
        if domain == "service":
            session = await db.get(ServiceSession, ref_id)
            if session:
                if session.account_id != account.id:
                    raise DomainError("FORBIDDEN", "不能评价他人会话", 403)
                session.csat_response_id = response.id
        await db.commit()
        await db.refresh(response)
        return model_dict(response)


async def csat_summary() -> dict[str, Any]:
    async with SessionLocal() as db:
        count = await db.scalar(select(func.count()).select_from(CsatResponse))
        avg = await db.scalar(select(func.avg(CsatResponse.score)))
        recent = (await db.execute(select(CsatResponse).order_by(CsatResponse.created_at.desc()).limit(100))).scalars().all()
        return {"count": int(count or 0), "average": round(float(avg or 0), 2), "items": [model_dict(x) for x in recent]}


async def publish_notice(account: Account, payload: dict[str, Any]) -> dict[str, Any]:
    notice = SystemNotice(title=payload["title"], content=payload["content"], level=payload.get("level", "info"), created_by=account.id, published_at=utcnow())
    async with SessionLocal() as db:
        db.add(notice)
        await db.commit()
        await db.refresh(notice)
    from app.modules.mall import notify

    await notify.fanout_message(
        category="system",
        kind="notice",
        title=notice.title,
        content=notice.content,
        payload={"notice_id": notice.id, "level": notice.level},
        dedup_key=f"notice:{notice.id}",
    )
    await manager.broadcast(ws_event("notice", "system", model_dict(notice)))
    await audit(account.id, "admin", "notice.publish", "system_notice", notice.id)
    return model_dict(notice)


async def list_notices(*, all_notices: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(SystemNotice)
        if not all_notices:
            stmt = stmt.where(SystemNotice.status == "published")
        result = await db.execute(stmt.order_by(SystemNotice.created_at.desc()).limit(100))
        return [model_dict(x) for x in result.scalars().all()]


async def revoke_notice(account: Account, notice_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        notice = await db.get(SystemNotice, notice_id)
        if not notice:
            raise DomainError("NOTICE_NOT_FOUND", "公告不存在", 404)
        notice.status = "revoked"
        notice.revoked_at = utcnow()
        await db.commit()
    from app.modules.mall import notify

    await notify.revoke_by_dedup_key(f"notice:{notice_id}")
    await audit(account.id, "admin", "notice.revoke", "system_notice", notice_id)
    return {"id": notice_id, "status": "revoked"}


async def search_products(q: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(Product).where(Product.status == "on")
        if q:
            stmt = stmt.where(or_(Product.title.contains(q), Product.sku.contains(q), Product.category.contains(q)))
        result = await db.execute(stmt.limit(50))
        return [model_dict(x) for x in result.scalars().all()]


async def customer_detail(account_id: str, *, reveal_contact: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if not account:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        profile = await db.get(CustomerProfile, account_id)
        orders = (await db.execute(select(Order).where(Order.account_id == account_id).order_by(Order.created_at.desc()))).scalars().all()
        cart = (await db.execute(select(CartItem).where(CartItem.account_id == account_id))).scalars().all()
        return {"account": account_public(account, reveal_contact=reveal_contact), "profile": model_dict(profile) if profile else None, "orders": [model_dict(x) for x in orders], "cart": [model_dict(x) for x in cart]}


async def set_blacklist(account_id: str, actor: Account, reason: str = "", until: str = "") -> dict[str, Any]:
    if not reason.strip():
        raise DomainError("VALIDATION_ERROR", "拉黑必须填写原因", 422)
    until_at = utcnow() + timedelta(days=30)
    if until:
        try:
            parsed = datetime.fromisoformat(until.replace("Z", "+00:00"))
        except ValueError as exc:
            raise DomainError("VALIDATION_ERROR", "until 必须是 ISO 时间", 422) from exc
        until_at = parsed.astimezone(timezone.utc).replace(tzinfo=None) if parsed.tzinfo else parsed
        if until_at <= utcnow():
            raise DomainError("VALIDATION_ERROR", "until 必须晚于当前时间", 422)
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if not account:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        profile = await db.get(CustomerProfile, account_id)
        if not profile:
            profile = CustomerProfile(account_id=account_id)
            db.add(profile)
        profile.blacklist_until = until_at
        profile.blacklist_reason = reason.strip()
        await db.commit()
    await audit(actor.id, actor.primary_role, "customer.blacklist", "account", account_id, after={"reason": reason, "until": iso_utc(until_at)})
    return {"account_id": account_id, "blacklisted": True, "blacklist_until": iso_utc(until_at), "reason": reason.strip()}


async def clear_blacklist(account_id: str, actor: Account) -> dict[str, Any]:
    async with SessionLocal() as db:
        profile = await db.get(CustomerProfile, account_id)
        if not profile:
            return {"account_id": account_id, "blacklisted": False}
        profile.blacklist_until = None
        profile.blacklist_reason = ""
        await db.commit()
    await audit(actor.id, actor.primary_role, "customer.unblacklist", "account", account_id)
    return {"account_id": account_id, "blacklisted": False}


async def sla_breaches(limit: int = 100) -> list[dict[str, Any]]:
    now = utcnow()
    async with SessionLocal() as db:
        rows = (await db.execute(
            select(Ticket).where(
                Ticket.sla_due_at.is_not(None),
                Ticket.sla_due_at < now,
                Ticket.status.notin_(["resolved", "closed", "cancelled"]),
            ).order_by(Ticket.sla_due_at).limit(min(limit, 200))
        )).scalars().all()
        return [
            {
                **model_dict(ticket),
                "overdue_seconds": int((now - ticket.sla_due_at).total_seconds()),
                "sla_hours": SLA_HOURS.get(ticket.priority, 24),
            }
            for ticket in rows
        ]


async def replay_traces(limit: int = 20) -> list[dict[str, Any]]:
    pipeline = [
        {"$sort": {"created_at": -1}},
        {"$group": {
            "_id": "$ref_id",
            "domain": {"$first": "$domain"},
            "account_id": {"$first": "$account_id"},
            "events": {"$sum": 1},
            "last_event": {"$first": "$event_type"},
            "last_content": {"$first": "$content"},
            "last_at": {"$first": "$created_at"},
        }},
        {"$sort": {"last_at": -1}},
        {"$limit": min(limit, 100)},
    ]
    rows = await collection("memory_events").aggregate(pipeline).to_list(length=None)
    return [
        {
            "ref_id": row["_id"],
            "domain": row.get("domain", ""),
            "account_id": row.get("account_id", ""),
            "events": row.get("events", 0),
            "last_event": row.get("last_event", ""),
            "last_content": row.get("last_content", ""),
            "last_at": row.get("last_at", ""),
        }
        for row in rows
    ]


async def replay_steps(ref_id: str, limit: int = 200) -> dict[str, Any]:
    events = await collection("memory_events").find({"ref_id": ref_id}, {"_id": 0}).sort("created_at", 1).limit(min(limit, 500)).to_list(length=None)
    return {"ref_id": ref_id, "steps": events, "count": len(events)}


async def config_list() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        items = (await db.execute(select(SystemConfig).order_by(SystemConfig.category, SystemConfig.config_key))).scalars().all()
        return [{**model_dict(x), "config_value": "******" if x.is_sensitive else x.config_value} for x in items]


async def config_set(key: str, value: str, account: Account, expected_version: int | None = None) -> dict[str, Any]:
    async with SessionLocal() as db:
        config = await db.get(SystemConfig, key)
        if not config:
            config = SystemConfig(config_key=key, config_value=value, updated_by=account.id)
            db.add(config)
        else:
            if expected_version is not None and config.version != expected_version:
                raise DomainError("CONFIG_VERSION_CONFLICT", "配置版本已变化", 409)
            config.config_value = value
            config.updated_by = account.id
            config.version += 1
        await db.commit()
        await db.refresh(config)
    await audit(account.id, "admin", "config.update", "system_config", key, after={"value": "***" if config.is_sensitive else value})
    return model_dict(config)


async def dashboard() -> dict[str, Any]:
    async with SessionLocal() as db:
        users = await db.scalar(select(func.count()).select_from(Account).where(Account.primary_role == "user"))
        agents = await db.scalar(select(func.count()).select_from(Account).where(Account.primary_role == "agent"))
        reviewers = await db.scalar(select(func.count()).select_from(Account).where(Account.primary_role == "reviewer"))
        sessions = await db.scalar(select(func.count()).select_from(ServiceSession))
        active = await db.scalar(select(func.count()).select_from(ServiceSession).where(ServiceSession.status == "active"))
        candidates = await db.scalar(select(func.count()).select_from(SalesCandidate))
        pending = await db.scalar(select(func.count()).select_from(SalesCandidate).where(SalesCandidate.status.in_(["pending", "claimed"])))
        tickets = await db.scalar(select(func.count()).select_from(Ticket).where(Ticket.status != "closed"))
        csat = await db.scalar(select(func.avg(CsatResponse.score)))
        return {
            "users": users or 0, "agents": agents or 0, "reviewers": reviewers or 0,
            "service_sessions": sessions or 0, "active_sessions": active or 0,
            "candidates": candidates or 0, "pending_candidates": pending or 0,
            "open_tickets": tickets or 0, "avg_csat": round(float(csat or 0), 2),
            "ws": manager.stats(),
        }


async def report_trend() -> dict[str, Any]:
    data = await dashboard()
    return {"trend": [{"date": utcnow().date().isoformat(), "metrics": data}], "generated_at": utcnow_iso()}


async def report_export() -> str:
    data = await dashboard()
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["metric", "value"])
    for key, value in data.items():
        if isinstance(value, (int, float)):
            writer.writerow([key, value])
    return output.getvalue()


async def audit_logs(action: str = "", actor_id: str = "", limit: int = 200) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(AuditLog)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if actor_id:
            stmt = stmt.where(AuditLog.actor_id == actor_id)
        result = await db.execute(stmt.order_by(AuditLog.id.desc()).limit(limit))
        return [model_dict(x) for x in result.scalars().all()]


async def compliance_review(text: str, account: Account) -> dict[str, Any]:
    try:
        report = await compliance.classify_with_llm(text)
    except Exception as exc:
        raise DomainError("LLM_UNAVAILABLE", f"合规复核不可用: {exc}", 503) from exc
    result = {
        "review_id": gen_id("cr"),
        "text": text,
        **report,
        "created_by": account.id,
        "created_at": utcnow_iso(),
    }
    await collection("compliance_reviews").insert_one(result.copy())
    await audit(account.id, account.primary_role, "compliance.review", "compliance_review", result["review_id"], after={"verdict": report["verdict"]})
    return result


async def compliance_list() -> list[dict[str, Any]]:
    cursor = collection("compliance_reviews").find().sort("created_at", -1).limit(100)
    output = []
    async for doc in cursor:
        doc.pop("_id", None)
        output.append(doc)
    return output


async def compliance_stats() -> dict[str, Any]:
    items = await compliance_list()
    by_verdict: dict[str, int] = {}
    by_category: dict[str, int] = {}
    by_rule: dict[str, int] = {}
    for item in items:
        verdict = item.get("verdict", "pass")
        by_verdict[verdict] = by_verdict.get(verdict, 0) + 1
        for finding in item.get("findings", []):
            rule = finding.get("rule", "")
            category = finding.get("category", "")
            by_rule[rule] = by_rule.get(rule, 0) + 1
            by_category[category] = by_category.get(category, 0) + 1
    return {
        "total": len(items),
        "by_verdict": by_verdict,
        "by_rule": by_rule,
        "by_category": by_category,
        "pass": by_verdict.get("pass", 0),
        "review": by_verdict.get("review", 0),
        "blocked": by_verdict.get("block", 0),
        "rule_version": compliance.RULE_VERSION,
    }


def compliance_rules() -> list[dict[str, Any]]:
    return compliance.rules()


async def eval_judge(answer: str, account: Account, case_id: str = "") -> dict[str, Any]:
    result = {
        "id": gen_id("eval"),
        **(await evaluation.judge_with_llm(answer, case_id)),
        "judge": account.id,
        "created_at": utcnow_iso(),
    }
    await collection("eval_results").insert_one(result.copy())
    return result


async def eval_results() -> list[dict[str, Any]]:
    cursor = collection("eval_results").find().sort("created_at", -1).limit(100)
    output = []
    async for doc in cursor:
        doc.pop("_id", None)
        output.append(doc)
    return output


async def eval_history() -> dict[str, Any]:
    results = await eval_results()
    return {"aggregate": evaluation.aggregate(results), "recent": results[:20]}


async def sales_funnel() -> dict[str, Any]:
    total_threads = await collection("conversations").count_documents({})
    pipeline = [
        {"$match": {"type": "user_message"}},
        {"$group": {"_id": "$thread_id"}},
        {"$count": "engaged"},
    ]
    engaged_rows = await collection("sales_messages").aggregate(pipeline).to_list(length=1)
    engaged = engaged_rows[0]["engaged"] if engaged_rows else 0
    async with SessionLocal() as db:
        candidate_threads = await db.scalar(select(func.count(func.distinct(SalesCandidate.thread_id))))
        delivered_threads = await db.scalar(
            select(func.count(func.distinct(SalesCandidate.thread_id))).where(SalesCandidate.status == "delivered")
        )
        orders = await db.scalar(select(func.count()).select_from(Order).where(Order.status == "paid"))
        service_sessions = await db.scalar(select(func.count()).select_from(ServiceSession))
        handoff_threads = await db.scalar(select(func.count(func.distinct(HandoffTask.ref_id))))
        resolved_threads = await db.scalar(
            select(func.count(func.distinct(HandoffTask.ref_id))).where(HandoffTask.status == "resolved")
        )
        csat_threads = await db.scalar(select(func.count(func.distinct(CsatResponse.ref_id))))
        csat_avg = await db.scalar(select(func.avg(CsatResponse.score)))

    def with_rate(stages: list[dict[str, Any]]) -> list[dict[str, Any]]:
        for index, stage in enumerate(stages):
            if index == 0:
                stage["rate"] = 1.0 if stage["count"] else 0.0
            else:
                previous = stages[index - 1]["count"]
                stage["rate"] = round(stage["count"] / previous, 4) if previous else 0.0
        return stages

    sales_stages = with_rate([
        {"key": "sessions", "name": "会话创建", "count": total_threads},
        {"key": "engaged", "name": "有效咨询", "count": int(engaged or 0)},
        {"key": "candidates", "name": "产生候选", "count": int(candidate_threads or 0)},
        {"key": "delivered", "name": "候选投递", "count": int(delivered_threads or 0)},
    ])
    service_stages = with_rate([
        {"key": "sessions", "name": "客服会话", "count": int(service_sessions or 0)},
        {"key": "handoffs", "name": "转人工", "count": int(handoff_threads or 0)},
        {"key": "resolved", "name": "已解决", "count": int(resolved_threads or 0)},
        {"key": "csat", "name": "收到评价", "count": int(csat_threads or 0)},
    ])
    order_count = int(orders or 0)
    return {
        "sales": sales_stages,
        "service": service_stages,
        "orders": order_count,
        "order_conversion": round(order_count / max(1, int(candidate_threads or 0)), 4),
        "avg_csat": round(float(csat_avg or 0), 2),
        "generated_at": utcnow_iso(),
    }


async def privacy_export(account_id: str, *, actor: Account | None = None) -> dict[str, Any]:
    from app.modules.vision.models import ImageAnalysis


    customer = await customer_detail(account_id, reveal_contact=True)
    async with SessionLocal() as db:
        sessions = (await db.execute(select(ServiceSession).where(ServiceSession.account_id == account_id))).scalars().all()
        messages = (await db.execute(select(ServiceMessage).join(ServiceSession, ServiceMessage.session_id == ServiceSession.id).where(ServiceSession.account_id == account_id))).scalars().all()
        candidates = (await db.execute(select(SalesCandidate).where(SalesCandidate.account_id == account_id))).scalars().all()
        tickets = (await db.execute(select(Ticket).where(Ticket.account_id == account_id))).scalars().all()
        comments = (await db.execute(select(TicketComment).where(TicketComment.ticket_id.in_([t.id for t in tickets])))).scalars().all() if tickets else []
        csat = (await db.execute(select(CsatResponse).where(CsatResponse.account_id == account_id))).scalars().all()
        notes = (await db.execute(select(Note).where(Note.account_id == account_id))).scalars().all()
        images = (await db.execute(select(ImageAnalysis).where(ImageAnalysis.account_id == account_id))).scalars().all()
        offline = (await db.execute(select(OfflineMessage).where(OfflineMessage.account_id == account_id))).scalars().all()
    cursor = collection("sales_messages").find({"thread_id": f"customer:{account_id}"})
    sales_messages = []
    async for doc in cursor:
        doc.pop("_id", None)
        sales_messages.append(doc)
    memory_cursor = collection("memory_events").find({"account_id": account_id}, {"_id": 0})
    memory_events = await memory_cursor.to_list(length=500)
    from app.platform import memory


    memory_facts = await memory.facts(account_id, limit=100)
    unified_facts = await collection("unified_facts").find({"fans_id": account_id}, {"_id": 0}).to_list(length=200)
    if actor is not None:
        await audit(actor.id, actor.primary_role, "privacy.export", "account", account_id)
    return {
        "customer": customer,
        "service_sessions": [model_dict(x) for x in sessions],
        "service_messages": [model_dict(x) for x in messages],
        "sales_candidates": [model_dict(x) for x in candidates],
        "sales_messages": sales_messages,
        "tickets": [model_dict(x) for x in tickets],
        "ticket_comments": [model_dict(x) for x in comments],
        "csat_responses": [model_dict(x) for x in csat],
        "notes": [model_dict(x) for x in notes],
        "image_records": [model_dict(x) for x in images],
        "offline_messages": [model_dict(x) for x in offline],
        "memory_events": memory_events,
        "memory_facts": memory_facts,
        "unified_facts": unified_facts,
    }


async def privacy_erase(account_id: str, confirm_token: str, actor: Account) -> dict[str, Any]:
    from app.shared import privacy
    from app.shared.security import redis_client


    if confirm_token != f"ERASE:{account_id}":
        raise DomainError("PRIVACY_CONFIRM_REQUIRED", "确认令牌不正确", 409)
    thread_id = f"customer:{account_id}"
    if not privacy._HANDLERS:
        from app.bootstrap.purge import register_default_purge_handlers


        register_default_purge_handlers()

    # 平台侧事务：匿名化账号资料，清理工单、评价与内部笔记。
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if not account:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        session_ids = list((await db.execute(select(ServiceSession.id).where(ServiceSession.account_id == account_id))).scalars().all())
        account.email = None
        account.phone = None
        account.display_name = "已擦除用户"
        account.username = f"erased_{account.id[-8:]}"
        account.status = 0
        profile = await db.get(CustomerProfile, account_id)
        if profile:
            profile.nickname = "已擦除"
            profile.tags = []
            profile.remark = ""
        await db.execute(TicketComment.__table__.delete().where(TicketComment.ticket_id.in_(select(Ticket.id).where(Ticket.account_id == account_id))))
        await db.execute(Ticket.__table__.delete().where(Ticket.account_id == account_id))
        await db.execute(CsatResponse.__table__.delete().where(CsatResponse.account_id == account_id))
        note_filters = [Note.account_id == account_id, Note.author_id == account_id, Note.ref_id == thread_id]
        if session_ids:
            note_filters.append(Note.ref_id.in_(session_ids))
        await db.execute(Note.__table__.delete().where(or_(*note_filters)))
        await db.commit()

    # 各业务域（客服 / 销售 / 图像 / 记忆）独立清理自身数据与附件。
    domain_report = await privacy.run_purge_handlers(account_id)
    usage_res = await collection("llm_usage").delete_many({"account_id": account_id})
    mfa_deleted = int(await redis_client.delete(f"mfa:recovery:{account_id}") or 0)

    domain_report["llm_usage"] = usage_res.deleted_count + sum(item.get("llm_usage", 0) for item in domain_report.values() if isinstance(item, dict))
    domain_report["redis_keys"] = mfa_deleted + sum(item.get("redis_keys", 0) for item in domain_report.values() if isinstance(item, dict))
    domain_report["upload_files"] = {
        "deleted": sum((item.get("upload_files") or item.get("image_files") or {}).get("deleted", 0) for item in domain_report.values() if isinstance(item, dict)),
        "failed": sum((item.get("upload_files") or item.get("image_files") or {}).get("failed", 0) for item in domain_report.values() if isinstance(item, dict)),
    }
    await audit(actor.id, "admin", "privacy.erase", "account", account_id, after=domain_report)
    return {"account_id": account_id, "erased": True, "erased_memory": domain_report}


async def create_note(account: Account, payload: dict[str, Any]) -> dict[str, Any]:
    note = Note(domain=payload.get("domain", "service"), ref_id=payload["ref_id"], account_id=payload.get("account_id", ""), author_id=account.id, content=payload["content"], visibility="internal")
    async with SessionLocal() as db:
        db.add(note)
        await db.commit()
        await db.refresh(note)
        return model_dict(note)


async def list_notes(domain: str = "", ref_id: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(Note)
        if domain:
            stmt = stmt.where(Note.domain == domain)
        if ref_id:
            stmt = stmt.where(Note.ref_id == ref_id)
        result = await db.execute(stmt.order_by(Note.created_at.desc()).limit(100))
        return [model_dict(x) for x in result.scalars().all()]


def safe_calculate(expression: str) -> float:
    """只允许数字、括号与四则运算的 AST 求值，不执行任意 Python 表达式。"""
    operators = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
    tree = ast.parse(expression, mode="eval")

    def visit(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in operators:
            return operators[type(node.op)](visit(node.left), visit(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = visit(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        raise DomainError("VALIDATION_ERROR", "表达式只能包含数字与四则运算", 422)

    return visit(tree)


async def invoke_tool(name: str, arguments: dict[str, Any], account: Account) -> Any:
    from app.platform.operations.tools import execute_tool


    return await execute_tool(name, arguments, account)


async def _invoke_tool_impl(name: str, arguments: dict[str, Any], account: Account) -> Any:
    from app.modules.service import service
    from app.platform import memory


    if name == "calculator":
        expression = str(arguments.get("expression", ""))
        if not all(c in "0123456789+-*/(). " for c in expression):
            raise DomainError("VALIDATION_ERROR", "表达式只能包含数字与四则运算", 422)
        return {"result": safe_calculate(expression)}
    if name == "time_now":
        return {"now": utcnow_iso()}
    if name == "text_stats":
        text = str(arguments.get("text", ""))
        return {"chars": len(text), "words": len(text.split())}
    if name == "analyze_image":
        from app.modules.vision import service as image_svc
        from app.modules.vision.chat_ocr import UPLOAD_DIR, enrich_order_context

        files = arguments.get("files")
        file_path = str(arguments.get("file_path") or "").strip()
        urls = arguments.get("image_urls")
        b64s = arguments.get("data_base64")
        if file_path and not files:
            root = UPLOAD_DIR.resolve()
            target = (root / file_path).resolve()
            if not target.is_relative_to(root) or not target.is_file():
                raise DomainError("IMAGE_INPUT_EMPTY", "待分析图片不存在", 404)
            files = [(target.read_bytes(), target.name)]
        if isinstance(b64s, str) and b64s.strip():
            b64s = [b64s]
        if not files and not urls and not b64s:
            raise DomainError("VALIDATION_ERROR", "请提供 file_path、image_urls 或 data_base64", 422)
        result = await image_svc.analyze_common(
            account=account,
            files=files,
            image_urls=urls,
            base64_strings=b64s,
            message_id=arguments.get("message_id"),
            thread_id=arguments.get("thread_id"),
            prefilled={"user_text": arguments["user_text"]} if arguments.get("user_text") else None,
            source=str(arguments.get("source") or ("chat" if file_path else "tool")),
            call_llm=bool(arguments.get("call_llm", True)),
            dry_run=bool(arguments.get("dry_run", False)),
        )
        analysis = result.get("analysis") or {}
        order_context = await enrich_order_context(account, analysis.get("order_no")) if analysis.get("order_no") else None
        return {**result, "order_context": order_context}
    if name in {"product_search", "search_products"}:
        return {"items": await search_products(str(arguments.get("q", "")))}
    if name == "get_product_detail":
        product_id = str(arguments.get("product_id", ""))
        async with SessionLocal() as db:
            product = await db.get(Product, product_id) or await db.scalar(select(Product).where(Product.sku == product_id))
            if not product:
                raise DomainError("PRODUCT_NOT_FOUND", "商品不存在", 404)
            return model_dict(product)
    if name in {"get_my_orders", "get_order_detail", "get_my_cart", "profile_update", "session_timeline"}:
        target_id = str(arguments.get("account_id") or account.id)
        if target_id != account.id and account.primary_role not in {"admin", "agent"}:
            raise DomainError("FORBIDDEN", "不能查询他人的资料", 403)
        if name == "get_my_orders":
            async with SessionLocal() as db:
                rows = (await db.execute(select(Order).where(Order.account_id == target_id).order_by(Order.created_at.desc()))).scalars().all()
                return {"items": [model_dict(x) for x in rows]}
        if name == "get_my_cart":
            async with SessionLocal() as db:
                rows = (await db.execute(select(CartItem).where(CartItem.account_id == target_id))).scalars().all()
                return {"items": [model_dict(x) for x in rows]}
        if name == "get_order_detail":
            order_id = str(arguments.get("order_id", ""))
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)
                if not order or (order.account_id != target_id and account.primary_role not in {"admin", "agent"}):
                    raise DomainError("ORDER_NOT_FOUND", "订单不存在", 404)
                items = (await db.execute(select(OrderItem).where(OrderItem.order_id == order_id))).scalars().all()
                return {"order": model_dict(order), "items": [model_dict(x) for x in items]}
        if name == "profile_update":
            allowed = {"nickname", "remark", "tags", "vip_level"}
            updates = {k: v for k, v in arguments.items() if k in allowed}
            async with SessionLocal() as db:
                profile = await db.get(CustomerProfile, target_id)
                if not profile:
                    profile = CustomerProfile(account_id=target_id)
                    db.add(profile)
                for key, value in updates.items():
                    setattr(profile, key, value)
                await db.commit()
            await audit(account.id, account.primary_role, "tool.profile_update", "account", target_id, after=updates)
            return {"account_id": target_id, "updated": updates}
        ref_id = str(arguments.get("ref_id", ""))
        if ref_id.startswith("customer:"):
            return {"ref_id": ref_id, "messages": await thread_messages(ref_id, internal=True), "phase": await phase.history(ref_id)}
        session = await service.get_session(ref_id)
        if session.account_id != account.id and account.primary_role not in {"admin", "agent"}:
            raise DomainError("FORBIDDEN", "不能查看他人会话", 403)
        return {"session": service.model_dict(session), "messages": await service.session_messages(ref_id, account, agent=account.primary_role == "agent")}
    if name == "date_diff":
        start = datetime.fromisoformat(str(arguments.get("start", "")).replace("Z", "+00:00"))
        end = datetime.fromisoformat(str(arguments.get("end", "")).replace("Z", "+00:00"))
        seconds = (end - start).total_seconds()
        return {"seconds": int(seconds), "minutes": round(seconds / 60, 2), "hours": round(seconds / 3600, 2), "days": round(seconds / 86400, 2)}
    if name == "unit_convert":
        return _unit_convert(arguments)
    if name == "memory_recall":
        target = str(arguments.get("account_id") or account.id)
        if target != account.id and account.primary_role not in {"admin", "agent"}:
            raise DomainError("FORBIDDEN", "不能查询他人的记忆", 403)
        return {"items": await memory.recall(str(arguments.get("query", "")), account_id=target, limit=int(arguments.get("limit", 5)))}
    if name == "rag_query":
        from app.shared.rag import ExternalRagError


        try:
            return {"chunks": await rag_service.search(str(arguments.get("query", "")))}
        except ExternalRagError as exc:
            raise DomainError("RAG_UNAVAILABLE", str(exc), 503 if "RAG_BASE_URL" in str(exc) else 502) from exc
    if name == "create_quote":
        from app.modules.sales import actions as sales_actions


        return await sales_actions.create_quote(arguments, account)
    if name == "schedule_follow_up":
        from app.modules.sales import actions as sales_actions


        return await sales_actions.create_follow_up(arguments, account)
    if name == "book_meeting":
        from app.modules.sales import actions as sales_actions


        return await sales_actions.create_appointment(arguments, account)
    if name == "top_n":
        values = arguments.get("values", [])
        return {"items": sorted(values, reverse=True)[: int(arguments.get("n", 5))]}
    raise DomainError("TOOL_NOT_FOUND", "工具不存在", 404)


def _unit_convert(arguments: dict[str, Any]) -> dict[str, Any]:
    value = float(arguments.get("value", 0))
    source = str(arguments.get("from_unit", "")).lower()
    target = str(arguments.get("to_unit", "")).lower()
    groups = [
        {"mm": 0.001, "cm": 0.01, "m": 1.0, "km": 1000.0, "in": 0.0254, "ft": 0.3048},
        {"mg": 0.001, "g": 1.0, "kg": 1000.0, "lb": 453.59237},
        {"b": 1.0, "kb": 1024.0, "mb": 1024.0**2, "gb": 1024.0**3, "tb": 1024.0**4},
    ]
    if source in {"c", "f", "k"} and target in {"c", "f", "k"}:
        celsius = (value - 32) * 5 / 9 if source == "f" else value - 273.15 if source == "k" else value
        converted = celsius * 9 / 5 + 32 if target == "f" else celsius + 273.15 if target == "k" else celsius
        return {"value": converted, "from_unit": source, "to_unit": target}
    for group in groups:
        if source in group and target in group:
            return {"value": value * group[source] / group[target], "from_unit": source, "to_unit": target}
    raise DomainError("VALIDATION_ERROR", f"不支持的单位换算 {source} → {target}", 422)


async def csat_agent_stats() -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (await db.execute(
            select(CsatResponse.agent_id, func.count(), func.avg(CsatResponse.score))
            .where(CsatResponse.agent_id != "")
            .group_by(CsatResponse.agent_id)
            .order_by(func.avg(CsatResponse.score).desc())
        )).all()
        output = []
        for agent_id, count, avg_score in rows:
            agent = await db.get(Account, agent_id)
            output.append({
                "agent_id": agent_id,
                "display_name": agent.display_name if agent else agent_id,
                "count": int(count),
                "average": round(float(avg_score or 0), 2),
            })
        return output


async def report_period(period: str = "day") -> dict[str, Any]:
    now = utcnow()
    days = {"day": 1, "week": 7, "month": 30}.get(period)
    if not days:
        raise DomainError("VALIDATION_ERROR", "period 只能是 day / week / month", 422)
    start = now - timedelta(days=days)
    prev_start = start - timedelta(days=days)

    async def _counts(begin: datetime, end: datetime) -> dict[str, int]:
        async with SessionLocal() as db:
            sessions = await db.scalar(select(func.count()).select_from(ServiceSession).where(ServiceSession.created_at >= begin, ServiceSession.created_at < end))
            candidates = await db.scalar(select(func.count()).select_from(SalesCandidate).where(SalesCandidate.created_at >= begin, SalesCandidate.created_at < end))
            delivered = await db.scalar(select(func.count()).select_from(SalesCandidate).where(SalesCandidate.created_at >= begin, SalesCandidate.created_at < end, SalesCandidate.status == "delivered"))
            resolved = await db.scalar(select(func.count()).select_from(HandoffTask).where(HandoffTask.resolved_at >= begin, HandoffTask.resolved_at < end))
            csat_avg = await db.scalar(select(func.avg(CsatResponse.score)).where(CsatResponse.created_at >= begin, CsatResponse.created_at < end))
            return {
                "sessions": int(sessions or 0),
                "candidates": int(candidates or 0),
                "delivered": int(delivered or 0),
                "resolved": int(resolved or 0),
                "csat_avg": round(float(csat_avg or 0), 2),
            }

    current = await _counts(start, now)
    previous = await _counts(prev_start, start)
    bucket = now.date().isoformat()
    async with SessionLocal() as db:
        for key, value in current.items():
            existing = await db.scalar(
                select(DashboardSnapshot).where(
                    DashboardSnapshot.snapshot_type == period,
                    DashboardSnapshot.bucket_date == bucket,
                    DashboardSnapshot.metric_key == key,
                )
            )
            if existing:
                existing.metric_value = float(value)
            else:
                db.add(DashboardSnapshot(snapshot_type=period, bucket_date=bucket, metric_key=key, metric_value=float(value)))
        await db.commit()
    return {
        "period": period,
        "range": {"start": iso_utc(start), "end": iso_utc(now)},
        "current": current,
        "previous": previous,
        "delta": {k: round(current[k] - previous[k], 2) for k in current},
        "generated_at": iso_utc(now),
    }
