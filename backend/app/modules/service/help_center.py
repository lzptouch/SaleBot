"""帮助中心文章与 SLA 首响/超时自动化。"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select

from app.bootstrap.models import HandoffEvent, HandoffTask, HelpArticle, SystemConfig, Ticket
from app.platform.audit.service import audit
from app.shared.db import SessionLocal, iso_utc, utcnow
from app.shared.errors import DomainError
from app.shared.metrics import inc
from app.shared.serialization import model_dict
from app.shared.ws import manager, ws_event

SLA_POLICY_KEY = "sla.policy"
DEFAULT_SLA_POLICY = {"first_response_minutes": 5, "handoff_resolve_minutes": 60}

DEFAULT_ARTICLES = [
    {
        "slug": "logistics-tracking",
        "title": "如何查询订单物流？",
        "category": "订单与物流",
        "summary": "在订单详情页查看物流单号与配送进度。",
        "content": "订单发货后，进入「我的订单」点击对应订单即可查看物流公司与运单号，也可凭运单号在快递公司官网跟踪。若超过 24 小时未更新，可提交工单或转人工客服核实。",
        "keywords": ["物流", "快递", "发货", "运单号"],
    },
    {
        "slug": "return-policy",
        "title": "7 天无理由退货规则",
        "category": "退换与退款",
        "summary": "商品签收后 7 天内支持无理由退货的条件与流程。",
        "content": "商品签收后 7 天内、不影响二次销售的情况下支持无理由退货；定制类商品不适用。退款将原路退回，到账时间以支付渠道为准。",
        "keywords": ["退货", "退款", "7 天", "无理由"],
    },
    {
        "slug": "plans-pricing",
        "title": "SaleBot 套餐价格与适用场景",
        "category": "产品与价格",
        "summary": "标准版、专业版与企业版的定位说明。",
        "content": "标准版 699 元适合个人与小团队；专业版 1999 元适合团队协作；企业版 8999 元支持私有化部署与定制。具体以订单页为准。",
        "keywords": ["价格", "套餐", "专业版", "企业版"],
    },
    {
        "slug": "human-handoff",
        "title": "如何转接人工客服？",
        "category": "服务指南",
        "summary": "在会话中一键转人工，复杂问题由专人跟进。",
        "content": "在销售顾问或在线客服页面点击「转人工」即可进入排队队列。投诉、退款争议或企业采购建议直接转人工处理。",
        "keywords": ["人工", "客服", "转接", "投诉"],
    },
]


async def get_sla_policy() -> dict[str, int]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, SLA_POLICY_KEY)
    if not row:
        return dict(DEFAULT_SLA_POLICY)
    try:
        raw = json.loads(row.config_value)
        return {
            "first_response_minutes": max(1, min(120, int(raw.get("first_response_minutes", 5)))),
            "handoff_resolve_minutes": max(5, min(720, int(raw.get("handoff_resolve_minutes", 60)))),
        }
    except (ValueError, TypeError):
        return dict(DEFAULT_SLA_POLICY)


async def save_sla_policy(payload: dict[str, Any], actor_id: str) -> dict[str, int]:
    policy = {
        "first_response_minutes": max(1, min(120, int(payload.get("first_response_minutes", 5)))),
        "handoff_resolve_minutes": max(5, min(720, int(payload.get("handoff_resolve_minutes", 60)))),
    }
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, SLA_POLICY_KEY)
        if row:
            row.config_value = json.dumps(policy, ensure_ascii=False)
            row.version += 1
            row.updated_by = actor_id
        else:
            db.add(SystemConfig(config_key=SLA_POLICY_KEY, config_value=json.dumps(policy, ensure_ascii=False), category="service", description="SLA 首响与解决时限"))
        await db.commit()
    await audit(actor_id, "admin", "sla.policy.update", "system_config", SLA_POLICY_KEY, after=policy)
    return policy


def _slugify(title: str) -> str:
    base = re.sub(r"[^\w\u4e00-\u9fa5-]+", "-", title.strip().lower()).strip("-")[:80] or "article"
    return f"{base}-{int(datetime.now().timestamp())}"


async def list_articles(*, q: str = "", category: str = "", status: str = "published", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    async with SessionLocal() as db:
        stmt = select(HelpArticle)
        if status:
            stmt = stmt.where(HelpArticle.status == status)
        if category:
            stmt = stmt.where(HelpArticle.category == category)
        if q.strip():
            like = f"%{q.strip()}%"
            stmt = stmt.where(or_(HelpArticle.title.like(like), HelpArticle.summary.like(like), HelpArticle.content.like(like)))
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(HelpArticle.updated_at.desc()).offset(max(0, page - 1) * page_size).limit(min(page_size, 50)))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            data.pop("content", None)
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def get_article(slug: str, *, count_view: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        article = await db.scalar(select(HelpArticle).where(HelpArticle.slug == slug))
        if not article:
            raise DomainError("HELP_ARTICLE_NOT_FOUND", "帮助文章不存在", 404)
        if count_view and article.status == "published":
            article.view_count += 1
            await db.commit()
        return model_dict(article)


async def save_article(payload: dict[str, Any], actor_id: str) -> dict[str, Any]:
    title = str(payload.get("title", "")).strip()
    content = str(payload.get("content", "")).strip()
    if not title or not content:
        raise DomainError("VALIDATION_ERROR", "文章标题与正文必填", 422)
    status = payload.get("status") if payload.get("status") in {"draft", "published"} else "published"
    async with SessionLocal() as db:
        article_id = str(payload.get("id") or "")
        article = await db.get(HelpArticle, article_id) if article_id else None
        if article is None:
            slug = str(payload.get("slug") or _slugify(title)).strip()
            if await db.scalar(select(HelpArticle).where(HelpArticle.slug == slug)):
                slug = _slugify(title)
            article = HelpArticle(slug=slug, created_by=actor_id, title=title, content=content)
            db.add(article)
        else:
            article.title = title
            article.content = content
        article.category = str(payload.get("category") or "通用").strip() or "通用"
        article.summary = str(payload.get("summary") or "").strip()[:500]
        article.keywords = [str(x).strip() for x in (payload.get("keywords") or []) if str(x).strip()][:10]
        article.status = status
        await db.commit()
        await db.refresh(article)
    await audit(actor_id, "admin", "help.article.save", "help_article", article.id, after={"title": title})
    return model_dict(article)


async def delete_article(article_id: str, actor_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        article = await db.get(HelpArticle, article_id)
        if not article:
            raise DomainError("HELP_ARTICLE_NOT_FOUND", "帮助文章不存在", 404)
        await db.delete(article)
        await db.commit()
    await audit(actor_id, "admin", "help.article.delete", "help_article", article_id)
    return {"deleted": True}


async def article_feedback(slug: str, helpful: bool) -> dict[str, Any]:
    async with SessionLocal() as db:
        article = await db.scalar(select(HelpArticle).where(HelpArticle.slug == slug, HelpArticle.status == "published"))
        if not article:
            raise DomainError("HELP_ARTICLE_NOT_FOUND", "帮助文章不存在", 404)
        if helpful:
            article.helpful_count += 1
            await db.commit()
    return {"slug": slug, "helpful_count": article.helpful_count if helpful else 0}


async def scan_sla() -> dict[str, int]:
    now = utcnow()
    handoff_breaches = 0
    ticket_breaches = 0
    async with SessionLocal() as db:
        handoffs = (
            await db.execute(
                select(HandoffTask).where(
                    HandoffTask.status.in_(["queued", "pending", "assigned", "accepted"]),
                    HandoffTask.first_response_at.is_(None),
                    HandoffTask.first_response_due_at.is_not(None),
                    HandoffTask.first_response_due_at < now,
                    HandoffTask.sla_breached_at.is_(None),
                )
            )
        ).scalars().all()
        for task in handoffs:
            task.sla_breached_at = now
            db.add(HandoffEvent(task_id=task.id, event_type="sla_first_response_breach", payload={"due_at": iso_utc(task.first_response_due_at)}, operator_role="system"))
            handoff_breaches += 1
        tickets = (
            await db.execute(
                select(Ticket).where(
                    Ticket.status.notin_(["resolved", "closed", "cancelled"]),
                    Ticket.sla_due_at.is_not(None),
                    Ticket.sla_due_at < now,
                    Ticket.sla_breached_at.is_(None),
                )
            )
        ).scalars().all()
        for ticket in tickets:
            ticket.sla_breached_at = now
            ticket_breaches += 1
        await db.commit()
    for task in handoffs:
        inc("salebot_sla_breaches_total", {"target": "handoff"})
        await manager.send_role("agent", ws_event("sla.alert", task.domain, {"task_id": task.id, "ref_id": task.ref_id, "kind": "first_response", "overdue_seconds": int((now - task.first_response_due_at).total_seconds())}))
    for ticket in tickets:
        inc("salebot_sla_breaches_total", {"target": "ticket"})
        await manager.send_role("agent", ws_event("sla.alert", "ticket", {"ticket_id": ticket.id, "kind": "resolve", "title": ticket.title}))
        await manager.send_role("admin", ws_event("sla.alert", "ticket", {"ticket_id": ticket.id, "kind": "resolve", "title": ticket.title}))
    return {"handoff_breaches": handoff_breaches, "ticket_breaches": ticket_breaches}


def first_response_deadline(policy: dict[str, int]) -> datetime:
    return utcnow() + timedelta(minutes=policy["first_response_minutes"])


