"""跨域共享的 LLM 结构化任务：意图识别、引用处理、合规复核与评测裁判。"""

from __future__ import annotations

from typing import Any

from app.shared import llm as llm_core
from app.shared.config import settings
from app.shared.prompts import build_messages
from app.shared.security.injection_detector import wrap_untrusted_content


def _isolate(text: str, *, source: str) -> str:
    return wrap_untrusted_content(text, source=source) if settings.prompt_isolation_enabled else text

INTENTS = {"greeting", "price", "product", "shipping", "refund", "complaint", "human", "renewal", "general"}
PERSONAS = {"per_advisor", "per_associate", "per_advocate"}
RISKS = {"low", "medium", "high", "critical"}
FACT_KEYS = {"budget", "team_size", "interest", "lifecycle", "use_case", "timeline", "other"}
OPERATIONS = {"ADD", "UPDATE", "DELETE", "NONE"}


def _usage(usage: Any) -> dict[str, Any]:
    return {
        "provider": usage.provider,
        "model": usage.model,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "latency_ms": round(usage.latency_ms, 2),
    }


def _text(value: Any, default: str = "") -> str:
    return str(value).strip() if value is not None else default


def _risk(value: Any, default: str = "medium") -> str:
    risk = _text(value, default).lower()
    return risk if risk in RISKS else default


def _confidence(value: Any, default: float = 0.5) -> float:
    try:
        return min(1.0, max(0.0, float(value)))
    except (TypeError, ValueError):
        return default



async def analyze_intent(*, text: str, account_id: str, history: str, memory_context: str, domain: str = "sales") -> dict[str, Any]:
    prompt_name = "service/intent" if domain == "service" else "sales/intent"
    messages = build_messages(prompt_name, text=_isolate(text, source="user"), account_id=account_id, history=history or "（无）", memory_context=memory_context or "（无）")
    from app.shared.prompts import prompt_scope

    with prompt_scope(prompt_name):
        data, usage = await llm_core.get_gateway().chat_json(scene="intent", messages=messages, max_tokens=700)
    intent = _text(data.get("primary_intent"), "general").lower()
    llm_requires_human = bool(data.get("requires_human", False))
    facts = []
    for item in data.get("extracted_facts") or []:
        if not isinstance(item, dict):
            continue
        key = _text(item.get("fact_key"))
        value = _text(item.get("fact_value"))
        if key not in FACT_KEYS or not value:
            continue
        operation = _text(item.get("operation"), "ADD").upper()
        facts.append({
            "fact_key": key,
            "fact_value": value,
            "operation": operation if operation in OPERATIONS else "ADD",
            "confidence": _confidence(item.get("confidence"), 0.8),
        })
    need_human = (
        service_requires_human(text, intent, llm_requires_human)
        if domain == "service"
        else llm_requires_human or intent in {"complaint", "refund", "human"}
    )
    return {
        "intent": intent if intent in INTENTS else "general",
        "confidence": _confidence(data.get("confidence"), 0.5),
        "need_human": need_human,
        "emotion": _text(data.get("emotion"), "neutral"),
        "key_objection": _text(data.get("key_objection"), "none"),
        "risk_level": _risk(data.get("risk_level")),
        "facts": facts,
        "usage": _usage(usage),
    }


def _enrich_citations(raw: Any, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_doc = {str(c.get("doc_id")): c for c in chunks if c.get("doc_id")}
    enriched = []
    for item in (raw or []):
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("doc_id") or item.get("source") or "")
        if doc_id in by_doc:
            enriched.append({**by_doc[doc_id], **item, "score": by_doc[doc_id].get("score"), "chunk_id": by_doc[doc_id].get("chunk_id")})
        else:
            enriched.append(item)
    if not enriched and chunks:
        enriched.append(dict(chunks[0]))
    # W2-4：按相关度降序透出（用户端据此展示引用可信度；score 缺省排最后）
    enriched.sort(key=lambda c: float(c.get("score") or 0.0), reverse=True)
    return enriched[:5]


def _format_chunks(chunks: list[dict[str, Any]], *, isolate: bool = True) -> str:
    if not chunks:
        return "（无知识库片段）"
    body = "\n".join(f"[{i + 1}] doc_id={c.get('doc_id', '')} title={c.get('title', '')}\n{c.get('content', '')}" for i, c in enumerate(chunks))
    return wrap_untrusted_content(body, source="rag") if isolate and settings.prompt_isolation_enabled else body


SERVICE_ESCALATION_WORDS = (
    "投诉", "举报", "差评", "曝光", "维权", "315", "消协", "起诉", "诉讼",
    "转人工", "人工客服", "真人", "要人工", "找个人",
    "赔偿", "赔付", "索赔", "补偿", "退一赔三",
    "盗刷", "盗号", "冻结", "重复扣款",
    "退款不到账", "退款失败", "拒绝退款",
)


SERVICE_POLICY_HINTS = ("无理由", "退货", "换货", "退款", "运费险", "质保", "保修")
SERVICE_CONSULT_HINTS = ("吗", "怎么", "如何", "什么", "流程", "支持", "规则", "多久", "能否")


def service_requires_human(text: str, intent: str, llm_requires_human: bool) -> bool:
    """客服域转人工判定：明确升级诉求或人工意图才转，常规售后政策咨询不转。"""
    normalized = text.strip()
    inquiry_only = any(hint in normalized for hint in ("怎么投诉", "如何投诉", "投诉流程"))
    refund_overdue = "退款" in normalized and ("不到账" in normalized or "未到账" in normalized)
    if not inquiry_only and (refund_overdue or any(word in normalized for word in SERVICE_ESCALATION_WORDS)):
        return True
    if intent == "human":
        return True
    if not inquiry_only and any(hint in normalized for hint in SERVICE_POLICY_HINTS) and any(
        q in normalized for q in SERVICE_CONSULT_HINTS
    ):
        return False
    return llm_requires_human and not inquiry_only
