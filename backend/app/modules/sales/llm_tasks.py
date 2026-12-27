"""销售域 LLM 任务：策略规划与销售话术生成。"""

from __future__ import annotations

import json
from typing import Any

from app.shared import llm as llm_core
from app.shared.llm_tasks import PERSONAS, _enrich_citations, _format_chunks, _isolate, _risk, _text, _usage
from app.shared.prompts import build_messages


async def plan_strategy(*, text: str, intent: dict[str, Any], current_phase: str, allowed_phases: list[str], memory_context: str) -> dict[str, Any]:
    messages = build_messages(
        "sales/strategy",
        text=_isolate(text, source="user"),
        intent_json=json.dumps({k: v for k, v in intent.items() if k not in {"facts", "usage"}}, ensure_ascii=False),
        current_phase=current_phase,
        allowed_phases=", ".join(allowed_phases),
        memory_context=memory_context or "（无）",
    )
    from app.shared.prompts import prompt_scope

    with prompt_scope("sales/strategy"):
        data, usage = await llm_core.get_gateway().chat_json(scene="strategy", messages=messages, max_tokens=700)
    persona = _text(data.get("persona_id"))
    target = _text(data.get("target_phase")).upper()
    points = [str(x).strip() for x in (data.get("key_points") or []) if str(x).strip()][:4]
    return {
        "persona_id": persona if persona in PERSONAS else "per_advocate",
        "persona_reason": _text(data.get("persona_reason"), "根据客户诉求选择人设"),
        "target_phase": target if target in allowed_phases else current_phase,
        "phase_reason": _text(data.get("phase_reason")),
        "strategy": _text(data.get("strategy"), "先回应问题，再澄清需求"),
        "key_points": points,
        "risk_level": _risk(data.get("risk_level")),
        "usage": _usage(usage),
    }


async def generate_sales_answer(
    *,
    text: str,
    persona_id: str,
    persona_reason: str,
    phase: str,
    strategy: str,
    key_points: list[str],
    chunks: list[dict[str, Any]],
    cards: list[dict[str, Any]] | None = None,
    memory_context: str,
    speech_examples: str = "（无）",
    correction_instruction: str = "",
    image_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    messages = build_messages(
        "sales/actor",
        text=_isolate(text, source="user"),
        persona_id=persona_id,
        persona_reason=persona_reason,
        phase=phase,
        strategy=strategy,
        key_points="、".join(key_points) or "回应客户问题",
        chunks=_format_chunks(chunks),
        cards=json.dumps(cards, ensure_ascii=False) if cards else "（无）",
        image_analysis=json.dumps(image_analysis, ensure_ascii=False) if image_analysis else "（无）",
        memory_context=memory_context or "（无）",
        speech_examples=speech_examples or "（无）",
        correction_instruction=correction_instruction,
    )
    from app.shared.context import prompt_ref_var
    from app.shared.prompts import prompt_scope

    with prompt_scope("sales/actor"):
        data, usage = await llm_core.get_gateway().chat_json(scene="answer", messages=messages, temperature=0.3, max_tokens=900)
        prompt_ref = prompt_ref_var.get("")
    answer = _text(data.get("answer"))
    if not answer:
        raise llm_core.LLMFormatError("销售回答为空", retryable=True)
    return {
        "generated_answer": answer,
        "citations": _enrich_citations(data.get("citations"), chunks),
        "risk_level": _risk(data.get("risk_level")),
        "follow_up": _text(data.get("follow_up")),
        "prompt_ref": prompt_ref,
        "usage": _usage(usage),
    }
