"""销售 7 节点 LangGraph 编排。"""

from __future__ import annotations

from typing import Any

from langgraph.graph import END, START, StateGraph

from app.modules.graph_common import AgentState, _enrich_query, _fail, _rag_handoff_needed, _search_chunks
from app.modules.sales import llm_tasks
from app.modules.sales import phase as phase_engine
from app.platform import compliance as compliance_engine
from app.shared import llm as llm_core
from app.shared import llm_tasks as shared_llm_tasks
from app.shared.db import SessionLocal
from app.shared.mongo import collection


async def _sales_history(thread_id: str) -> str:
    if not thread_id:
        return ""
    cursor = collection("sales_messages").find(
        {"thread_id": thread_id, "type": {"$in": ["user_message", "ai_sent", "human_sent"]}},
        {"_id": 0, "type": 1, "content": 1},
    ).sort("created_at", -1).limit(8)
    rows = await cursor.to_list(length=None)
    rows.reverse()
    return "\n".join(f"{r['type']}: {r['content']}" for r in rows)


async def sales_inbound(state: AgentState) -> dict[str, Any]:
    text = state["text"].strip()
    if not text:
        return _fail(state, "EMPTY_INPUT", ValueError("empty message"))
    return {"text": text, "history": await _sales_history(state.get("thread_id", ""))}


async def sales_intent(state: AgentState) -> dict[str, Any]:
    try:
        analysis = await shared_llm_tasks.analyze_intent(
            text=state["text"],
            account_id=state.get("account_id", ""),
            history=state.get("history", ""),
            memory_context=state.get("memory_context", ""),
        )
        return {
            "intent": analysis["intent"],
            "intent_confidence": analysis["confidence"],
            "need_human": analysis["need_human"],
            "emotion": analysis["emotion"],
            "key_objection": analysis["key_objection"],
            "risk_level": analysis["risk_level"],
            "facts": analysis["facts"],
            "intent_analysis": analysis,
        }
    except llm_core.LLMError as exc:
        return _fail(state, "INTENT_LLM_UNAVAILABLE", exc)


async def sales_strategy(state: AgentState) -> dict[str, Any]:
    current = phase_engine.normalize(state.get("current_phase"))
    allowed = phase_engine.allowed_next(current)
    try:
        plan = await llm_tasks.plan_strategy(
            text=state["text"],
            intent={
                "primary_intent": state.get("intent", "general"),
                "emotion": state.get("emotion", "neutral"),
                "key_objection": state.get("key_objection", "none"),
            },
            current_phase=current,
            allowed_phases=allowed,
            memory_context=state.get("memory_context", ""),
        )
    except llm_core.LLMError as exc:
        return _fail(state, "STRATEGY_LLM_UNAVAILABLE", exc)
    target = plan["target_phase"]
    if state.get("need_human") and "HIGH_STAKES" in allowed:
        target = "HIGH_STAKES"
    if target not in allowed:
        target = phase_engine.next_phase(current, state.get("intent", "general"), state["text"])[0]
    role_map = {"per_advisor": "PRIMARY_ADVISOR", "per_associate": "SERVICE_ASSOCIATE", "per_advocate": "PEER_ADVOCATE"}
    completed_actions: dict[str, Any] = {}
    user_profile: dict[str, Any] = {}
    thread_id = state.get("thread_id", "")
    if thread_id:
        from app.bootstrap.models import CustomerProfile
        from app.modules.sales.guards.phase_transition_guard import detect_phase_milestones

        conversation = await collection("conversations").find_one({"thread_id": thread_id}, {"completed_actions": 1}) or {}
        cursor = collection("sales_messages").find(
            {"thread_id": thread_id, "type": {"$in": ["user_message", "image_message", "ai_sent", "human_sent"]}},
            {"_id": 0, "type": 1, "content": 1, "attachments": 1},
        ).sort("created_at", -1).limit(50)
        recent = list(reversed(await cursor.to_list(length=None)))
        detected = detect_phase_milestones(recent, current)
        completed_actions = {**(conversation.get("completed_actions") or {}), **detected}
        if completed_actions != (conversation.get("completed_actions") or {}):
            await collection("conversations").update_one(
                {"thread_id": thread_id},
                {"$set": {"completed_actions": completed_actions}},
            )
        if state.get("account_id"):
            async with SessionLocal() as db:
                profile = await db.get(CustomerProfile, state["account_id"])
                if profile is not None:
                    user_profile = {k: v for k, v in profile.__dict__.items() if not k.startswith("_")}
    guarded = phase_engine.evaluate_transition(
        previous=current,
        proposed=target,
        role_type=role_map.get(plan["persona_id"], "PEER_ADVOCATE"),
        primary_intent=state.get("intent", "general"),
        completed_actions=completed_actions,
        user_profile=user_profile,
    )
    return {
        **plan,
        "phase_from": current,
        "phase": guarded.phase.value,
        "phase_target": target,
        "phase_guarded": guarded.phase_guarded,
    }


async def sales_retrieve(state: AgentState) -> dict[str, Any]:
    from app.modules.mall import search as mall_search

    query = await _enrich_query(state["text"], state.get("history", ""), state.get("intent", ""))
    rag = await _search_chunks(query, top_k=4, state=state)
    cards: list[dict[str, Any]] = []
    if state.get("intent") in {"price", "product", "renewal", "general", "sales"}:
        # 检索式推荐：按用户问题关键字匹配在售商品（替代旧的「在售前 4 个」），
        # 卡片带 id/product_url，前端可渲染「去购买」直达详情或对话式下单。
        cards = await mall_search.search_products(state["text"], limit=4)
    return {"cards": cards, **rag}


async def sales_answer(state: AgentState) -> dict[str, Any]:
    from app.modules.sales.persona import format_examples, search_examples

    try:
        examples = await search_examples(
            state.get("persona_id", "per_advocate"),
            state["text"],
            intent=state.get("intent", ""),
            exclude_account_id=state.get("account_id", ""),
        )
        return await llm_tasks.generate_sales_answer(
            text=state["text"],
            persona_id=state.get("persona_id", "per_advocate"),
            persona_reason=state.get("persona_reason", ""),
            phase=state.get("phase", "TRUST_BUILDING"),
            strategy=(state.get("strategy", "") + "\n阶段流模式:\n" + phase_engine.stage_patterns(state.get("phase", "TRUST_BUILDING"))).strip(),
            key_points=state.get("key_points", []),
            chunks=state.get("chunks", []),
            cards=state.get("cards", []),
            memory_context=state.get("memory_context", ""),
            speech_examples=format_examples(examples),
            correction_instruction=state.get("correction_instruction", ""),
            image_analysis=state.get("image_analysis") or {},
        )
    except llm_core.LLMError as exc:
        return _fail(state, "ANSWER_LLM_UNAVAILABLE", exc)


async def sales_role_validation(state: AgentState) -> dict[str, Any]:
    from app.platform.agent.role_contract import validate_role_answer

    if state.get("error"):
        return {"validation_status": "failed"}
    report = compliance_engine.classify(state.get("generated_answer", ""))
    if report["blocked"]:
        return {"validation_status": "failed"}
    check = validate_role_answer(state.get("generated_answer", ""), state.get("persona_id", "per_advocate"))
    if check.ok:
        return {"validation_status": "valid", "correction_instruction": ""}
    if int(state.get("role_retry_count") or 0) < 1:
        rewritten = await sales_answer({
            **state,
            "correction_instruction": check.correction_instruction,
            "role_retry_count": 1,
        })
        if rewritten.get("error"):
            return {**rewritten, "validation_status": "failed"}
        second_report = compliance_engine.classify(rewritten.get("generated_answer", ""))
        second_check = validate_role_answer(rewritten.get("generated_answer", ""), state.get("persona_id", "per_advocate"))
        if not second_report["blocked"] and second_check.ok:
            return {**rewritten, "validation_status": "valid", "correction_instruction": "", "role_retry_count": 1}
        return {**rewritten, "validation_status": "failed", "error": "ROLE_CONTRACT_VIOLATION", "role_retry_count": 1}
    return {"validation_status": "failed", "error": "ROLE_CONTRACT_VIOLATION", "correction_instruction": check.correction_instruction}


async def sales_output(state: AgentState) -> dict[str, Any]:
    if state.get("error"):
        return {
            "status": "failed",
            "compliance": {**compliance_engine.classify(state.get("generated_answer", "")), "llm_status": "unavailable"},
            "risk_level": "high",
        }
    text = state.get("generated_answer", "")
    try:
        report = await compliance_engine.classify_with_llm(text)
    except llm_core.LLMError as exc:
        base = compliance_engine.classify(text)
        return {
            "status": "failed",
            "compliance": {**base, "needs_review": True, "llm_status": "unavailable"},
            "risk_level": "high",
            "error": "COMPLIANCE_LLM_UNAVAILABLE",
            "error_detail": str(exc)[:300],
        }
    if report["blocked"]:
        return {"status": "blocked", "compliance": report, "risk_level": "critical", "error": "COMPLIANCE_BLOCKED"}
    if _rag_handoff_needed(state):
        return {
            "status": "handoff_required",
            "handoff_reason": "rag_unavailable",
            "compliance": report,
            "risk_level": "high",
        }
    if state.get("need_human"):
        return {
            "status": "handoff_required",
            "compliance": report,
            "risk_level": "critical" if state.get("intent") == "complaint" else "high",
        }
    if report["needs_review"]:
        return {"status": "succeeded", "compliance": report, "risk_level": "high"}
    risk = "low" if state.get("intent") in {"greeting", "general", "product", "shipping", "renewal"} else "medium"
    return {"status": "succeeded", "compliance": report, "risk_level": risk}


def sales_after_intent(state: AgentState) -> str:
    return "output_generation" if state.get("error") else "strategy_analysis"


def sales_route(state: AgentState) -> str:
    return "answer_generation" if state.get("intent") in {"greeting", "complaint", "refund", "human"} else "rag_query"


def build_sales_graph():
    graph = StateGraph(AgentState)
    graph.add_node("user_message_handler_node", sales_inbound)
    graph.add_node("intent_analysis_node", sales_intent)
    graph.add_node("strategy_analysis_node", sales_strategy)
    graph.add_node("rag_query_node", sales_retrieve)
    graph.add_node("answer_generation_node", sales_answer)
    graph.add_node("role_validation_node", sales_role_validation)
    graph.add_node("output_generation_node", sales_output)
    graph.add_edge(START, "user_message_handler_node")
    graph.add_edge("user_message_handler_node", "intent_analysis_node")
    graph.add_conditional_edges("intent_analysis_node", sales_after_intent, {
        "strategy_analysis": "strategy_analysis_node",
        "output_generation": "output_generation_node",
    })
    graph.add_conditional_edges("strategy_analysis_node", sales_route, {"rag_query": "rag_query_node", "answer_generation": "answer_generation_node"})
    graph.add_edge("rag_query_node", "answer_generation_node")
    graph.add_edge("answer_generation_node", "role_validation_node")
    graph.add_edge("role_validation_node", "output_generation_node")
    graph.add_edge("output_generation_node", END)
    return graph.compile()


sales_graph = build_sales_graph()
