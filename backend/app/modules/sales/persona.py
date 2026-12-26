"""坐席话术脱敏 few-shot 自学习（移植 SaleHelper `persona_speech_learning`）。

捕获（写）：坐席直发 `send_sales_agent_message` 后 fire-and-forget 采集
`(最近用户问题, 坐席回复)`，脱敏后按 `(role_type, lang, intent)` 分桶入库。
检索（读）：生成销售回答时按同人设/角色 + 意图检索 top-K 注入 Prompt，
无匹配或异常时返回空列表，不影响主流程。
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from difflib import SequenceMatcher
from typing import Any

from app.platform.agent.role_contract import normalize_role_type
from app.shared.config import settings
from app.shared.logger import get_logger
from app.shared.mongo import collection
from app.shared.security.injection_detector import wrap_untrusted_content

logger = get_logger(__name__)

COLLECTION_NAME = "persona_speech_examples"
ANY_INTENT = "any"

_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}\b")
_LONG_NUMBER_RE = re.compile(r"(?<!\w)[+]?\d[\d\s().-]{4,}\d(?!\w)")
_MONEY_OR_PERCENT_RE = re.compile(r"(?<!\w)(?:[$€£¥]\s*)?\d+(?:[.,]\d+)?\s*(?:%|元|块|万|USD|EUR|GBP|AUD|CNY)?(?!\w)", re.IGNORECASE)
_CJK_RE = re.compile(r"[一-鿿]")
_NORMALIZE_RE = re.compile(r"[^\w\s]", re.UNICODE)
_EXCLUDE_MARKERS = ("untrusted_content", "wa.me/", "chat.whatsapp.com")


def sanitize_style_sample(text: Any, *, max_length: int = 600) -> str:
    value = str(text or "").strip()
    if not value:
        return ""
    value = _URL_RE.sub("[LINK]", value)
    value = _EMAIL_RE.sub("[EMAIL]", value)
    value = _LONG_NUMBER_RE.sub("[NUMBER]", value)
    value = _MONEY_OR_PERCENT_RE.sub("[NUMBER]", value)
    value = re.sub(r"[ \t]+", " ", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    return value[:max_length]


def passes_quality_gate(answer_text: str) -> bool:
    if not answer_text or len(answer_text.replace(" ", "")) < settings.persona_speech_min_answer_length:
        return False
    return not any(marker in answer_text for marker in _EXCLUDE_MARKERS)


def detect_lang(text: str) -> str:
    cjk = len(_CJK_RE.findall(text or ""))
    letters = len(re.findall(r"[a-zA-Z]", text or ""))
    return "zh" if cjk >= max(2, letters * 0.2) else "en"


def _tokens(text: str) -> set[str]:
    t = (text or "").lower()
    if _CJK_RE.search(t):
        return {t[i : i + 2] for i in range(len(t) - 1) if _CJK_RE.search(t[i : i + 2])}
    return set(re.findall(r"[a-z0-9]{2,}", t))


def lexical_overlap(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def _normalized(text: str) -> str:
    return _NORMALIZE_RE.sub(" ", (text or "").lower())


def near_duplicate(a: Mapping[str, Any], b: Mapping[str, Any], *, threshold: float = 0.9) -> bool:
    na, nb = _normalized(str(a.get("question", "")) + str(a.get("answer", ""))), _normalized(
        str(b.get("question", "")) + str(b.get("answer", ""))
    )
    if not na or not nb:
        return False
    return SequenceMatcher(None, na, nb).ratio() >= threshold


def build_example(persona_id: str, role_type: str, intent: str, question: str, answer: str, *, account_id: str = "") -> dict[str, Any] | None:
    question_san = sanitize_style_sample(question)
    answer_san = sanitize_style_sample(answer)
    if not question_san or not passes_quality_gate(answer_san):
        return None
    role = normalize_role_type(role_type)
    lang = detect_lang(answer_san or question_san)
    bucket_intent = intent or ANY_INTENT
    raw_id = "|".join([role, lang, persona_id or role, bucket_intent, question_san, answer_san])
    return {
        "_id": hashlib.sha256(raw_id.encode("utf-8")).hexdigest(),
        "persona_id": persona_id or role,
        "role_type": role,
        "intent": bucket_intent,
        "lang": lang,
        "question": question_san,
        "answer": answer_san,
        "account_id": account_id,
        "weight": 1,
        "updated_at": datetime.now(UTC).isoformat(),
    }


def rank_examples(candidates: Iterable[Mapping[str, Any]], *, current_text: str, exact_intent: str, limit: int = 4) -> list[dict[str, str]]:
    scored = sorted(
        candidates,
        key=lambda e: (
            int(str(e.get("intent") or "") != exact_intent),
            -lexical_overlap(str(e.get("question", "")), current_text),
            -int(e.get("weight") or 0),
        ),
    )
    selected: list[dict[str, str]] = []
    for example in scored:
        if any(near_duplicate(example, item) for item in selected):
            continue
        selected.append({"question": str(example.get("question") or ""), "answer": str(example.get("answer") or "")})
        if len(selected) >= limit:
            break
    return selected


def format_examples(examples: list[dict[str, str]]) -> str:
    if not examples:
        return "（无）"
    body = "\n".join(f"客户：{item['question']}\n坐席：{item['answer']}" for item in examples)
    return wrap_untrusted_content(body, source="persona_fewshot", max_len=2400) if settings.prompt_isolation_enabled else body


class PersonaSpeechRepository:
    def __init__(self) -> None:
        self._col = collection(COLLECTION_NAME)

    async def ensure_indexes(self) -> None:
        await self._col.create_index([("role_type", 1), ("lang", 1), ("intent", 1)])
        await self._col.create_index([("persona_id", 1), ("role_type", 1)])

    async def upsert(self, example: Mapping[str, Any]) -> None:
        insert_fields = {k: v for k, v in example.items() if k != "weight"}
        await self._col.update_one({"_id": example["_id"]}, {"$setOnInsert": insert_fields, "$inc": {"weight": 1}}, upsert=True)
        query = {"role_type": example["role_type"], "lang": example["lang"], "intent": example["intent"]}
        while await self._col.count_documents(query) > settings.persona_speech_max_per_bucket:
            await self._col.find_one_and_delete(query, sort=[("weight", 1), ("updated_at", 1)])

    async def search(self, role_type: str, text: str, *, persona_id: str = "", exclude_account_id: str = "", intent: str = "", limit: int = 4) -> list[dict[str, str]]:
        role = normalize_role_type(role_type)
        lang = detect_lang(text)
        exact_intent = intent or ANY_INTENT
        candidates: list[dict[str, Any]] = []
        for bucket in (exact_intent, ANY_INTENT):
            cursor = self._col.find({"role_type": role, "lang": lang, "intent": bucket}).sort([("weight", -1), ("updated_at", -1)]).limit(settings.persona_speech_max_per_bucket)
            candidates.extend(dict(doc) for doc in await cursor.to_list(length=settings.persona_speech_max_per_bucket))
        # 不把当前客户自己的原话作为 few-shot 回流
        if exclude_account_id:
            candidates = [e for e in candidates if str(e.get("account_id") or "") != exclude_account_id]
        return rank_examples(candidates, current_text=text, exact_intent=exact_intent, limit=max(1, min(limit, settings.persona_speech_inject_count)))


async def ensure_persona_speech_indexes() -> None:
    try:
        await PersonaSpeechRepository().ensure_indexes()
    except Exception as exc:
        logger.warning("[PersonaSpeech] ensure_indexes failed: %s", exc)


async def capture_agent_reply(account_id: str, thread_id: str, reply: str) -> None:
    if not settings.persona_speech_learning_enabled:
        return
    try:
        from sqlalchemy import select

        from app.bootstrap.models import SalesCandidate
        from app.shared.db import SessionLocal


        latest_user = await collection("sales_messages").find_one({"thread_id": thread_id, "type": "user_message"}, sort=[("created_at", -1)])
        question = str((latest_user or {}).get("display_text") or (latest_user or {}).get("content") or "")
        async with SessionLocal() as db:
            candidate = await db.scalar(select(SalesCandidate).where(SalesCandidate.thread_id == thread_id).order_by(SalesCandidate.created_at.desc()))
        example = build_example(
            getattr(candidate, "persona_id", "") or "per_advocate",
            getattr(candidate, "persona_id", "") or "per_advocate",
            "",
            question,
            reply,
            account_id=account_id,
        )
        if example is not None:
            await PersonaSpeechRepository().upsert(example)
    except Exception as exc:
        logger.debug("[PersonaSpeech] capture suppressed: %s", exc)


async def search_examples(persona_id: str, text: str, *, intent: str = "", exclude_account_id: str = "") -> list[dict[str, str]]:
    if not settings.persona_speech_learning_enabled:
        return []
    try:
        return await PersonaSpeechRepository().search(persona_id, text, persona_id=persona_id, exclude_account_id=exclude_account_id, intent=intent)
    except Exception as exc:
        logger.debug("[PersonaSpeech] search suppressed: %s", exc)
        return []
