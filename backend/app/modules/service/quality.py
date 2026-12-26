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


__all__ = ["generate_summary", "fire_and_forget_summary"]
