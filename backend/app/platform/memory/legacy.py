"""跨域记忆：事件流、事实、摘要。

源项目 SaleHelper 的记忆体系分三层——事件（发生了什么）、事实（客户是谁、
要什么）、摘要（这段对话讲了什么）。SaleBot 之前只有会话消息，没有可供检索
与注入的记忆层，导致「这个客户上一轮说过预算 5 万」在下一轮就丢了。

本模块提供三件事：

1. ``record_event``：把销售/客服/审核域的关键动作写成事件，作为可回放的
   真相流；同时 ``extract_facts`` 从用户原话里抽取预算、人数、意向等稳定事实。
2. ``recall``：对事件做**词法召回**（中文二元组 + 英文词 + 时间衰减），不依赖
   外部向量库；这是可解释的降级实现，接入外部 RAG 后可替换为向量召回。
3. ``refresh_summary`` / ``context_for``：按事件聚合出确定性摘要，并把
   「事实 + 摘要 + 最近事件」压缩成一段上下文注入销售回答。

所有集合都在 Mongo，与销售线程/图状态同库，便于按 ``ref_id`` 一起归档。
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

from app.shared.mongo import collection

MAX_EVENTS = 2000
SUMMARY_WINDOW = 40

_LATIN = re.compile(r"[a-zA-Z][a-zA-Z0-9_+-]{1,}")
_CJK = re.compile(r"[\u4e00-\u9fff]+")
_BUDGET = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万|w|W|元|块|k|K)")
_TEAM = re.compile(r"([0-9]+)\s*(人|个账号|个席位|席位)")
_PRODUCT_WORDS = {
    "专业版": "SaleBot 专业版",
    "标准版": "SaleBot 标准版",
    "企业版": "SaleBot 企业版",
    "私有化": "私有化部署",
    "训练包": "销售话术训练包",
}


async def ensure_indexes() -> None:
    await collection("memory_events").create_index([("ref_id", 1), ("created_at", -1)])
    await collection("memory_events").create_index([("account_id", 1), ("created_at", -1)])
    await collection("memory_facts").create_index([("account_id", 1), ("key", 1)], unique=True)
    await collection("memory_summaries").create_index([("ref_id", 1), ("domain", 1)], unique=True)


def tokenize(text: str) -> list[str]:
    lowered = text.lower()
    tokens = _LATIN.findall(lowered)
    for run in _CJK.findall(lowered):
        if len(run) == 1:
            tokens.append(run)
            continue
        tokens.extend(run[index:index + 2] for index in range(len(run) - 1))
    return tokens


async def record_event(
    *,
    domain: str,
    ref_id: str,
    account_id: str,
    event_type: str,
    content: str,
    payload: dict[str, Any] | None = None,
    actor_role: str = "",
) -> dict[str, Any]:
    event = {
        "event_id": f"evt_{int(datetime.now(UTC).timestamp() * 1_000_000)}",
        "domain": domain,
        "ref_id": ref_id,
        "account_id": account_id,
        "event_type": event_type,
        "content": (content or "")[:1000],
        "payload": payload or {},
        "actor_role": actor_role,
        "created_at": datetime.now(UTC).isoformat(),
    }
    await collection("memory_events").insert_one(dict(event))
    return event


async def timeline(ref_id: str, *, domain: str = "", limit: int = 50) -> list[dict[str, Any]]:
    query: dict[str, Any] = {"ref_id": ref_id}
    if domain:
        query["domain"] = domain
    cursor = collection("memory_events").find(query, {"_id": 0}).sort("created_at", -1).limit(min(limit, 200))
    events = await cursor.to_list(length=None)
    events.reverse()
    return events


async def recall(query: str, *, ref_id: str = "", account_id: str = "", limit: int = 10) -> list[dict[str, Any]]:
    tokens = set(tokenize(query))
    if not tokens:
        return []
    selector: dict[str, Any] = {}
    if ref_id:
        selector["ref_id"] = ref_id
    elif account_id:
        selector["account_id"] = account_id
    cursor = collection("memory_events").find(selector, {"_id": 0}).sort("created_at", -1).limit(MAX_EVENTS)
    events = await cursor.to_list(length=None)
    total = max(1, len(events))
    scored: list[dict[str, Any]] = []
    for index, event in enumerate(events):
        haystack = tokenize(f"{event.get('event_type', '')} {event.get('content', '')}")
        if not haystack:
            continue
        hits = sum(1 for token in tokens if token in haystack)
        if not hits:
            continue
        base = hits / len(tokens)
        recency = 0.15 * (1 - index / total)
        scored.append({**event, "score": round(base + recency, 4), "matched": hits})
    scored.sort(key=lambda item: (item["score"], item["created_at"]), reverse=True)
    return scored[:min(limit, 50)]


async def upsert_fact(
    account_id: str,
    key: str,
    value: str,
    *,
    source: str = "",
    confidence: float = 0.8,
) -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    await collection("memory_facts").update_one(
        {"account_id": account_id, "key": key},
        {
            "$set": {"value": value, "source": source, "confidence": confidence, "updated_at": now},
            "$setOnInsert": {"account_id": account_id, "key": key, "created_at": now},
        },
        upsert=True,
    )
    return {"account_id": account_id, "key": key, "value": value, "confidence": confidence}


async def apply_llm_facts(account_id: str, items: list[dict[str, Any]], *, source: str = "") -> list[dict[str, Any]]:
    """应用 LLM 意图节点抽取的事实，支持 ADD / UPDATE / DELETE。"""
    applied = []
    for item in items:
        key = str(item.get("fact_key", "")).strip()
        value = str(item.get("fact_value", "")).strip()
        if not key:
            continue
        if item.get("operation") == "DELETE":
            await collection("memory_facts").delete_many({"account_id": account_id, "key": key})
            applied.append({"key": key, "operation": "DELETE"})
            continue
        await upsert_fact(account_id, key, value, source=source, confidence=float(item.get("confidence", 0.85)))
        applied.append({"key": key, "value": value, "operation": item.get("operation", "ADD")})
    return applied


async def facts(account_id: str, limit: int = 50) -> list[dict[str, Any]]:
    cursor = collection("memory_facts").find({"account_id": account_id}, {"_id": 0}).sort("updated_at", -1).limit(limit)
    return await cursor.to_list(length=None)


_fact_reader = None


async def refresh_summary(*, domain: str, ref_id: str, account_id: str) -> dict[str, Any]:
    events = await timeline(ref_id, domain=domain, limit=SUMMARY_WINDOW)
    counts: dict[str, int] = {}
    user_lines: list[str] = []
    for event in events:
        counts[event["event_type"]] = counts.get(event["event_type"], 0) + 1
        if event["event_type"] == "user_message":
            user_lines.append(event["content"][:60])
    customer_facts = await (_fact_reader or facts)(account_id, limit=10)
    fact_text = "；".join(f"{item['key']}={item['value']}" for item in customer_facts) or "暂无稳定事实"
    parts = [f"事件 {len(events)} 条，" + "、".join(f"{k} {v}" for k, v in sorted(counts.items()))]
    if user_lines:
        parts.append("客户近期诉求：" + " / ".join(user_lines[-4:]))
    parts.append("客户事实：" + fact_text)
    summary = {
        "domain": domain,
        "ref_id": ref_id,
        "account_id": account_id,
        "event_count": len(events),
        "counts": counts,
        "facts": customer_facts,
        "text": "。".join(parts),
        "updated_at": datetime.now(UTC).isoformat(),
    }
    await collection("memory_summaries").update_one(
        {"ref_id": ref_id, "domain": domain},
        {"$set": summary, "$setOnInsert": {"created_at": summary["updated_at"]}},
        upsert=True,
    )
    return summary


async def summary(ref_id: str, domain: str = "") -> dict[str, Any] | None:
    selector: dict[str, Any] = {"ref_id": ref_id}
    if domain:
        selector["domain"] = domain
    return await collection("memory_summaries").find_one(selector, {"_id": 0})


async def context_for(account_id: str, *, ref_id: str, domain: str = "sales", recent: int = 3) -> str:
    fact_items = await facts(account_id, limit=6)
    summary_doc = await summary(ref_id, domain)
    events = await timeline(ref_id, domain=domain, limit=recent)
    lines: list[str] = []
    if fact_items:
        lines.append("客户事实：" + "；".join(f"{item['key']}={item['value']}" for item in fact_items))
    if summary_doc and summary_doc.get("text"):
        lines.append("历史摘要：" + summary_doc["text"])
    if events:
        lines.append("最近事件：" + " / ".join(event["content"][:60] for event in events))
    return "【记忆】" + "\n".join(lines) if lines else ""


async def query(account_id: str, *, limit: int = 20) -> dict[str, Any]:
    cursor = collection("memory_events").find({"account_id": account_id}, {"_id": 0}).sort("created_at", -1).limit(limit)
    events = await cursor.to_list(length=None)
    summaries_cursor = collection("memory_summaries").find({"account_id": account_id}, {"_id": 0}).sort("updated_at", -1).limit(5)
    return {
        "account_id": account_id,
        "facts": await facts(account_id),
        "events": events,
        "summaries": await summaries_cursor.to_list(length=None),
    }
