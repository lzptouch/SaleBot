from __future__ import annotations

import asyncio
import random
import re
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select, update

from app.bootstrap.models import Account, SalesCandidate
from app.modules.sales import phase as phase_engine
from app.modules.sales.graph import sales_graph
from app.modules.service import delivery, handoff
from app.platform import memory
from app.platform.audit.service import audit
from app.platform.identity.auth import account_public
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.metrics import inc
from app.shared.mongo import collection
from app.shared.serialization import json_value, model_dict
from app.shared.ws import manager, ws_event

__all__ = ["json_value", "model_dict"]

AUTO_PHASES = {"ACQUISITION", "TRUST_BUILDING", "INITIAL_CONVERSION"}
AUTO_BLOCKED_INTENTS = {"complaint", "refund", "price_commitment", "legal", "human"}


_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?86[-\s]?)?(1[3-9]\d)[-\s]?(\d{4})[-\s]?(\d{4})(?!\d)")
_EMAIL_PATTERN = re.compile(r"\b([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]{0,62}(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def mask_contact_text(text: Any) -> Any:
    """对自由文本中的手机号与邮箱做掩码（用于审核员只读视图，不改写库内原文）。"""
    if not isinstance(text, str) or not text:
        return text
    masked = _PHONE_PATTERN.sub(r"\1****\3", text)
    return _EMAIL_PATTERN.sub(r"\1***\2", masked)


def mask_candidate_view(data: dict[str, Any]) -> dict[str, Any]:
    masked = dict(data)
    for key in ("content", "edited_content", "final_content"):
        if masked.get(key):
            masked[key] = mask_contact_text(masked[key])
    return masked


def mask_message_view(doc: dict[str, Any]) -> dict[str, Any]:
    masked = dict(doc)
    if masked.get("content"):
        masked["content"] = mask_contact_text(masked["content"])
    return masked


async def ensure_thread(account: Account) -> dict[str, Any]:
    thread_id = f"customer:{account.id}"
    now = datetime.now(UTC).isoformat()
    await collection("conversations").update_one(
        {"thread_id": thread_id},
        {"$setOnInsert": {"thread_id": thread_id, "account_id": account.id, "created_at": now, "status": "active", "phase": "ACQUISITION"},
         "$set": {"updated_at": now, "display_name": account.display_name}},
        upsert=True,
    )
    return {"thread_id": thread_id, "account_id": account.id}


async def append_sales_message(thread_id: str, msg_type: str, content: str, **extra: Any) -> dict[str, Any]:
    msg = {
        "msg_id": gen_id("msg"),
        "thread_id": thread_id,
        "type": msg_type,
        "content": content,
        "created_at": datetime.now(UTC).isoformat(),
        **extra,
    }
    await collection("sales_messages").insert_one(msg)
    msg.pop("_id", None)
    await collection("conversations").update_one(
        {"thread_id": thread_id},
        {"$set": {"last_message_at": msg["created_at"], "last_message": content[:100], "updated_at": msg["created_at"]}},
    )
    return msg


async def list_threads(account_id: str = "", limit: int = 50) -> list[dict[str, Any]]:
    query = {"account_id": account_id} if account_id else {}
    cursor = collection("conversations").find(query).sort("updated_at", -1).limit(limit)
    result = []
    async for doc in cursor:
        doc.pop("_id", None)
        if account_id:
            doc["unread_count"] = await sales_unread_count(account_id)
        result.append(doc)
    return result


async def mark_thread_read(thread_id: str, account_id: str) -> dict[str, Any]:
    """用户读取销售会话后推进已读游标。"""
    if thread_id != f"customer:{account_id}":
        raise DomainError("FORBIDDEN", "不能操作他人的销售会话", 403)
    now_iso = datetime.now(UTC).isoformat()
    await collection("conversations").update_one(
        {"thread_id": thread_id, "account_id": account_id},
        {"$set": {"user_last_read_at": now_iso}},
    )
    return {"thread_id": thread_id, "user_last_read_at": now_iso, "unread_count": 0}


async def sales_unread_count(account_id: str) -> int:
    """统计销售会话中客服/AI 发给用户的未读消息数。"""
    thread_id = f"customer:{account_id}"
    conv = await collection("conversations").find_one({"thread_id": thread_id, "account_id": account_id})
    if not conv:
        return 0
    read_at = conv.get("user_last_read_at") or ""
    query: dict[str, Any] = {
        "thread_id": thread_id,
        "type": {"$in": ["ai_sent", "human_sent", "system"]},
    }
    if read_at:
        query["created_at"] = {"$gt": read_at}
    return int(await collection("sales_messages").count_documents(query))


async def thread_messages(thread_id: str, *, internal: bool = False, limit: int = 100, mask_contacts: bool = False) -> list[dict[str, Any]]:
    # 先取最新 limit 条，再反转为时间正序，避免历史超过 limit 后新消息被截断。
    cursor = collection("sales_messages").find({"thread_id": thread_id}).sort("created_at", -1).limit(limit)
    docs = await cursor.to_list(length=None)
    result = []
    for doc in reversed(docs):
        doc.pop("_id", None)
        if not internal and doc["type"] not in {"user_message", "image_message", "ai_sent", "human_sent", "system"}:
            continue
        result.append(mask_message_view(doc) if mask_contacts else doc)
    return result


def auto_decision(result: dict[str, Any], candidate: SalesCandidate, daily_count: int) -> tuple[bool, dict[str, Any]]:
    snapshot = {
        "status": result.get("status"),
        "risk_level": result.get("risk_level"),
        "compliance": result.get("compliance"),
        "phase": result.get("phase"),
        "intent": result.get("intent"),
        "length": len(candidate.content),
        "daily_count": daily_count,
        "validation_status": result.get("validation_status"),
    }
    compliance = result.get("compliance") or {}
    allowed = all([
        settings.auto_approve,
        result.get("status") == "succeeded",
        str(result.get("risk_level", "")).lower() == "low",
        not compliance.get("blocked", False),
        not compliance.get("needs_review", False),
        not compliance.get("findings"),
        result.get("validation_status") == "valid",
        result.get("phase") in AUTO_PHASES,
        result.get("intent") not in AUTO_BLOCKED_INTENTS,
        10 <= len(candidate.content) <= 800,
        daily_count < settings.auto_daily_limit,
    ])
    return allowed, snapshot


async def deliver_candidate(candidate: SalesCandidate, content: str, reviewer: str) -> dict[str, Any]:
    existing = await collection("sales_messages").find_one({"thread_id": candidate.thread_id, "candidate_id": candidate.candidate_id, "type": "ai_sent"})
    created = existing is None
    if existing:
        message = existing
        message.pop("_id", None)
    else:
        message = await append_sales_message(
            candidate.thread_id,
            "ai_sent",
            content,
            candidate_id=candidate.candidate_id,
            reviewed_by=reviewer,
            approval_mode=candidate.approval_mode,
            citations=candidate.citations or [],
        )
    await delivery.push_or_store(
        candidate.account_id,
        domain="sales",
        ref_id=candidate.thread_id,
        msg_id=message["msg_id"],
        content=content,
        message=message,
        ref={"thread_id": candidate.thread_id},
    )
    if created:
        await memory.record_event(
            domain="sales",
            ref_id=candidate.thread_id,
            account_id=candidate.account_id,
            event_type="ai_sent",
            content=content,
            payload={"candidate_id": candidate.candidate_id, "reviewed_by": reviewer, "approval_mode": candidate.approval_mode},
            actor_role="agent",
        )
        await memory.refresh_summary(domain="sales", ref_id=candidate.thread_id, account_id=candidate.account_id)
    return message


async def attempt_candidate_delivery(candidate_id: str, *, force: bool = False) -> bool:
    """单实例内的候选投递尝试：成功标记 delivered，失败记录退避时间供调度器补投。"""
    from app.shared.security import redis_client


    lock_key = f"salebot:delivery:lock:{candidate_id}"
    if not await redis_client.set(lock_key, "1", ex=60, nx=True):
        return False
    try:
        async with SessionLocal() as db:
            candidate = await db.get(SalesCandidate, candidate_id)
            if not candidate or candidate.status != "approved" or candidate.delivered_message_id:
                return False
            if candidate.delivery_attempts and candidate.delivery_attempts >= settings.candidate_delivery_max_attempts and not force:
                return False
            content = candidate.final_content or candidate.content
            reviewer = candidate.reviewed_by or "system:auto"
            try:
                message = await deliver_candidate(candidate, content, reviewer)
            except Exception as exc:  # noqa: BLE001 - 投递失败转后台补投
                attempts = (candidate.delivery_attempts or 0) + 1
                backoff = min(3600, 60 * (2 ** min(attempts - 1, 6)))
                await db.execute(
                    update(SalesCandidate)
                    .where(SalesCandidate.candidate_id == candidate_id)
                    .values(
                        delivery_attempts=attempts,
                        delivery_error=str(exc)[:500],
                        next_retry_at=utcnow() + timedelta(seconds=backoff),
                    )
                )
                await db.commit()
                inc("salebot_sales_delivery_failures_total", {"status": candidate.approval_mode or "unknown"})
                return False
            await db.execute(
                update(SalesCandidate)
                .where(SalesCandidate.candidate_id == candidate_id)
                .values(
                    status="delivered",
                    delivered_message_id=message["msg_id"],
                    delivered_at=utcnow(),
                    final_content=content,
                    delivery_error="",
                    next_retry_at=None,
                )
            )
            await db.commit()
            return True
    finally:
        await redis_client.delete(lock_key)


async def reconcile_undelivered_candidates(limit: int = 20) -> dict[str, int]:
    now = utcnow()
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(SalesCandidate.candidate_id)
                .where(
                    SalesCandidate.status == "approved",
                    SalesCandidate.delivered_message_id == "",
                    SalesCandidate.delivery_attempts < settings.candidate_delivery_max_attempts,
                    or_(SalesCandidate.next_retry_at.is_(None), SalesCandidate.next_retry_at <= now),
                )
                .order_by(SalesCandidate.created_at)
                .limit(limit)
            )
        ).scalars().all()
    delivered = 0
    for candidate_id in rows:
        if await attempt_candidate_delivery(candidate_id):
            delivered += 1
    return {"scanned": len(rows), "delivered": delivered}


async def redeliver_candidate(candidate_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate:
            raise DomainError("CANDIDATE_NOT_FOUND", "候选不存在", 404)
        if candidate.status == "delivered":
            return {"candidate_id": candidate_id, "status": "delivered", "idempotent": True}
        if candidate.status != "approved":
            raise DomainError("CANDIDATE_NOT_DELIVERED", "只有已批准候选可以补投", 409)
        candidate.delivery_attempts = 0
        candidate.next_retry_at = None
        await db.commit()
    ok_delivery = await attempt_candidate_delivery(candidate_id, force=True)
    return {"candidate_id": candidate_id, "delivered": ok_delivery, "status": "delivered" if ok_delivery else "approved"}


async def send_sales_message(
    account: Account,
    text: str,
    request_message_id: str = "",
    image: dict[str, Any] | None = None,
    content_security_verified: bool = False,
) -> dict[str, Any]:
    request_message_id = request_message_id or gen_id("req")
    raw_text = text
    async with SessionLocal() as db:
        existing = await db.scalar(select(SalesCandidate).where(SalesCandidate.request_message_id == request_message_id))
        if existing:
            return {
                "candidate": model_dict(existing),
                "candidate_id": existing.candidate_id,
                "thread_id": existing.thread_id,
                "status": existing.status,
                "idempotent": True,
            }
    if not content_security_verified:
        from app.modules.mall import content_security

        if await content_security.enabled():
            thread_id = f"customer:{account.id}"
            await content_security.require_text(
                account.id,
                raw_text,
                business_type="sales_message",
                business_id=thread_id,
            )
            if image:
                check = await content_security.submit_image_check(
                    account.id,
                    str(image.get("url") or ""),
                    business_type="sales_message",
                    business_id=thread_id,
                    context={
                        "account_id": account.id,
                        "thread_id": thread_id,
                        "text": raw_text,
                        "image": image,
                        "request_message_id": request_message_id,
                    },
                )
                if check["status"] == "risky":
                    raise DomainError(
                        "WECHAT_CONTENT_REJECTED",
                        "图片未通过安全校验，请更换后重试；如有疑问请联系客服",
                        422,
                        {"check_id": check.get("id", "")},
                    )
                if check["status"] == "review":
                    raise DomainError(
                        "WECHAT_CONTENT_REVIEW_REQUIRED",
                        "图片需要人工复核，暂时无法发送；如有疑问请联系客服",
                        409,
                        {"check_id": check.get("id", "")},
                    )
                if check["status"] == "error":
                    raise DomainError("WECHAT_CONTENT_UNAVAILABLE", "图片内容安全检查暂不可用，请稍后重试", 502)
                if check["status"] != "pass":
                    return {
                        "status": "moderation_pending",
                        "pending": True,
                        "message": None,
                        "thread_id": thread_id,
                        "security": {
                            "id": check.get("id", ""),
                            "status": check.get("status", ""),
                            "trace_id": check.get("trace_id", ""),
                            "mock": bool(check.get("mock")),
                        },
                    }
    if image:
        from app.modules.vision.chat_ocr import image_context_text


        text = image_context_text(image, text)
    if not text.strip():
        raise DomainError("VALIDATION_ERROR", "消息不能为空", 422)
    thread = await ensure_thread(account)
    current_phase = await phase_engine.phase_of(thread["thread_id"])
    user_message = await append_sales_message(
        thread["thread_id"],
        "image_message" if image else "user_message",
        text,
        request_message_id=request_message_id,
        account_id=account.id,
        **({"attachments": [{"url": image["url"], "mime": image["mime"], "filename": image["filename"]}], "ocr_text": image.get("ocr_text", ""), "display_text": text.split("\n【图片类型】")[0]} if image else {}),
    )
    await memory.record_event(
        domain="sales",
        ref_id=thread["thread_id"],
        account_id=account.id,
        event_type="user_message",
        content=text,
        payload={"request_message_id": request_message_id},
        actor_role="user",
    )
    memory_context = await memory.context_for(account.id, ref_id=thread["thread_id"], query_text=text)
    result = await sales_graph.ainvoke({
        "text": text,
        "account_id": account.id,
        "thread_id": thread["thread_id"],
        "current_phase": current_phase,
        "memory_context": memory_context,
        "image_analysis": image or {},
    })
    transition = await phase_engine.record_transition(
        thread["thread_id"],
        current_phase,
        result.get("phase", current_phase),
        reason=f"intent:{result.get('intent', 'general')}",
        source="graph",
        target=result.get("phase_target", ""),
        account_id=account.id,
    )
    await memory.apply_llm_facts(account.id, result.get("facts", []), source=f"sales:{request_message_id}")
    failed = result.get("status") == "failed"
    candidate_content = result.get("generated_answer") or "AI 服务暂时不可用，该消息已进入人工审核队列，请人工跟进。"
    async with SessionLocal() as db:
        start = utcnow().replace(hour=0, minute=0, second=0, microsecond=0)
        daily_count = await db.scalar(
            select(func.count()).select_from(SalesCandidate).where(
                SalesCandidate.account_id == account.id,
                SalesCandidate.approval_mode == "auto",
                SalesCandidate.created_at >= start,
            )
        )
        candidate = SalesCandidate(
            thread_id=thread["thread_id"],
            account_id=account.id,
            persona_id=result.get("persona_id", ""),
            persona_reason=result.get("persona_reason", ""),
            content=candidate_content,
            status="pending",
            risk_level="high" if failed else result.get("risk_level", ""),
            compliance={**(result.get("compliance") or {}), **({"llm_error": result.get("error_detail", "")} if failed else {})},
            citations=result.get("citations") or [],
            request_message_id=request_message_id,
            prompt_version=result.get("prompt_ref") or "",
        )
        if candidate.compliance.get("blocked"):
            candidate.status = "rejected"
            candidate.reject_reason = "合规规则判定拦截"
        db.add(candidate)
        await db.flush()
        allowed, snapshot = auto_decision(result, candidate, int(daily_count or 0))
        candidate.auto_rule_snapshot = snapshot
        candidate.auto_rule = "low_risk_v1"
        if candidate.status != "rejected" and allowed:
            candidate.status = "approved"
            candidate.approval_mode = "auto"
            candidate.reviewed_by = "system:auto"
            candidate.reviewed_at = utcnow()
            candidate.auto_approved_at = utcnow()
            candidate.qa_sample = daily_count == 0 or random.random() < settings.auto_sample_rate
        await db.commit()
        await db.refresh(candidate)
    await memory.record_event(
        domain="sales",
        ref_id=thread["thread_id"],
        account_id=account.id,
        event_type="candidate_created",
        content=candidate.content,
        payload={
            "candidate_id": candidate.candidate_id,
            "status": candidate.status,
            "risk_level": candidate.risk_level,
            "phase": result.get("phase", current_phase),
        },
        actor_role="system",
    )
    delivery_pending = False
    if candidate.status == "approved":
        delivered_ok = await attempt_candidate_delivery(candidate.candidate_id)
        async with SessionLocal() as db:
            await db.refresh(candidate)
        delivery_pending = not delivered_ok
        await audit(account.id, "user", "candidate.auto_approve", "sales_candidate", candidate.candidate_id, after=snapshot)
    else:
        await manager.send_role("reviewer", ws_event("review.new", "review", {"candidate_id": candidate.candidate_id, "status": candidate.status}))
    await memory.refresh_summary(domain="sales", ref_id=thread["thread_id"], account_id=account.id)
    return {
        "candidate": model_dict(candidate),
        "candidate_id": candidate.candidate_id,
        "thread_id": candidate.thread_id,
        "delivery_pending": delivery_pending,
        "status": candidate.status,
        "message": user_message,
        "phase": transition["phase"],
        "phase_changed": transition["changed"],
    }


async def list_candidates(status: str = "", risk: str = "", persona: str = "", approval_mode: str = "", q: str = "", limit: int = 100, *, mask_contacts: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(SalesCandidate)
        if status:
            stmt = stmt.where(SalesCandidate.status == status)
        if risk:
            stmt = stmt.where(SalesCandidate.risk_level == risk)
        if persona:
            stmt = stmt.where(SalesCandidate.persona_id == persona)
        if approval_mode:
            stmt = stmt.where(SalesCandidate.approval_mode == approval_mode)
        if q:
            stmt = stmt.where(SalesCandidate.content.contains(q))
        result = await db.execute(stmt.order_by(SalesCandidate.created_at.desc()).limit(min(limit, 200)))
        rows = [model_dict(x) for x in result.scalars().all()]
        return [mask_candidate_view(x) for x in rows] if mask_contacts else rows


async def candidate_detail(candidate_id: str, *, mask_contacts: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate:
            raise DomainError("CANDIDATE_NOT_FOUND", "候选不存在", 404)
        account = await db.get(Account, candidate.account_id)
    candidate_view = model_dict(candidate)
    return {
        "candidate": mask_candidate_view(candidate_view) if mask_contacts else candidate_view,
        "account": account_public(account, reveal_contact=False) if account else None,
        "messages": await thread_messages(candidate.thread_id, internal=True, mask_contacts=mask_contacts),
    }


async def claim_candidate(candidate_id: str, reviewer: Account) -> dict[str, Any]:
    now = utcnow()
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate:
            raise DomainError("CANDIDATE_NOT_FOUND", "候选不存在", 404)
        if candidate.status not in {"pending", "claimed"}:
            raise DomainError("CANDIDATE_ALREADY_REVIEWED", "候选已处理", 409)
        if candidate.status == "claimed" and candidate.lease_until and candidate.lease_until > now and candidate.claimed_by != reviewer.id:
            raise DomainError("CANDIDATE_CLAIMED", "候选已被他人认领", 409)
        candidate.status = "claimed"
        candidate.claimed_by = reviewer.id
        candidate.claimed_at = now
        candidate.lease_until = now + timedelta(seconds=settings.candidate_lease)
        await db.commit()
        await db.refresh(candidate)
        return model_dict(candidate)


async def release_candidate(candidate_id: str, reviewer: Account) -> dict[str, Any]:
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate or candidate.claimed_by != reviewer.id:
            raise DomainError("CANDIDATE_LEASE_LOST", "候选未由你认领", 409)
        candidate.status = "pending"
        candidate.claimed_by = ""
        candidate.claimed_at = None
        candidate.lease_until = None
        await db.commit()
        await db.refresh(candidate)
        return model_dict(candidate)


def can_review(candidate: Any, reviewer: Account, now: datetime) -> tuple[bool, str]:
    """审核通过权限判定（纯函数）：本人持有效租约、未认领，或管理员代审。"""
    if candidate.approval_mode == "auto":
        return False, "CANDIDATE_ALREADY_REVIEWED"
    if candidate.status not in {"pending", "claimed", "approved"}:
        return False, "CANDIDATE_ALREADY_REVIEWED"
    if candidate.status == "claimed" and candidate.claimed_by:
        if "admin" in (reviewer.roles or []):
            return True, ""
        if candidate.claimed_by == reviewer.id and candidate.lease_until and candidate.lease_until > now:
            return True, ""
        return False, "CANDIDATE_CLAIMED"
    return True, ""


async def approve_candidate(candidate_id: str, reviewer: Account, edited_content: str = "") -> dict[str, Any]:
    now = utcnow()
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate:
            raise DomainError("CANDIDATE_NOT_FOUND", "候选不存在", 404)
        if candidate.status == "delivered":
            return model_dict(candidate)
        allowed, code = can_review(candidate, reviewer, now)
        if not allowed:
            message = "候选已被他人认领或租约已过期" if code == "CANDIDATE_CLAIMED" else "候选已处理或为自动通过记录"
            raise DomainError(code, message, 409)
        content = edited_content.strip() or candidate.content
        if not content:
            raise DomainError("VALIDATION_ERROR", "候选内容为空", 422)
        result = await db.execute(
            update(SalesCandidate).where(
                SalesCandidate.candidate_id == candidate_id,
                SalesCandidate.status.in_(["pending", "claimed"]),
                or_(
                    SalesCandidate.claimed_by == "",
                    SalesCandidate.claimed_by == reviewer.id,
                    True if "admin" in (reviewer.roles or []) else False,
                ),
            ).values(
                status="approved", edited_content=edited_content or None, final_content=content,
                reviewed_by=reviewer.id, reviewed_at=now, approval_mode="human",
                claimed_by=reviewer.id, lease_until=None,
            )
        )
        if result.rowcount == 0:
            raise DomainError("CANDIDATE_CLAIMED", "候选已被他人认领或状态已变更", 409)
        await db.commit()
    delivered_ok = await attempt_candidate_delivery(candidate_id)
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
    await audit(reviewer.id, reviewer.primary_role, "candidate.approve", "sales_candidate", candidate_id, after={"edited": bool(edited_content), "delivered": delivered_ok})
    return model_dict(candidate)


async def reject_candidate(candidate_id: str, reviewer: Account, reason: str) -> dict[str, Any]:
    if len(reason.strip()) < 2:
        raise DomainError("VALIDATION_ERROR", "驳回原因必填", 422)
    async with SessionLocal() as db:
        result = await db.execute(
            update(SalesCandidate).where(
                SalesCandidate.candidate_id == candidate_id,
                SalesCandidate.status.in_(["pending", "claimed"]),
            ).values(status="rejected", reject_reason=reason.strip(), reviewed_by=reviewer.id, reviewed_at=utcnow())
        )
        if result.rowcount == 0:
            raise DomainError("CANDIDATE_ALREADY_REVIEWED", "候选已被处理", 409)
        await db.commit()
    await audit(reviewer.id, reviewer.primary_role, "candidate.reject", "sales_candidate", candidate_id, after={"reason": reason})
    return {"candidate_id": candidate_id, "status": "rejected"}


async def candidate_stats() -> dict[str, Any]:
    async with SessionLocal() as db:
        rows = (await db.execute(select(SalesCandidate.status, SalesCandidate.approval_mode, func.count()).group_by(SalesCandidate.status, SalesCandidate.approval_mode))).all()
        by_status: dict[str, int] = {}
        auto = 0
        for status, mode, count in rows:
            by_status[status] = by_status.get(status, 0) + count
            if mode == "auto":
                auto += count
        total = sum(by_status.values())
        qa_rows = (await db.execute(select(SalesCandidate.qa_verdict, func.count()).where(SalesCandidate.qa_verdict.in_(["pass", "fail"])).group_by(SalesCandidate.qa_verdict))).all()
        qa_map = dict(qa_rows)
        qa_pass = int(qa_map.get("pass", 0))
        qa_total = qa_pass + int(qa_map.get("fail", 0))
        return {
            "total": total,
            "by_status": by_status,
            "auto_approved": auto,
            "auto_rate": round(auto / total, 4) if total else 0,
            "qa_total": qa_total,
            "qa_pass": qa_pass,
            "qa_pass_rate": round(qa_pass / qa_total, 4) if qa_total else 0,
        }


async def qa_samples(*, mask_contacts: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        result = await db.execute(select(SalesCandidate).where(SalesCandidate.qa_sample.is_(True)).order_by(SalesCandidate.created_at.desc()).limit(100))
        rows = [model_dict(x) for x in result.scalars().all()]
        return [mask_candidate_view(x) for x in rows] if mask_contacts else rows


async def qa_verdict(candidate_id: str, reviewer: Account, verdict: str) -> dict[str, Any]:
    normalized = verdict.strip().lower()
    if normalized not in {"pass", "fail"}:
        raise DomainError("VALIDATION_ERROR", "质检结论只能是 pass 或 fail", 422)
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate:
            raise DomainError("CANDIDATE_NOT_FOUND", "候选不存在", 404)
        candidate.qa_verdict = normalized
        candidate.qa_verdict_by = reviewer.id
        candidate.qa_verdict_at = utcnow()
        await db.commit()
    await audit(reviewer.id, reviewer.primary_role, "candidate.qa_verdict", "sales_candidate", candidate_id, after={"verdict": normalized})
    return {"candidate_id": candidate_id, "verdict": normalized}


async def recall_candidate(candidate_id: str, admin: Account, reason: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        candidate = await db.get(SalesCandidate, candidate_id)
        if not candidate:
            raise DomainError("CANDIDATE_NOT_FOUND", "候选不存在", 404)
        if candidate.status == "recalled":
            return {"candidate_id": candidate_id, "recalled": True, "status": "recalled", "idempotent": True}
        if candidate.status != "delivered":
            raise DomainError("CANDIDATE_NOT_DELIVERED", "只有已投递候选可以撤回", 409)
        candidate.status = "recalled"
        candidate.recalled_at = utcnow()
        candidate.recall_reason = reason
        await db.commit()
    await collection("sales_messages").update_many({"candidate_id": candidate_id}, {"$set": {"recalled": True, "recall_reason": reason}})
    await manager.send_account(candidate.account_id, ws_event("message.recalled", "sales", {"candidate_id": candidate_id, "reason": reason}))
    await audit(admin.id, "admin", "candidate.recall", "sales_candidate", candidate_id, after={"reason": reason})
    return {"candidate_id": candidate_id, "recalled": True, "status": "recalled"}


async def quick_order(account: Account, thread_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """对话式下单：用户在销售会话内确认商品卡后一键下单。

    安全红线：下单动作只由本函数经用户显式确认触发，AI 输出不允许携带可执行下单指令；
    下单编排完全复用商城域 checkout（条件扣库存 + 幂等键），销售域不写商城表。
    """
    from app.modules.mall import checkout as mall_checkout
    from app.modules.mall import states as mall_states

    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能在他人的销售会话下单", 403)
    sku_id = str(payload.get("sku_id") or "").strip()
    product_id = str(payload.get("product_id") or "").strip()
    if not sku_id and not product_id:
        raise DomainError("VALIDATION_ERROR", "缺少商品或规格", 422)
    quantity = max(1, min(99, int(payload.get("quantity", 1) or 1)))
    request_id = str(payload.get("request_id") or gen_id("qko"))[:64]
    result = await mall_checkout.create_order(
        account.id,
        [{"sku_id": sku_id, "product_id": product_id, "quantity": quantity}],
        request_id=request_id,
        address_id=str(payload.get("address_id") or ""),
        source="sales_chat",
    )
    order = result["order"]
    card = {
        "kind": "order",
        "order_id": order["id"],
        "order_no": order["order_no"],
        "status": order["status"],
        "status_label": order.get("status_label") or mall_states.ORDER_STATUS_LABELS.get(order["status"], order["status"]),
        "pay_amount": float(order.get("pay_amount") or order.get("total_amount") or 0),
        "pay_url": f"/mall/orders/{order['id']}",
        "source": "sales_chat",
    }
    message = await append_sales_message(
        thread_id,
        "system",
        f"已创建订单 {order['order_no']}（¥{card['pay_amount']:.2f}），请点击卡片完成支付。",
        cards=[card],
    )
    await delivery.push_or_store(
        account.id,
        domain="sales",
        ref_id=thread_id,
        msg_id=message["msg_id"],
        content=message["content"],
        message=message,
        ref={"thread_id": thread_id},
    )
    await memory.record_event(
        domain="sales",
        ref_id=thread_id,
        account_id=account.id,
        event_type="quick_order",
        content=message["content"],
        payload={"order_id": order["id"], "order_no": order["order_no"], "pay_amount": card["pay_amount"]},
        actor_role="user",
    )
    return {"order": order, "message": message, "idempotent": bool(result.get("idempotent"))}


async def create_sales_handoff(account: Account, thread_id: str, reason: str = "user_request") -> dict[str, Any]:
    task = await handoff.create_handoff_task("sales", thread_id, account, reason)
    await handoff.assign_next(task.id)
    await memory.record_event(
        domain="sales",
        ref_id=thread_id,
        account_id=account.id,
        event_type="handoff_created",
        content=f"销售转人工：{reason}",
        payload={"task_id": task.id},
        actor_role="user",
    )
    await manager.send_role("agent", ws_event("queue.status", "sales", {"task_id": task.id, "status": task.status}))
    return model_dict(task)


async def expire_candidates() -> dict[str, int]:
    """将超过 TTL 的待审候选置为 expired，并回收已过期的认领租约。"""
    now = utcnow()
    expired = 0
    released = 0
    async with SessionLocal() as db:
        rows = (await db.execute(select(SalesCandidate).where(SalesCandidate.status.in_(["pending", "claimed"])))).scalars().all()
        for candidate in rows:
            if candidate.status == "claimed" and candidate.lease_until and candidate.lease_until < now:
                candidate.status = "pending"
                candidate.claimed_by = ""
                candidate.claimed_at = None
                candidate.lease_until = None
                released += 1
                continue
            if candidate.created_at and (now - candidate.created_at).total_seconds() > settings.candidate_ttl:
                candidate.status = "expired"
                expired += 1
        await db.commit()
    if expired:
        await manager.send_role("reviewer", ws_event("candidate.expired", "review", {"count": expired}))
    return {"scanned": len(rows), "expired": expired, "released": released}


async def purge_account_data(account_id: str) -> dict[str, Any]:
    """隐私擦除处理器：清理销售候选、Mongo 会话/消息与销售侧附件和 Redis 键。"""
    from urllib.parse import urlsplit

    from app.modules.sales.models import SalesAppointment, SalesFollowUp, SalesQuote
    from app.shared.security import redis_client
    from app.shared.uploads import delete_upload_files


    thread_id = f"customer:{account_id}"
    urls: set[str] = set()
    for doc in await collection("sales_messages").find({"thread_id": thread_id}, {"attachments": 1, "_id": 0}).to_list(length=None):
        for att in doc.get("attachments") or []:
            if att.get("url"):
                urls.add(att["url"])
    async with SessionLocal() as db:
        candidates = (await db.execute(SalesCandidate.__table__.delete().where(SalesCandidate.account_id == account_id))).rowcount or 0
        quotes = (await db.execute(SalesQuote.__table__.delete().where(SalesQuote.account_id == account_id))).rowcount or 0
        followups = (await db.execute(SalesFollowUp.__table__.delete().where(SalesFollowUp.account_id == account_id))).rowcount or 0
        appointments = (await db.execute(SalesAppointment.__table__.delete().where(SalesAppointment.account_id == account_id))).rowcount or 0
        await db.commit()
    msg_res = await collection("sales_messages").delete_many({"thread_id": thread_id})
    conv_res = await collection("conversations").delete_many({"thread_id": thread_id})
    redis_deleted = 0
    for key in (f"events:stream:{thread_id}", f"salebot:rag:fail:{thread_id}", f"salebot:handoff:auto:off:{thread_id}"):
        redis_deleted += int(await redis_client.delete(key) or 0)
    files_report = await delete_upload_files(urls)
    return {
        "sales_candidates": candidates,
        "sales_quotes": quotes,
        "sales_followups": followups,
        "sales_appointments": appointments,
        "sales_messages": msg_res.deleted_count,
        "conversations": conv_res.deleted_count,
        "redis_keys": redis_deleted,
        "upload_files": files_report,
        "upload_urls": len({urlsplit(u).path for u in urls}),
    }


async def send_sales_agent_message(account: Account, thread_id: str, text: str) -> dict[str, Any]:
    from app.bootstrap.models import HandoffTask


    async with SessionLocal() as db:
        task = await db.scalar(select(HandoffTask).where(HandoffTask.domain == "sales", HandoffTask.ref_id == thread_id, HandoffTask.assignee_id == account.id, HandoffTask.status == "accepted"))
        if not task:
            raise DomainError("SERVICE_NOT_ASSIGNED", "该销售线程未分配给你", 403)
        candidate = await db.scalar(select(SalesCandidate).where(SalesCandidate.thread_id == thread_id).order_by(SalesCandidate.created_at.desc()))
        customer_id = candidate.account_id if candidate else thread_id.removeprefix("customer:")
    message = await append_sales_message(thread_id, "human_sent", text, sender_id=account.id, sender_name=account.display_name)
    await delivery.push_or_store(
        customer_id,
        domain="sales",
        ref_id=thread_id,
        msg_id=message["msg_id"],
        content=text,
        message=message,
        ref={"thread_id": thread_id},
    )
    await memory.record_event(
        domain="sales",
        ref_id=thread_id,
        account_id=customer_id,
        event_type="human_message",
        content=text,
        payload={"sender_id": account.id},
        actor_role="agent",
    )
    from app.modules.sales.persona import capture_agent_reply


    asyncio.create_task(capture_agent_reply(customer_id, thread_id, text))
    return message


async def ensure_mongo_indexes() -> None:
    await collection("conversations").create_index("thread_id", unique=True)
    await collection("conversations").create_index([("account_id", 1), ("updated_at", -1)])
    await collection("sales_messages").create_index([("thread_id", 1), ("created_at", 1)])
    await collection("sales_messages").create_index("msg_id", unique=True)
