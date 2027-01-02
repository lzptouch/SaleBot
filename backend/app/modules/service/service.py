from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select, update

from app.bootstrap.models import (
    Account,
    CustomerProfile,
    HandoffEvent,
    HandoffTask,
    OfflineMessage,
    QueueEntry,
    ServiceMessage,
    ServiceSession,
)
from app.modules.service import delivery
from app.modules.service.graph import run_service_graph, stream_service_graph
from app.modules.service.handoff import assign_next
from app.modules.service.pool import pool_service
from app.platform import memory
from app.platform.audit.service import audit
from app.platform.identity.auth import account_public
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, iso_utc, utcnow
from app.shared.errors import DomainError
from app.shared.metrics import inc
from app.shared.redis_client import redis_client
from app.shared.serialization import json_value, model_dict
from app.shared.ws import manager, ws_event

__all__ = ["assign_next", "model_dict"]


async def get_session(session_id: str) -> ServiceSession:
    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session:
            raise DomainError("SERVICE_SESSION_NOT_FOUND", "会话不存在", 404)
        return session


def assert_user_session(session: ServiceSession, account: Account) -> None:
    if session.account_id != account.id:
        raise DomainError("FORBIDDEN", "不能访问他人的客服会话", 403)


def assert_agent_session(session: ServiceSession, account: Account) -> None:
    if session.assignee_id != account.id:
        raise DomainError("SERVICE_NOT_ASSIGNED", "该会话未分配给你", 403)


async def create_session(account: Account, *, reuse_active: bool = False) -> ServiceSession:
    async with SessionLocal() as db:
        profile = await db.get(CustomerProfile, account.id)
        if profile and profile.blacklist_until and profile.blacklist_until > utcnow():
            raise DomainError("ACCOUNT_BLACKLISTED", "账号已被限制发起新会话", 403, {"until": iso_utc(profile.blacklist_until), "reason": profile.blacklist_reason})
        if reuse_active:
            existing = await db.scalar(
                select(ServiceSession).where(ServiceSession.account_id == account.id, ServiceSession.status == "active").order_by(ServiceSession.created_at.desc())
            )
            if existing:
                return existing
        session = ServiceSession(account_id=account.id)
        db.add(session)
        await db.commit()
        await db.refresh(session)
        return session


async def list_sessions(account: Account, *, agent: bool = False, status: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(ServiceSession)
        if agent:
            stmt = stmt.where(or_(ServiceSession.assignee_id == account.id, ServiceSession.stage == "transferring"))
        else:
            stmt = stmt.where(ServiceSession.account_id == account.id)
        if status:
            stmt = stmt.where(ServiceSession.status == status)
        result = await db.execute(stmt.order_by(ServiceSession.last_active.desc()).limit(100))
        sessions = list(result.scalars().all())
        if agent or not sessions:
            return [model_dict(x) for x in sessions]
        session_ids = [s.id for s in sessions]
        unread_rows = (
            await db.execute(
                select(ServiceMessage.session_id, func.count(ServiceMessage.id))
                .join(ServiceSession, ServiceSession.id == ServiceMessage.session_id)
                .where(
                    ServiceMessage.session_id.in_(session_ids),
                    ServiceMessage.seq > ServiceSession.user_last_read_seq,
                    ServiceMessage.sender_role.in_(("bot", "agent")),
                )
                .group_by(ServiceMessage.session_id)
            )
        ).all()
        unread_map = {sid: int(cnt or 0) for sid, cnt in unread_rows}
        last_messages: dict[str, ServiceMessage] = {}
        latest_rows = (
            await db.execute(
                select(ServiceMessage).where(ServiceMessage.session_id.in_(session_ids)).order_by(ServiceMessage.seq.desc()).limit(500)
            )
        ).scalars().all()
        for msg in latest_rows:
            if msg.session_id not in last_messages:
                last_messages[msg.session_id] = msg
        items = []
        for session in sessions:
            data = model_dict(session)
            last = last_messages.get(session.id)
            data["unread_count"] = unread_map.get(session.id, 0)
            data["last_message"] = (last.content or "")[:60] if last else ""
            data["last_message_at"] = model_dict(last)["created_at"] if last else data.get("last_active")
            items.append(data)
        return items


async def mark_session_read(session_id: str, account: Account) -> dict[str, Any]:
    """用户进入客服会话时推进已读游标，清零该会话未读数。"""
    session = await get_session(session_id)
    assert_user_session(session, account)
    async with SessionLocal() as db:
        await db.execute(
            update(ServiceSession)
            .where(ServiceSession.id == session_id, ServiceSession.user_last_read_seq < session.last_seq)
            .values(user_last_read_seq=session.last_seq)
        )
        await db.commit()
    return {"session_id": session_id, "user_last_read_seq": session.last_seq, "unread_count": 0}


async def service_unread_count(account_id: str) -> int:
    """汇总某用户全部客服会话的未读消息数。"""
    async with SessionLocal() as db:
        count = await db.scalar(
            select(func.count(ServiceMessage.id))
            .join(ServiceSession, ServiceSession.id == ServiceMessage.session_id)
            .where(
                ServiceSession.account_id == account_id,
                ServiceMessage.seq > ServiceSession.user_last_read_seq,
                ServiceMessage.sender_role.in_(("bot", "agent")),
            )
        )
        return int(count or 0)


async def append_message(session: ServiceSession, sender_role: str, sender_id: str, content: str, citations: list | None = None, cards: list | None = None) -> ServiceMessage:
    async with SessionLocal() as db:
        async with db.begin():
            locked = await db.scalar(select(ServiceSession).where(ServiceSession.id == session.id).with_for_update())
            if not locked:
                raise DomainError("SERVICE_SESSION_NOT_FOUND", "会话不存在", 404)
            locked.last_seq += 1
            locked.last_active = utcnow()
            message = ServiceMessage(
                session_id=session.id,
                seq=locked.last_seq,
                sender_role=sender_role,
                sender_id=sender_id,
                content=content,
                # citations / cards 要写进 MySQL JSON 列：Decimal / datetime 不可 JSON 序列化，
                # 统一走 json_value 转成可序列化形态，避免任何一条路径漏转就整条消息 500。
                citations=json_value(citations) if citations is not None else None,
                cards=json_value(cards) if cards is not None else None,
            )
            db.add(message)
        await db.refresh(message)
        session.last_seq = locked.last_seq
        return message


async def session_messages(session_id: str, account: Account, *, agent: bool = False, since_seq: int = 0) -> list[dict[str, Any]]:
    session = await get_session(session_id)
    if agent:
        assert_agent_session(session, account)
    else:
        assert_user_session(session, account)
    async with SessionLocal() as db:
        stmt = select(ServiceMessage).where(ServiceMessage.session_id == session_id)
        if since_seq:
            stmt = stmt.where(ServiceMessage.seq > since_seq)
        result = await db.execute(stmt.order_by(ServiceMessage.seq).limit(500))
        return [model_dict(x) for x in result.scalars().all()]


async def create_handoff(
    session: ServiceSession,
    account: Account,
    reason: str,
    domain: str = "service",
    risk_level: str = "",
    *,
    automatic: bool = False,
) -> HandoffTask | None:
    ref_id = session.id if domain == "service" else session.id
    suppress_key = f"salebot:handoff:auto:off:{ref_id}"
    if automatic:
        if await redis_client.get(suppress_key):
            inc("salebot_handoff_auto_total", {"result": "suppressed"})
            return None
        inc("salebot_handoff_auto_total", {"result": "created"})
    else:
        # 用户手动点「转人工」视为明确意愿，清除此前的自动转接抑制。
        await redis_client.delete(suppress_key)
    async with SessionLocal() as db:
        existing = await db.scalar(select(HandoffTask).where(HandoffTask.domain == domain, HandoffTask.ref_id == ref_id, HandoffTask.status.in_(["pending", "queued", "assigned", "accepted"])))
        if existing:
            return existing
        from app.modules.service import help_center


        task = HandoffTask(
            domain=domain,
            ref_id=ref_id,
            account_id=account.id,
            reason=reason,
            source="user_request",
            risk_level=risk_level,
            status="queued",
            first_response_due_at=help_center.first_response_deadline(await help_center.get_sla_policy()),
        )
        db.add(task)
        if domain == "service":
            current = await db.get(ServiceSession, session.id)
            current.stage = "transferring"
            current.handoff_at = utcnow()
        await db.flush()
        db.add(QueueEntry(task_id=task.id, domain=domain, ref_id=ref_id))
        db.add(HandoffEvent(task_id=task.id, event_type="transfer_req", payload={"reason": reason}, operator_role=account.primary_role, operator_id=account.id))
        await db.commit()
        await db.refresh(task)
    await memory.record_event(
        domain=domain,
        ref_id=ref_id,
        account_id=account.id,
        event_type="handoff_created",
        content=f"转人工：{reason}",
        payload={"task_id": task.id, "risk_level": risk_level},
        actor_role=account.primary_role,
    )
    await memory.refresh_summary(domain=domain, ref_id=ref_id, account_id=account.id)
    await assign_next(task.id)
    await manager.send_account(account.id, ws_event("handoff.updated", domain, {"task_id": task.id, "status": task.status, "ref_id": ref_id}))
    await manager.send_role("agent", ws_event("queue.status", "service", {"task_id": task.id, "status": task.status}))
    return task


async def request_service_message(
    account: Account,
    session_id: str,
    text: str,
    on_delta: Any = None,
    image: dict[str, Any] | None = None,
    request_message_id: str = "",
    content_security_verified: bool = False,
) -> dict[str, Any]:
    from app.shared import generation_guard


    idem_payload = {"session_id": session_id, "account_id": account.id, "text": text}
    if request_message_id:
        replay = await generation_guard.begin(request_message_id, idem_payload)
        if replay is not None:
            return {**replay, "idempotent": True}
    try:
        result = await _request_service_message_impl(
            account,
            session_id,
            text,
            on_delta=on_delta,
            image=image,
            request_message_id=request_message_id,
            content_security_verified=content_security_verified,
        )
    except Exception:
        if request_message_id:
            await generation_guard.release(request_message_id)
        raise
    if request_message_id and result.get("status") in {"succeeded", "handoff_required", "agent_connected", "queued"}:
        await generation_guard.complete(request_message_id, idem_payload, result)
    elif request_message_id and result.get("status") == "moderation_pending":
        # 待图片审核的消息尚未真正发送；释放幂等占位，供审核通过后的内部投递复用同一请求号。
        await generation_guard.release(request_message_id)
    return result


async def _request_service_message_impl(
    account: Account,
    session_id: str,
    text: str,
    on_delta: Any = None,
    image: dict[str, Any] | None = None,
    request_message_id: str = "",
    content_security_verified: bool = False,
) -> dict[str, Any]:
    session = await get_session(session_id)
    assert_user_session(session, account)
    if session.status == "closed":
        raise DomainError("SERVICE_SESSION_CLOSED", "会话已结束", 409)
    raw_text = text
    if not content_security_verified:
        from app.modules.mall import content_security

        if await content_security.enabled():
            await content_security.require_text(
                account.id,
                raw_text,
                business_type="service_message",
                business_id=session.id,
            )
            if image:
                check = await content_security.submit_image_check(
                    account.id,
                    str(image.get("url") or ""),
                    business_type="service_message",
                    business_id=session.id,
                    context={
                        "account_id": account.id,
                        "session_id": session.id,
                        "text": raw_text,
                        "image": image,
                        "request_message_id": request_message_id or gen_id("req"),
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
    user_message = await append_message(
        session,
        "user",
        account.id,
        text,
        cards=[{"kind": "image", "url": image["url"], "filename": image["filename"], "mime": image["mime"]}] if image else None,
    )
    await memory.record_event(
        domain="service",
        ref_id=session_id,
        account_id=account.id,
        event_type="user_message",
        content=text,
        payload={"seq": user_message.seq},
        actor_role="user",
    )
    if session.stage in {"team", "closing"}:
        await manager.send_account(session.assignee_id, ws_event("message.final", "service", {"message": model_dict(user_message)}, ref={"session_id": session_id}))
        return {"message": model_dict(user_message), "status": "agent_connected"}
    if session.stage == "transferring":
        return {"message": model_dict(user_message), "status": "queued"}
    graph_state = {"text": text, "account_id": account.id, "session_id": session_id, "image_analysis": image or {}}
    result = await stream_service_graph(graph_state, on_delta) if on_delta is not None else await run_service_graph(graph_state)
    await memory.apply_llm_facts(account.id, result.get("facts", []), source=f"service:{session_id}")
    if result.get("status") == "handoff_required":
        reason = result.get("handoff_reason") or result.get("intent", "need_human")
        if reason == "rag_unavailable":
            result["generated_answer"] = "知识库暂时不可用，已为您转接人工客服。"
        elif not result.get("generated_answer") and on_delta is not None:
            # 流式已部分输出但上游中断，持久化明确的状态说明，避免空消息。
            result["generated_answer"] = "智能客服响应中断，已为您转接人工客服。"
        task = await create_handoff(session, account, reason, risk_level=result.get("risk_level", ""), automatic=True)
        if task is None:
            bot = await append_message(session, "bot", "salebot", "当前会话已按您的要求保持智能客服接待，如有需要可点击转人工。")
            return {"message": model_dict(bot), "status": "succeeded", "citations": [], "cards": []}
        bot = await append_message(session, "bot", "salebot", result.get("generated_answer", "正在为您转接人工客服"), result.get("citations"), result.get("cards"))
        await memory.record_event(
            domain="service",
            ref_id=session_id,
            account_id=account.id,
            event_type="bot_answer",
            content=bot.content,
            payload={"intent": result.get("intent", ""), "handoff": True},
            actor_role="bot",
        )
        return {"message": model_dict(bot), "status": "handoff_required", "task": model_dict(task), "citations": result.get("citations", []), "cards": result.get("cards", [])}
    bot = await append_message(session, "bot", "salebot", result.get("generated_answer", ""), result.get("citations"), result.get("cards"))
    await memory.record_event(
        domain="service",
        ref_id=session_id,
        account_id=account.id,
        event_type="bot_answer",
        content=bot.content,
        payload={"intent": result.get("intent", ""), "handoff": False},
        actor_role="bot",
    )
    return {"message": model_dict(bot), "status": "succeeded", "citations": result.get("citations", []), "cards": result.get("cards", [])}


async def send_agent_message(account: Account, session_id: str, text: str) -> dict[str, Any]:
    session = await get_session(session_id)
    assert_agent_session(session, account)
    if session.status == "closed":
        raise DomainError("SERVICE_SESSION_CLOSED", "会话已结束", 409)
    message = await append_message(session, "agent", account.id, text)
    async with SessionLocal() as db:
        task = await db.scalar(select(HandoffTask).where(HandoffTask.domain == "service", HandoffTask.ref_id == session_id, HandoffTask.status.in_(["assigned", "accepted"])))
        if task and task.first_response_at is None:
            task.first_response_at = utcnow()
            await db.commit()
    await delivery.push_or_store(
        session.account_id,
        domain="service",
        ref_id=session_id,
        msg_id=message.id,
        content=text,
        message=model_dict(message),
        ref={"session_id": session_id},
    )
    await memory.record_event(
        domain="service",
        ref_id=session_id,
        account_id=session.account_id,
        event_type="human_message",
        content=text,
        payload={"sender_id": account.id, "seq": message.seq},
        actor_role="agent",
    )
    return model_dict(message)


async def close_session(account: Account, session_id: str, reason: str = "用户结束", *, agent: bool = False, force: bool = False) -> dict[str, Any]:
    session = await get_session(session_id)
    if agent and not force:
        assert_agent_session(session, account)
    elif not agent and not force:
        assert_user_session(session, account)
    release_agent_id = ""
    async with SessionLocal() as db:
        locked = await db.scalar(select(ServiceSession).where(ServiceSession.id == session_id).with_for_update())
        if locked is None:
            raise DomainError("SERVICE_SESSION_NOT_FOUND", "会话不存在", 404)
        if locked.status == "closed":
            return model_dict(locked)
        release_agent_id = locked.assignee_id or ""
        locked.status = "closed"
        locked.stage = "closing"
        locked.close_reason = reason
        session.status = "closed"
        session.stage = "closing"
        session.close_reason = reason
        await db.commit()
    if release_agent_id:
        await pool_service.release_agent_capacity(release_agent_id)
        await pool_service.dispatch_queued()
    await manager.send_account(session.account_id, ws_event("session.closed", "service", {"session_id": session_id, "reason": reason}))
    from app.modules.service.quality import fire_and_forget_quality_score, fire_and_forget_summary

    fire_and_forget_summary(session_id)
    fire_and_forget_quality_score(session_id)
    await memory.record_event(
        domain="service",
        ref_id=session_id,
        account_id=session.account_id,
        event_type="session_closed",
        content=f"会话结束：{reason}",
        payload={"operator": account.id},
        actor_role=account.primary_role,
    )
    await memory.refresh_summary(domain="service", ref_id=session_id, account_id=session.account_id)
    await audit(account.id, account.primary_role, "session.close", "service_session", session_id, after={"reason": reason})
    return model_dict(session)


async def cancel_handoff(account: Account, session_id: str) -> dict[str, Any]:
    session = await get_session(session_id)
    assert_user_session(session, account)
    release_agent_id = ""
    async with SessionLocal() as db:
        task = await db.scalar(select(HandoffTask).where(HandoffTask.domain == "service", HandoffTask.ref_id == session_id, HandoffTask.status.in_(["queued", "pending", "assigned"])))
        if task:
            release_agent_id = task.assignee_id or ""
            task.status = "cancelled"
            task.assignee_id = ""
            queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
            if queue:
                queue.status = "cancelled"
                queue.assignee_id = ""
                queue.accept_deadline = None
        session.stage = "bot"
        session.assignee_id = ""
        db.add(session)
        await db.commit()
    if release_agent_id:
        await pool_service.release_agent_capacity(release_agent_id)
    await redis_client.set(f"salebot:handoff:auto:off:{session_id}", "1", ex=settings.handoff_auto_suppress_seconds)
    return {"session_id": session_id, "status": "bot", "auto_handoff_suppressed": True}


async def agent_inbox(account: Account, domain: str = "", status: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(HandoffTask).where(or_(HandoffTask.assignee_id == account.id, HandoffTask.status == "queued"))
        if domain:
            stmt = stmt.where(HandoffTask.domain == domain)
        if status:
            stmt = stmt.where(HandoffTask.status == status)
        result = await db.execute(stmt.order_by(HandoffTask.created_at.desc()).limit(100))
        tasks = result.scalars().all()
        output = []
        for task in tasks:
            item = model_dict(task)
            if task.domain == "service":
                session = await db.get(ServiceSession, task.ref_id)
                item["session"] = model_dict(session) if session else None
            output.append(item)
        return output


async def accept_task(account: Account, task_id: str) -> dict[str, Any]:
    from sqlalchemy import update as sql_update

    from app.shared.config import settings


    occupied = False
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task:
            raise DomainError("HANDOFF_NOT_FOUND", "任务不存在", 404)
        if task.status not in {"queued", "assigned", "pending"}:
            raise DomainError("HANDOFF_ALREADY_ACCEPTED", "任务已被处理", 409)
        if task.status == "assigned" and task.assignee_id != account.id:
            raise DomainError("SERVICE_NOT_ASSIGNED", "该任务已分配给其他人", 403)
        queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
        if task.status == "assigned" and queue and queue.accept_deadline and queue.accept_deadline < utcnow():
            raise DomainError("HANDOFF_ACCEPT_EXPIRED", "接单已超时，任务已回池", 409)
        if task.status in {"queued", "pending"} and settings.capacity_enforce:
            if await pool_service.try_occupy_agent_capacity(account.id) < 0:
                raise DomainError("HANDOFF_NO_AGENT", "当前并发已达上限，无法接单", 409)
            occupied = True
        try:
            res = await db.execute(
                sql_update(HandoffTask)
                .where(HandoffTask.id == task_id, HandoffTask.status.in_(["queued", "assigned", "pending"]))
                .values(status="accepted", assignee_id=account.id, accepted_at=utcnow())
            )
            if res.rowcount == 0:
                raise DomainError("HANDOFF_ALREADY_ACCEPTED", "任务已被他人接走", 409)
            task.status = "accepted"
            task.assignee_id = account.id
            task.accepted_at = utcnow()
            if queue:
                queue.status = "assigned"
                queue.assignee_id = account.id
                queue.assign_time = utcnow()
                queue.accept_deadline = None
            if task.domain == "service":
                session = await db.get(ServiceSession, task.ref_id)
                if session:
                    session.stage = "team"
                    session.assignee_id = account.id
            db.add(HandoffEvent(task_id=task.id, event_type="accepted", operator_role="agent", operator_id=account.id))
            await db.commit()
            await db.refresh(task)
        except Exception:
            if occupied:
                await pool_service.release_agent_capacity(account.id)
            raise
    ws_sent = await manager.send_account(task.account_id, ws_event("agent.assigned", task.domain, {"task_id": task.id, "agent": account_public(account)}))
    if not ws_sent and task.account_id:
        from app.platform.push import service as mobile_push

        await mobile_push.enqueue_push(
            account_id=task.account_id,
            category="message",
            title="人工客服已接入" if task.domain == "service" else "销售顾问已接入",
            body="点击进入会话",
            deep_link=f"/chat/service/{task.ref_id}" if task.domain == "service" else "/chat/sales",
            dedup_key=f"handoff:{task.id}:accepted",
        )
    return model_dict(task)


async def decline_task(account: Account, task_id: str) -> dict[str, Any]:
    from sqlalchemy import update as sql_update

    from app.shared.config import settings
    from app.shared.security import redis_client


    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task or task.assignee_id != account.id:
            raise DomainError("SERVICE_NOT_ASSIGNED", "该任务未分配给你", 403)
        was_reserved = task.status in {"assigned", "accepted"}
        res = await db.execute(
            sql_update(HandoffTask)
            .where(HandoffTask.id == task_id, HandoffTask.status.in_(["assigned", "accepted", "pending"]), HandoffTask.assignee_id == account.id)
            .values(status="queued", assignee_id="")
        )
        if res.rowcount == 0:
            raise DomainError("SERVICE_NOT_ASSIGNED", "任务状态已变更，无法拒接", 409)
        task.status = "queued"
        task.assignee_id = ""
        queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task_id))
        if queue:
            queue.status = "waiting"
            queue.assignee_id = ""
        if task.domain == "service":
            session = await db.get(ServiceSession, task.ref_id)
            if session:
                session.assignee_id = ""
                session.stage = "transferring"
        account.decline_count += 1
        db.add(account)
        await db.commit()
    if was_reserved:
        await pool_service.release_agent_capacity(account.id)
    await redis_client.set(f"salebot:agents:decline:{account.id}", "1", ex=settings.agent_decline_cooldown)
    await assign_next(task_id)
    return {"task_id": task_id, "status": "queued"}


async def transfer_task(account: Account, task_id: str, target_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task or task.assignee_id != account.id:
            raise DomainError("SERVICE_NOT_ASSIGNED", "该任务未分配给你", 403)
        target = await db.get(Account, target_id)
        if not target or "agent" not in target.roles or target.status != 1:
            raise DomainError("HANDOFF_NO_AGENT", "目标客服不可用", 409)
        if not await pool_service.is_online(target_id):
            raise DomainError("HANDOFF_NO_AGENT", "目标客服不在线", 409)
        if await pool_service.try_occupy_agent_capacity(target_id) < 0:
            raise DomainError("HANDOFF_NO_AGENT", "目标客服并发已达上限", 409)
        try:
            task.assignee_id = target_id
            queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
            if queue:
                queue.assignee_id = target_id
            if task.domain == "service":
                session = await db.get(ServiceSession, task.ref_id)
                if session:
                    session.assignee_id = target_id
            db.add(HandoffEvent(task_id=task.id, event_type="transferred", payload={"from": account.id, "to": target_id}, operator_role="agent", operator_id=account.id))
            await db.commit()
        except Exception:
            await pool_service.release_agent_capacity(target_id)
            raise
        await pool_service.release_agent_capacity(account.id)
    await manager.send_account(target_id, ws_event("agent.assigned", task.domain, {"task_id": task_id, "ref_id": task.ref_id}))
    return {"task_id": task_id, "assignee_id": target_id}


async def return_to_ai(session_id: str, operator: Account) -> dict[str, Any]:
    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session:
            raise DomainError("SERVICE_SESSION_NOT_FOUND", "会话不存在", 404)
        task = await db.scalar(
            select(HandoffTask).where(
                HandoffTask.domain == "service",
                HandoffTask.ref_id == session_id,
                HandoffTask.status.in_(["pending", "queued", "assigned", "accepted"]),
            )
        )
        previous = task.assignee_id if task else session.assignee_id
        if task:
            task.status = "resolved"
            task.resolution = "returned_to_ai"
            task.resolved_at = utcnow()
            queue = await db.scalar(select(QueueEntry).where(QueueEntry.task_id == task.id))
            if queue:
                queue.status = "cancelled"
            db.add(HandoffEvent(task_id=task.id, event_type="returned_to_ai", payload={"from": previous}, operator_role="admin", operator_id=operator.id))
        session.stage = "bot"
        session.assignee_id = ""
        await db.commit()
    if previous:
        await pool_service.release_agent_capacity(previous)
        await pool_service.dispatch_queued()
    await manager.send_account(session.account_id, ws_event("handoff.cancelled", "service", {"session_id": session_id, "returned_to_ai": True}, ref={"session_id": session_id}))
    await memory.record_event(
        domain="service",
        ref_id=session_id,
        account_id=session.account_id,
        event_type="returned_to_ai",
        content="客服结束接管，会话交还 AI",
        payload={"previous_assignee": previous, "operator": operator.id},
        actor_role="admin",
    )
    await audit(operator.id, operator.primary_role, "session.return_to_ai", "service_session", session_id, after={"previous_assignee": previous})
    return {"session_id": session_id, "stage": "bot", "previous_assignee": previous}


async def resolve_task(account: Account, task_id: str, resolution: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task or task.assignee_id != account.id:
            raise DomainError("SERVICE_NOT_ASSIGNED", "该任务未分配给你", 403)
        if not resolution.strip():
            raise DomainError("VALIDATION_ERROR", "结束任务必须填写结论", 422)
        task.status = "resolved"
        task.resolution = resolution.strip()
        task.resolved_at = utcnow()
        if task.domain == "service":
            session = await db.get(ServiceSession, task.ref_id)
            if session:
                session.status = "closed"
                session.stage = "closing"
                session.close_reason = resolution
        db.add(HandoffEvent(task_id=task.id, event_type="resolved", payload={"resolution": resolution}, operator_role="agent", operator_id=account.id))
        await db.commit()
    await pool_service.release_agent_capacity(account.id)
    await pool_service.dispatch_queued()
    await manager.send_account(task.account_id, ws_event("session.closed", task.domain, {"task_id": task_id, "resolution": resolution}))
    await memory.record_event(
        domain=task.domain,
        ref_id=task.ref_id,
        account_id=task.account_id,
        event_type="handoff_resolved",
        content=f"任务结束：{resolution}",
        payload={"task_id": task_id},
        actor_role="agent",
    )
    await memory.refresh_summary(domain=task.domain, ref_id=task.ref_id, account_id=task.account_id)
    await audit(account.id, "agent", "handoff.resolve", "handoff_task", task_id, after={"resolution": resolution})
    return model_dict(task)


async def set_presence(account: Account, online: bool | None = None, status: str | None = None) -> dict[str, Any]:
    """设置客服在线状态：兼容布尔 online 与 KAiSupport 四态 status。"""
    if status is not None:
        target = status
    elif online is None:
        target = "online"
    else:
        target = "online" if online else "offline"
    return await pool_service.set_presence(account.id, target)


async def heartbeat(account: Account) -> dict[str, Any]:
    return await pool_service.heartbeat(account.id)


async def online_agents() -> list[dict[str, Any]]:
    pool_rows = {row["agent_id"]: row for row in await pool_service.list_online()}
    async with SessionLocal() as db:
        agents = (await db.execute(select(Account).where(Account.primary_role == "agent", Account.status == 1))).scalars().all()
        output = []
        for agent in agents:
            row = pool_rows.get(agent.id)
            output.append({
                **account_public(agent),
                "presence": row.get("presence", "offline") if row else "offline",
                "current_load": int(row.get("current_load", 0)) if row else 0,
            })
        return output


async def performance(account: Account) -> dict[str, Any]:
    from app.bootstrap.models import CsatResponse, HandoffTask


    async with SessionLocal() as db:
        # 按实际归属客服统计接入量（自动分配 AssignmentRecord.operator_id 为空，不能作为口径）
        accepted = await db.scalar(
            select(func.count())
            .select_from(HandoffTask)
            .where(HandoffTask.assignee_id == account.id, HandoffTask.status.in_(["accepted", "resolved"]))
        )
        sessions = await db.scalar(select(func.count()).select_from(ServiceSession).where(ServiceSession.assignee_id == account.id))
        closed = await db.scalar(select(func.count()).select_from(ServiceSession).where(ServiceSession.assignee_id == account.id, ServiceSession.status == "closed"))
        history = await db.scalar(select(func.avg(CsatResponse.score)).where(CsatResponse.agent_id == account.id))
        return {"accepted": int(accepted or 0), "sessions": int(sessions or 0), "closed": int(closed or 0), "avg_csat": round(float(history or 0), 2), "decline_count": account.decline_count}


async def purge_account_data(account_id: str) -> dict[str, Any]:
    """隐私擦除处理器：清理客服会话、消息、离线消息与客服侧图片附件。"""
    from app.modules.service.models import AgentSessionHistory, AssignmentRecord
    from app.shared.uploads import delete_upload_files

    async with SessionLocal() as db:
        session_ids = list((await db.execute(select(ServiceSession.id).where(ServiceSession.account_id == account_id))).scalars().all())
        task_ids = list((await db.execute(select(HandoffTask.id).where(HandoffTask.account_id == account_id))).scalars().all())
        urls: set[str] = set()
        if session_ids:
            for msg in (await db.execute(select(ServiceMessage).where(ServiceMessage.session_id.in_(session_ids)))).scalars().all():
                for card in msg.cards or []:
                    if isinstance(card, dict) and card.get("url"):
                        urls.add(card["url"])
            await db.execute(ServiceMessage.__table__.delete().where(ServiceMessage.session_id.in_(session_ids)))
        await db.execute(ServiceSession.__table__.delete().where(ServiceSession.account_id == account_id))
        offline_res = await db.execute(OfflineMessage.__table__.delete().where(OfflineMessage.account_id == account_id))
        queue_deleted = 0
        event_deleted = 0
        assignment_deleted = 0
        if task_ids:
            queue_deleted = (await db.execute(QueueEntry.__table__.delete().where(QueueEntry.task_id.in_(task_ids)))).rowcount or 0
            event_deleted = (await db.execute(HandoffEvent.__table__.delete().where(HandoffEvent.task_id.in_(task_ids)))).rowcount or 0
            assignment_deleted = (await db.execute(AssignmentRecord.__table__.delete().where(AssignmentRecord.task_id.in_(task_ids)))).rowcount or 0
        task_deleted = (await db.execute(HandoffTask.__table__.delete().where(HandoffTask.account_id == account_id))).rowcount or 0
        history_deleted = (await db.execute(AgentSessionHistory.__table__.delete().where(AgentSessionHistory.account_id == account_id))).rowcount or 0
        await db.commit()
    files_report = await delete_upload_files(urls)
    return {
        "service_sessions": len(session_ids),
        "offline_messages": offline_res.rowcount,
        "handoff_tasks": task_deleted,
        "queue_entries": queue_deleted,
        "handoff_events": event_deleted,
        "assignment_records": assignment_deleted,
        "agent_session_history": history_deleted,
        "upload_files": files_report,
    }
