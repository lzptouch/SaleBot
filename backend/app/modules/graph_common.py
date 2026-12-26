"""销售与客服 LangGraph 共享的状态契约、检索降级与查询改写辅助。"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, TypedDict

from app.shared.config import settings
from app.shared.metrics import inc
from app.shared.rag import ExternalRagConfigError, ExternalRagError, rag_service
from app.shared.redis_client import redis_client


class AgentState(TypedDict, total=False):
    text: str
    account_id: str
    thread_id: str
    session_id: str
    current_phase: str
    memory_context: str
    image_analysis: dict[str, Any]
    history: str
    intent: str
    intent_confidence: float
    need_human: bool
    emotion: str
    key_objection: str
    facts: list[dict[str, Any]]
    intent_analysis: dict[str, Any]
    phase: str
    phase_from: str
    phase_target: str
    phase_reason: str
    phase_guarded: bool
    persona_id: str
    persona_reason: str
    strategy: str
    key_points: list[str]
    chunks: list[dict[str, Any]]
    cards: list[dict[str, Any]]
    generated_answer: str
    follow_up: str
    validation_status: str
    role_retry_count: int
    correction_instruction: str
    risk_level: str
    compliance_blocked: bool
    compliance: dict[str, Any]
    status: str
    citations: list[dict[str, Any]]
    rag_status: str
    rag_error: str
    rag_fail_count: int
    handoff_reason: str
    error: str
    error_detail: str
    on_delta: Callable[[str], Awaitable[None]]


def _rag_session_key(state: AgentState) -> str:
    return state.get("thread_id") or state.get("session_id") or state.get("account_id") or ""


def _rag_handoff_needed(state: AgentState) -> bool:
    return state.get("rag_status") == "error" and int(state.get("rag_fail_count") or 0) >= settings.rag_failure_handoff_threshold


async def note_rag_failure(session_key: str, rag_status: str) -> int:
    """记录同一会话的连续检索失败次数；成功或未配置时不触发转人工。

    未配置属于部署问题，直接以空证据降级生成；上游超时/5xx 才累计失败并
    在达到阈值后转人工。Redis 不可用时保守返回 0，不阻断对话。
    """
    if not session_key or rag_status != "error":
        if session_key:
            try:
                await redis_client.delete(f"salebot:rag:fail:{session_key}")
            except Exception as exc:
                import logging
                logging.getLogger("salebot").debug("rag fail counter reset suppressed %s: %s", type(exc).__name__, exc)
        return 0
    try:
        key = f"salebot:rag:fail:{session_key}"
        count = int(await redis_client.incr(key))
        await redis_client.expire(key, settings.handoff_timeout)
        return count
    except Exception:
        return 0


async def _search_chunks(query: str, *, top_k: int, state: AgentState) -> dict[str, Any]:
    session_key = _rag_session_key(state)
    try:
        chunks = await rag_service.search(query, top_k=top_k)
    except ExternalRagConfigError:
        return {"chunks": [], "rag_status": "unconfigured", "rag_fail_count": 0}
    except ExternalRagError as exc:
        inc("salebot_rag_degraded_total", {"reason": "upstream_error"})
        count = await note_rag_failure(session_key, "error")
        return {"chunks": [], "rag_status": "error", "rag_error": str(exc)[:200], "rag_fail_count": count}
    count = await note_rag_failure(session_key, "ok")
    return {"chunks": chunks, "rag_status": "ok", "rag_fail_count": count}


def _fail(state: AgentState, code: str, exc: BaseException) -> dict[str, Any]:
    return {"error": code, "error_detail": str(exc)[:300], "status": "failed"}


_INTENT_QUERY_HINTS = {
    "shipping": "订单发货后物流单号与配送时效查询",
    "refund": "退换货政策 无理由退货 条件",
    "price": "SaleBot 商品套餐 版本价格",
    "product": "SaleBot 商品套餐 功能介绍",
}


async def _enrich_query(text: str, history: str, intent: str = "") -> str:
    parts: list[str] = []
    if len(text.strip()) < 12 and history:
        parts.extend([line.split(": ", 1)[1] for line in history.splitlines() if line.startswith(("user_message:", "user:"))][-2:])
    parts.append(text)
    hint = _INTENT_QUERY_HINTS.get(intent, "")
    if hint and hint not in text:
        parts.append(hint)
    return " ".join(parts)
