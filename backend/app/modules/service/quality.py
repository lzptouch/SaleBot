"""P2 会话 AI 质检：客服会话结束后异步生成摘要 + 情绪标签 + 待办。

- 触发：会话关闭（用户结束 / 客服 resolve / 任务超时）后 fire-and-forget；
- 幂等：summary 已存在则跳过；LLM 不可用或生成失败时静默跳过，不影响关闭主链路；
- 产出写入 service_sessions.summary（JSON）：{summary, emotion, todo, generated_at, model}。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.bootstrap.models import ServiceMessage, ServiceSession
from app.shared import llm as llm_core
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow
from app.shared.logger import get_logger
from app.shared.prompts import build_messages


async def generate_summary(session_id: str) -> dict[str, Any] | None:
    """生成会话质检摘要；已存在或上游不可用时返回 None。"""
    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session or session.summary:
            return None
        rows = (
            await db.execute(select(ServiceMessage).where(ServiceMessage.session_id == session_id).order_by(ServiceMessage.seq.desc()).limit(40))
        ).scalars().all()
    if not rows:
        return None
    transcript = "\n".join(f"{m.sender_role}: {m.content}" for m in reversed(rows))[:6000]
    try:
        gateway = llm_core.get_gateway()
        messages = build_messages(
            "service/summary",
            transcript=transcript,
        )
        data, _usage = await gateway.chat_json(scene="service_summary", messages=messages, temperature=0.2, max_tokens=400)
    except Exception as exc:  # noqa: BLE001
        get_logger("service.quality").warning("summary generation skipped session=%s: %s", session_id, exc)
        return None
    summary = {
        "summary": str(data.get("summary") or "")[:500],
        "emotion": str(data.get("emotion") or "")[:32],
        "todo": [str(x)[:120] for x in (data.get("todo") or [])][:5] if isinstance(data.get("todo"), list) else [],
        "generated_at": utcnow().isoformat(),
    }
    async with SessionLocal() as db:
        async with db.begin():
            session = await db.get(ServiceSession, session_id)
            if session and not session.summary:
                session.summary = summary
                await db.flush()
                return summary
    return None


def fire_and_forget_summary(session_id: str) -> None:
    """关闭主链路不等待：调度后台任务生成摘要。"""
    try:
        import asyncio

        asyncio.ensure_future(_guarded_generate(session_id))
    except RuntimeError:
        # 无事件循环（同步测试上下文）：跳过
        return


async def _guarded_generate(session_id: str) -> None:
    try:
        await generate_summary(session_id)
    except Exception as exc:  # noqa: BLE001
        get_logger("service.quality").warning("summary task failed session=%s: %s", session_id, exc)


# ---------- W2-1 质检评分卡（规则评分，确定性无 LLM 依赖） ----------

QUALITY_RULES_VERSION = "w2-quality-v1"


async def score_session(session_id: str) -> dict[str, Any] | None:
    """对**已关闭**会话按规则评分；已有评分则跳过（幂等）。

    规则（每条 pass/fail，fail 扣 15 分）：
    1. first_response：有人工接入时会话，坐席首响 ≤ SERVICE_QUALITY_FIRST_RESPONSE_SLA_SECONDS；
       纯 BOT 会话按首条 BOT 回复时延信息性记录（不扣罚）。
    2. transfers：会话内不同坐席 sender_id 数 ≤ 2（多次转接扣分）。
    3. sensitive：坐席消息命中敏感词（block/review 级）即扣分。
    4. csat：存在 CSAT 且 score ≤ 2 即扣分；无 CSAT 记录为信息性通过。
    """
    from app.bootstrap.models import CsatResponse
    from app.shared.security.content_filter import scan_content

    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session or session.status != "closed":
            return None
        if session.quality:
            return session.quality
        rows = (
            await db.execute(select(ServiceMessage).where(ServiceMessage.session_id == session_id).order_by(ServiceMessage.seq.asc()))
        ).scalars().all()
        csat = await db.scalar(select(CsatResponse).where(CsatResponse.domain == "service", CsatResponse.ref_id == session_id))

    items: list[dict[str, Any]] = []

    agent_msgs = [m for m in rows if m.sender_role == "agent"]
    bot_msgs = [m for m in rows if m.sender_role == "bot"]

    if session.handoff_at is not None and session.assigned_at is not None and agent_msgs:
        first_agent = min(agent_msgs, key=lambda m: m.created_at)
        delta = (first_agent.created_at - session.assigned_at).total_seconds()
        passed = delta <= settings.service_quality_first_response_sla_seconds
        items.append({"rule": "first_response", "passed": passed, "detail": f"坐席首响 {delta:.0f}s / SLA {settings.service_quality_first_response_sla_seconds}s"})
    elif bot_msgs:
        first_bot = min(bot_msgs, key=lambda m: m.created_at)
        delta = (first_bot.created_at - session.created_at).total_seconds()
        items.append({"rule": "first_response", "passed": True, "detail": f"BOT 首响 {delta:.0f}s（信息性）"})
    else:
        items.append({"rule": "first_response", "passed": True, "detail": "无应答记录（信息性）"})

    agent_senders = {m.sender_id for m in agent_msgs if m.sender_id}
    transfers_ok = len(agent_senders) <= 2
    items.append({"rule": "transfers", "passed": transfers_ok, "detail": f"坐席人数 {len(agent_senders)} / 上限 2"})

    report = scan_content("\n".join(m.content for m in agent_msgs))
    sensitive_ok = not (report.blocked or report.needs_review)
    items.append({
        "rule": "sensitive",
        "passed": sensitive_ok,
        "detail": "未命中" if sensitive_ok else f"命中 {len(report.matches)} 处（最高级 {report.highest_level}）",
    })

    if csat is not None:
        csat_ok = csat.score > 2
        items.append({"rule": "csat", "passed": csat_ok, "detail": f"CSAT {csat.score}/5"})
    else:
        items.append({"rule": "csat", "passed": True, "detail": "无 CSAT 记录（信息性）"})

    fails = sum(1 for item in items if not item["passed"])
    quality = {
        "score": max(0, 100 - 15 * fails),
        "items": items,
        "rules_version": QUALITY_RULES_VERSION,
        "scored_at": utcnow().isoformat(),
    }
    async with SessionLocal() as db:
        async with db.begin():
            locked = await db.get(ServiceSession, session_id)
            if locked and not locked.quality:
                locked.quality = quality
                await db.flush()
                return quality
    return None


def fire_and_forget_quality_score(session_id: str) -> None:
    """关闭主链路不等待：调度后台任务评分。"""
    try:
        import asyncio

        asyncio.ensure_future(_guarded_score(session_id))
    except RuntimeError:
        # 无事件循环（同步测试上下文）：跳过
        return


async def _guarded_score(session_id: str) -> None:
    try:
        await score_session(session_id)
    except Exception as exc:  # noqa: BLE001
        get_logger("service.quality").warning("quality score task failed session=%s: %s", session_id, exc)


__all__ = ["generate_summary", "fire_and_forget_summary", "score_session", "fire_and_forget_quality_score", "QUALITY_RULES_VERSION"]


# ---------- W2-6 自动摘要填单：会话摘要 → 工单草稿 ----------


def build_ticket_draft(summary: dict[str, Any], session_id: str) -> dict[str, Any]:
    """把质检摘要组装为工单草稿（坐席可改后提交）。"""
    text = str(summary.get("summary") or "").strip()
    emotion = str(summary.get("emotion") or "").strip()
    todos = [str(x) for x in (summary.get("todo") or []) if str(x).strip()][:3]
    title = (text[:40] + ("…" if len(text) > 40 else "")) or "会话跟进工单"
    content_lines = [f"会话：{session_id}", f"摘要：{text}"]
    if emotion:
        content_lines.append(f"情绪：{emotion}")
    if todos:
        content_lines.append("待办：" + "；".join(todos))
    return {"title": title, "content": "\n".join(content_lines)[:2000]}


async def generate_ticket_draft(session_id: str) -> dict[str, Any] | None:
    """基于（必要时先触发）会话摘要生成工单草稿，写入 session.meta.ticket_draft。"""
    summary = await generate_summary(session_id)
    if not summary:
        return None
    draft = build_ticket_draft(summary, session_id)
    async with SessionLocal() as db:
        async with db.begin():
            session = await db.get(ServiceSession, session_id)
            if not session:
                return None
            meta = dict(session.meta or {})
            meta["ticket_draft"] = draft
            session.meta = meta
            await db.flush()
    return draft


def fire_and_forget_ticket_draft(session_id: str) -> None:
    """关闭主链路不等待：摘要生成后再落草稿（任务内部先跑摘要，幂等）。"""

    async def _run() -> None:
        try:
            await generate_summary(session_id)
            await generate_ticket_draft(session_id)
        except Exception as exc:  # noqa: BLE001
            get_logger("service.quality").warning("ticket draft task failed session=%s: %s", session_id, exc)

    try:
        import asyncio

        asyncio.ensure_future(_run())
    except RuntimeError:
        return
