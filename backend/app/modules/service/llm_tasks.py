"""客服域 LLM 任务：强升级规则判定与流式/非流式客服回答生成。"""

from __future__ import annotations

import json
from typing import Any

from app.shared import llm as llm_core

#: 客服域强升级规则（对齐 KAiSupport HUMAN_REQUIRED_RULES）：命中即转人工，
#: 常规退货政策/流程咨询不在此列，交由 RAG 检索回答。
from app.shared.llm_tasks import (
    _enrich_citations,
    _format_chunks,
    _isolate,
    _text,
    _usage,
)
from app.shared.llm_tasks import service_requires_human as service_requires_human
from app.shared.prompts import build_messages


async def generate_service_answer(
    *,
    text: str,
    chunks: list[dict[str, Any]],
    cards: list[dict[str, Any]],
    history: str,
    memory_context: str = "",
    image_analysis: dict[str, Any] | None = None,
    on_delta: Any = None,
) -> dict[str, Any]:
    gateway = llm_core.get_gateway()
    image_text = json.dumps(image_analysis, ensure_ascii=False) if image_analysis else "（无）"
    if on_delta is None:
        messages = build_messages(
            "service/answer",
            text=_isolate(text, source="user"),
            chunks=_format_chunks(chunks),
            cards=json.dumps(cards, ensure_ascii=False) if cards else "（无）",
            image_analysis=image_text,
            history=history or "（无）",
            memory_context=memory_context or "（无）",
        )
        data, usage = await gateway.chat_json(scene="service_answer", messages=messages, temperature=0.2, max_tokens=900)
        answer = _text(data.get("answer"))
        if not answer:
            raise llm_core.LLMFormatError("客服回答为空", retryable=True)
        return {
            "generated_answer": answer,
            "need_human": bool(data.get("need_human", False)),
            "citations": _enrich_citations(data.get("citations"), chunks),
            "follow_up": _text(data.get("follow_up")),
            "usage": _usage(usage),
        }
    messages = build_messages(
        "service/answer_stream",
        text=_isolate(text, source="user"),
        chunks=_format_chunks(chunks),
        cards=json.dumps(cards, ensure_ascii=False) if cards else "（无）",
        image_analysis=image_text,
        history=history or "（无）",
        memory_context=memory_context or "（无）",
    )
    usage = await gateway.stream_chat(scene="service_answer", messages=messages, temperature=0.2, max_tokens=900, on_delta=on_delta)
    answer = usage.text.strip()
    if not answer:
        raise llm_core.LLMFormatError("客服流式回答为空", retryable=True)
    used = []
    for index, chunk in enumerate(chunks, start=1):
        if f"[{index}]" in answer:
            used.append({"n": index, **chunk})
    return {"generated_answer": answer, "need_human": False, "citations": used, "follow_up": "", "usage": usage}
