"""客服 8 节点 LangGraph 编排（含并行检索/商品工具与真流式输出）。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select

from app.modules.graph_common import AgentState, _enrich_query, _fail, _rag_handoff_needed, _search_chunks
from app.modules.service import llm_tasks
from app.platform import compliance as compliance_engine
from app.shared import llm as llm_core
from app.shared import llm_tasks as shared_llm_tasks
from app.shared.db import SessionLocal


async def _service_history(session_id: str) -> str:
    if not session_id:
        return ""

    from app.bootstrap.models import ServiceMessage

    async with SessionLocal() as db:
        rows = (await db.execute(select(ServiceMessage).where(ServiceMessage.session_id == session_id).order_by(ServiceMessage.seq.desc()).limit(8))).scalars().all()
    return "\n".join(f"{r.sender_role}: {r.content}" for r in reversed(rows))


async def service_inbound(state: AgentState) -> dict[str, Any]:
    from app.platform import memory

    text = state["text"].strip()
    if not text:
        return _fail(state, "EMPTY_INPUT", ValueError("empty message"))
    account_id = state.get("account_id", "")
    session_id = state.get("session_id", "")
    history = await _service_history(session_id)
    memory_context = await memory.context_for(account_id, ref_id=session_id, domain="service", query_text=text) if account_id else ""
    return {"text": text, "history": history, "memory_context": memory_context}


async def service_intent(state: AgentState) -> dict[str, Any]:
    try:
        analysis = await shared_llm_tasks.analyze_intent(
            text=state["text"],
            account_id=state.get("account_id", ""),
            history=state.get("history", ""),
            memory_context=state.get("memory_context", ""),
            domain="service",
        )
        return {
            "intent": analysis["intent"],
            "intent_confidence": analysis["confidence"],
            "need_human": analysis["need_human"],
            "risk_level": analysis["risk_level"],
            "facts": analysis["facts"],
        }
    except llm_core.LLMError as exc:
        return {**_fail(state, "INTENT_LLM_UNAVAILABLE", exc), "need_human": True}


async def service_retrieve(state: AgentState) -> dict[str, Any]:
    if state.get("need_human") or state.get("error"):
        return {"chunks": []}
    query = await _enrich_query(state["text"], state.get("history", ""), state.get("intent", ""))
    return await _search_chunks(query, top_k=5, state=state)


PRODUCT_WORDS = ["商品", "产品", "库存", "购物车", "套餐", "多少钱"]


async def service_tools(state: AgentState) -> dict[str, Any]:
    from app.modules.mall import search as mall_search
    from app.modules.service import mall_tools

    cards: list[dict[str, Any]] = []
    intent = state.get("intent", "")
    text = state["text"]
    # 售后意图优先查订单/退款快照：命中订单卡就跳过商品卡，避免一轮塞两类卡。
    if mall_tools.wants_order_lookup(text, intent):
        order_card = await mall_tools.order_status_card(state.get("account_id", ""))
        if order_card:
            cards.append(order_card)
        if intent == "refund":
            refund_card = await mall_tools.refund_progress_card(state.get("account_id", ""))
            if refund_card:
                cards.append(refund_card)
        return {"cards": cards}
    if not any(word in text for word in PRODUCT_WORDS):
        return {"cards": []}
    # 统一商品卡结构（modules/mall/search 已保证 float 价格），替换旧的「在售前 4 个」拍脑袋逻辑。
    return {"cards": await mall_search.search_products(text, limit=4)}


async def service_answer(state: AgentState) -> dict[str, Any]:
    if _rag_handoff_needed(state):
        return {
            "generated_answer": "知识库暂时不可用，已为您转接人工客服。",
            "citations": [],
            "need_human": True,
            "handoff_reason": "rag_unavailable",
        }
    if state.get("need_human") or state.get("error"):
        return {"generated_answer": "正在为您转接人工客服，请稍候。", "citations": []}
    on_delta = state.get("on_delta")
    writer = None
    if on_delta is not None:
        try:
            writer = get_stream_writer()
        except Exception:
            writer = None
    if writer is not None:
        async def _emit(delta: str) -> None:
            writer({"delta": delta})
            await on_delta(delta)
        callback = _emit
    else:
        callback = on_delta
    try:
        result = await llm_tasks.generate_service_answer(
            text=state["text"],
            chunks=state.get("chunks", []),
            cards=state.get("cards", []),
            history=state.get("history", ""),
            memory_context=state.get("memory_context", ""),
            image_analysis=state.get("image_analysis") or {},
            on_delta=callback,
        )
        return result
    except llm_core.LLMError:
        if callback is not None:
            # 已流出的文本无法撤回，返回错误让上层走转人工而不是重复输出。
            return {"generated_answer": "", "citations": [], "need_human": True, "error": "STREAM_LLM_UNAVAILABLE"}
        fallback = "智能客服暂时无法生成回答，正在为您转接人工客服。"
        return {"generated_answer": fallback, "citations": [], "need_human": True, "error": "ANSWER_LLM_UNAVAILABLE"}


async def service_guard(state: AgentState) -> dict[str, Any]:
    text = state.get("generated_answer", "")
    if not text:
        return {"need_human": True, "risk_level": "high", "compliance": compliance_engine.classify(text)}
    try:
        report = await compliance_engine.classify_with_llm(text)
    except llm_core.LLMError:
        return {
            "generated_answer": "该问题需要人工核实，我正在为您转接客服。" if not state.get("on_delta") else text,
            "need_human": True,
            "risk_level": "high",
            "compliance": {**compliance_engine.classify(text), "llm_status": "unavailable"},
        }
    if report["blocked"]:
        # 流式已出 token 时也不能保留违规内容：统一替换为固定提示语，由上层下发 message.replaced
        return {
            "generated_answer": "该问题需要人工核实，我正在为您转接客服。",
            "need_human": True,
            "risk_level": "critical",
            "compliance_blocked": True,
            "compliance": report,
        }
    if report["needs_review"]:
        return {"risk_level": "high", "compliance": report}
    return {"risk_level": "low", "compliance": report}


async def service_handoff_decision(state: AgentState) -> dict[str, Any]:
    if state.get("handoff_reason") == "rag_unavailable":
        return {"status": "handoff_required", "handoff_reason": "rag_unavailable"}
    need_human = bool(state.get("need_human") or state.get("error") or state.get("risk_level") in {"high", "critical"} and state.get("compliance", {}).get("blocked"))
    return {"status": "handoff_required" if need_human else "succeeded"}


async def service_output(state: AgentState) -> dict[str, Any]:
    return {"status": state.get("status", "succeeded")}


def build_service_graph():
    graph = StateGraph(AgentState)
    graph.add_node("inbound", service_inbound)
    graph.add_node("intent", service_intent)
    graph.add_node("retrieve", service_retrieve)
    graph.add_node("tool", service_tools)
    graph.add_node("answer", service_answer)
    graph.add_node("guard", service_guard)
    graph.add_node("handoff_decision", service_handoff_decision)
    graph.add_node("output", service_output)
    graph.add_edge(START, "inbound")
    graph.add_edge("inbound", "intent")
    graph.add_edge("intent", "retrieve")
    graph.add_edge("intent", "tool")
    graph.add_edge("retrieve", "answer")
    graph.add_edge("tool", "answer")
    graph.add_edge("answer", "guard")
    graph.add_edge("guard", "handoff_decision")
    graph.add_edge("handoff_decision", "output")
    graph.add_edge("output", END)
    return graph.compile()


async def run_service_graph(state: AgentState) -> dict[str, Any]:
    return await service_graph.ainvoke(state)


async def stream_service_graph(state: AgentState, on_delta: Callable[[str], Awaitable[None]]) -> dict[str, Any]:
    state["on_delta"] = on_delta
    final: dict[str, Any] = {}
    async for mode, payload in service_graph.astream(state, stream_mode=["custom", "values"]):
        if mode == "values":
            final = payload
    return final


service_graph = build_service_graph()
