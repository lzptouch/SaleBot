"""评测线上采样（W5-4）：从真实会话抽样 → 脱敏 → 待复核用例 → 人工复核入集。

设计落位：静态 `tests/evals/sales_eval.jsonl` 保持**防篡改基线**（门禁锁定 SHA-256），
线上采样进入既有可编辑的 Mongo ``eval_cases`` 层（管理端评测页已对接），
复核通过（status=reviewed）后即可参与批量评测——避免运行时改动受门禁保护的文件。

脱敏规则：手机号 / 身份证 / 邮箱替换为占位标记；account_id 哈希化（不可逆）；
``anonymized=true`` 全程携带，复核界面可见。
"""

from __future__ import annotations

import hashlib
import re
from datetime import UTC, datetime
from typing import Any

from app.shared.mongo import collection

PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
IDCARD_RE = re.compile(r"\b\d{17}[\dXx]\b")
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
BANK_RE = re.compile(r"(?<!\d)\d{16,19}(?!\d)")

DEFAULT_SCENE = {"sales": "sales_price", "service": "service_return"}
SAMPLE_SOURCE = "online_sample"


def anonymize_text(text: str) -> str:
    """PII 占位替换；长数字优先（证件→卡号→手机）避免身份证被手机规则截断。"""
    cleaned = str(text or "")
    cleaned = IDCARD_RE.sub("[已脱敏-证件]", cleaned)
    cleaned = BANK_RE.sub("[已脱敏-卡号]", cleaned)
    cleaned = PHONE_RE.sub("[已脱敏-手机]", cleaned)
    cleaned = EMAIL_RE.sub("[已脱敏-邮箱]", cleaned)
    return cleaned.strip()


def _input_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


async def _collect_user_messages(domain: str, limit: int) -> list[tuple[str, str]]:
    """返回 [(来源标识, 原文)]；service 走 MySQL，sales 走 Mongo sales_messages。"""
    rows: list[tuple[str, str]] = []
    if domain == "service":
        from sqlalchemy import select

        from app.bootstrap.models import ServiceMessage
        from app.shared.db import SessionLocal

        async with SessionLocal() as db:
            messages = (
                await db.execute(
                    select(ServiceMessage.content, ServiceMessage.session_id)
                    .where(ServiceMessage.sender_role == "user")
                    .order_by(ServiceMessage.created_at.desc())
                    .limit(limit * 3)
                )
            ).all()
        rows = [(f"service:{session_id}", str(content)) for content, session_id in messages if str(content).strip()]
    elif domain == "sales":
        cursor = (
            collection("sales_messages")
            .find({"type": "user_message", "content": {"$nin": ["", None]}}, {"_id": 0, "thread_id": 1, "content": 1})
            .sort("seq", -1)
            .limit(limit * 3)
        )
        docs = await cursor.to_list(length=None)
        rows = [(f"sales:{doc.get('thread_id', '')}", str(doc.get("content", ""))) for doc in docs]
    return rows


async def _latest_prompt_ref(source_ref: str) -> str:
    """销售域尝试回填候选生成时的 prompt 版本（漏斗归因切片键）。"""
    if not source_ref.startswith("sales:"):
        return ""
    thread_id = source_ref.removeprefix("sales:")
    from sqlalchemy import desc as sql_desc
    from sqlalchemy import select as sql_select

    from app.bootstrap.models import SalesCandidate
    from app.shared.db import SessionLocal

    async with SessionLocal() as db:
        row = await db.scalar(
            sql_select(SalesCandidate.prompt_version)
            .where(SalesCandidate.thread_id == thread_id, SalesCandidate.prompt_version != "")
            .order_by(sql_desc(SalesCandidate.created_at))
            .limit(1)
        )
    return row or ""


async def sample_online(domain: str, limit: int, actor_id: str) -> dict[str, Any]:
    """抽样导入：脱敏 + 输入去重 + 写 eval_cases（pending_review）。"""
    if domain not in DEFAULT_SCENE:
        from app.shared.errors import DomainError

        raise DomainError("VALIDATION_ERROR", f"未知采样域: {domain}", 422)
    limit = max(1, min(200, limit))
    candidates = await _collect_user_messages(domain, limit)

    existing = await collection("eval_cases").find({}, {"_id": 0, "input": 1}).to_list(length=None)
    seen = {_input_hash(str(doc.get("input", ""))) for doc in existing}

    now = datetime.now(UTC).isoformat()
    imported, skipped = 0, 0
    for source_ref, raw in candidates:
        if imported >= limit:
            break
        cleaned = anonymize_text(raw)
        if not cleaned or len(cleaned) < 2:
            skipped += 1
            continue
        digest = _input_hash(cleaned)
        if digest in seen:
            skipped += 1
            continue
        seen.add(digest)
        case_id = f"online_{domain}_{digest}"
        case = {
            "id": case_id,
            "scene": DEFAULT_SCENE[domain],
            "input": cleaned[:500],
            "reference_answer": "",
            "expected_keywords": [],
            "rubric": "",
            "source": SAMPLE_SOURCE,
            "status": "pending_review",
            "anonymized": True,
            "prompt_ref": await _latest_prompt_ref(source_ref),
            "source_ref": hashlib.sha256(source_ref.encode("utf-8")).hexdigest()[:16],
            "updated_by": actor_id,
            "updated_at": now,
            "created_at": now,
        }
        await collection("eval_cases").update_one({"id": case_id}, {"$setOnInsert": case}, upsert=True)
        imported += 1
    return {"domain": domain, "requested": limit, "imported": imported, "skipped": skipped, "sampled_at": now}


async def review_sample(case_id: str, payload: dict[str, Any], actor_id: str) -> dict[str, Any]:
    """复核：approve → reviewed（可改场景/ rubric / 关键词）；discard → discarded。"""
    from app.shared.errors import DomainError

    action = str(payload.get("action") or "")
    if action not in {"approve", "discard"}:
        raise DomainError("VALIDATION_ERROR", "action 必须为 approve|discard", 422)
    doc = await collection("eval_cases").find_one({"id": case_id}, {"_id": 0})
    if not doc:
        raise DomainError("NOT_FOUND", "采样用例不存在", 404)
    status = "reviewed" if action == "approve" else "discarded"
    update: dict[str, Any] = {
        "status": status,
        "updated_by": actor_id,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    if action == "approve":
        if str(payload.get("scene") or ""):
            update["scene"] = str(payload["scene"])
        if str(payload.get("rubric") or ""):
            update["rubric"] = str(payload["rubric"]).strip()[:500]
        keywords = payload.get("expected_keywords")
        if isinstance(keywords, list):
            update["expected_keywords"] = [str(x)[:32] for x in keywords if str(x).strip()][:10]
    await collection("eval_cases").update_one({"id": case_id}, {"$set": update})
    return {**doc, **update}
