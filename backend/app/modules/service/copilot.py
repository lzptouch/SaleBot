"""坐席实时 Copilot 建议（W2-5）：异步生成 + Redis 轮询投递。

契约（align-w2-service §三）：
- ``POST /agent/sessions/{id}/suggest`` 触发生成（已有 2 分钟内的新鲜建议时直接复用，幂等）；
- ``GET`` 轮询（或后续 WS `service.suggestion`）读取最新状态；
- 状态机：``generating`` → ``ok`` / ``error``；建议 TTL 5 分钟；
- LLM 上游不可用时落 ``error`` 状态（带可读原因），前端降级展示、不阻塞会话主链路。
"""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from typing import Any

from app.shared import llm as llm_core
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.prompts import build_messages
from app.shared.redis_client import redis_client

logger = logging.getLogger("salebot.copilot")

KEY_PREFIX = "copilot:suggest:"
TTL_SECONDS = 300
FRESH_SECONDS = 120


def _key(session_id: str) -> str:
    return f"{KEY_PREFIX}{session_id}"


async def _read(session_id: str) -> dict[str, Any] | None:
    raw = await redis_client.get(_key(session_id))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


async def _write(session_id: str, state: dict[str, Any]) -> None:
    await redis_client.set(_key(session_id), json.dumps(state, ensure_ascii=False), ex=TTL_SECONDS)


async def get_suggestion(session_id: str) -> dict[str, Any]:
    """读取当前建议状态（无则返回 idle）。"""
    return await _read(session_id) or {"status": "idle", "session_id": session_id}


async def request_suggestion(session_id: str, agent_id: str, account: Any = None) -> dict[str, Any]:
    """触发建议生成：新鲜建议直接复用（幂等）；否则置 generating 并后台生成。"""
    existing = await _read(session_id)
    if existing and existing.get("status") == "ok" and _is_fresh(existing):
        return existing
    if existing and existing.get("status") == "generating":
        return existing
    await _write(session_id, {"status": "generating", "session_id": session_id, "requested_by": agent_id, "requested_at": _now_iso()})
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(_guarded_generate(session_id, agent_id, account))
    except RuntimeError:
        # 无事件循环（同步测试上下文）：调用方改直接 await generate_suggestion
        logger.info("copilot generate not scheduled (no event loop) session=%s", session_id)
    return await _read(session_id) or {"status": "generating", "session_id": session_id}


def _is_fresh(state: dict[str, Any]) -> bool:
    from datetime import UTC, datetime

    try:
        created = datetime.fromisoformat(str(state.get("created_at", "")).replace("Z", "+00:00"))
    except ValueError:
        return False
    return (datetime.now(UTC) - created).total_seconds() < FRESH_SECONDS


def _now_iso() -> str:
    from datetime import UTC, datetime

    return datetime.now(UTC).isoformat()


async def _guarded_generate(session_id: str, agent_id: str, account: Any = None) -> None:
    try:
        await generate_suggestion(session_id, agent_id, account)
    except Exception as exc:  # noqa: BLE001 - 后台任务不向上传播
        logger.warning("copilot generate failed session=%s: %s", session_id, exc)
        try:
            await _write(session_id, {"status": "error", "session_id": session_id, "message": "智能建议生成失败，请稍后重试", "created_at": _now_iso()})
        except Exception as exc:  # noqa: BLE001 - Redis 故障不再级联
            logger.warning("copilot error state write failed session=%s: %s", session_id, exc)


async def generate_suggestion(session_id: str, agent_id: str, account: Any = None) -> dict[str, Any]:
    """同步生成建议（测试可直接 await；生产经 _guarded_generate 调度）。"""
    from sqlalchemy import select

    from app.bootstrap.models import ServiceMessage, ServiceSession

    async with SessionLocal() as db:
        session = await db.get(ServiceSession, session_id)
        if not session:
            raise DomainError("NOT_FOUND", "会话不存在", 404)
        if session.assignee_id and session.assignee_id != agent_id and getattr(account, "primary_role", "") != "admin":
            raise DomainError("FORBIDDEN", "仅会话归属坐席可生成建议", 403)
        rows = (
            await db.execute(select(ServiceMessage).where(ServiceMessage.session_id == session_id).order_by(ServiceMessage.seq.desc()).limit(12))
        ).scalars().all()
    transcript = "\n".join(f"{m.sender_role}: {m.content}" for m in reversed(rows))[:4000]
    last_user_text = next((m.content for m in reversed(rows) if m.sender_role == "user"), "")

    citations: list[dict[str, Any]] = []
    transcript_with_citations = "（无）"
    try:
        from app.shared.rag import rag_service

        chunks = await rag_service.search(last_user_text, top_k=3)
        citations = [{"title": c.get("title", "知识库"), "url": ""} for c in chunks[:3]]
        if chunks:
            transcript_with_citations = "\n".join(f"[{i + 1}] {c.get('title', '')}: {c.get('content', '')[:200]}" for i, c in enumerate(chunks[:3]))
    except Exception as exc:  # noqa: BLE001 - RAG 不可用不阻断建议生成
        logger.info("copilot rag skipped session=%s: %s", session_id, exc)

    messages = build_messages(
        "service/copilot",
        account_id=session.account_id,
        transcript=transcript or "（无对话）",
        citations=transcript_with_citations,
    )
    try:
        data, usage = await llm_core.get_gateway().chat_json(scene="service_copilot", messages=messages, temperature=0.3, max_tokens=400)
    except llm_core.LLMUnavailable:
        state = {"status": "error", "session_id": session_id, "message": "智能建议暂不可用（LLM 上游不可用），请人工回复", "created_at": _now_iso()}
        await _write(session_id, state)
        return state
    text = str(data.get("suggestion") or "").strip()
    if not text:
        state = {"status": "error", "session_id": session_id, "message": "建议内容为空，请重试", "created_at": _now_iso()}
        await _write(session_id, state)
        return state
    state = {
        "status": "ok",
        "session_id": session_id,
        "suggestion_id": f"sug-{uuid.uuid4().hex[:12]}",
        "text": text[:500],
        "citations": [c for c in (data.get("citations") or citations) if isinstance(c, dict)][:5],
        "model": getattr(usage, "model", "") if usage else "",
        "created_at": _now_iso(),
    }
    await _write(session_id, state)
    return state
