"""记忆域包入口。

保留旧接口（`refresh_summary / facts / upsert_fact / summary`），同时把事件写入、
时间线、向量召回与上下文装配切换到 SaleHelper 移植组件：

- `EventStore`：Redis Stream 热层 + Mongo 归档 + 幂等去重；
- `FactStore`：统一事实增改删与时间衰减；
- `EventVectorStore`：DashScope Embedding + Milvus 独立集合语义召回。
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

from app.platform.memory.components.event_store import EventStore
from app.platform.memory.components.event_vector_store import EventVectorStore
from app.platform.memory.components.fact_store import FactStore
from app.schemas.agent.event import Event, EventKind, EventRole
from app.schemas.agent.fact import FactEntity, FactOperation
from app.shared.config import settings
from app.shared.mongo import collection
from app.shared.redis_client import redis_client

from . import legacy as _legacy
from .legacy import refresh_summary as refresh_summary
from .legacy import summary, tokenize, upsert_fact

legacy = _legacy
legacy._fact_reader = lambda account_id, limit=50: facts(account_id, limit=limit)  # noqa: E305

__all__ = [
    "apply_llm_facts",
    "context_for",
    "ensure_indexes",
    "erase_account_memory",
    "facts",
    "fact_entity_to_view",
    "query",
    "recall",
    "record_event",
    "refresh_summary",
    "summary",
    "timeline",
    "tokenize",
    "upsert_fact",
]

_event_store = EventStore(index_inline=True)
_vector_store = EventVectorStore()
_fact_store = FactStore()

_ROLE_MAP = {
    "user": EventRole.CUSTOMER,
    "customer": EventRole.CUSTOMER,
    "agent": EventRole.ADVISOR,
    "advisor": EventRole.ADVISOR,
    "bot": EventRole.AGENT,
    "system": EventRole.SYSTEM,
}
_KIND_MAP = {
    "user_message": EventKind.MESSAGE,
    "ai_sent": EventKind.MESSAGE,
    "bot_answer": EventKind.MESSAGE,
    "human_message": EventKind.MESSAGE,
    "phase_changed": EventKind.PHASE_CHANGE,
    "candidate_created": EventKind.DECISION,
    "handoff_created": EventKind.DECISION,
    "handoff_resolved": EventKind.DECISION,
    "handoff_timeout": EventKind.DECISION,
    "returned_to_ai": EventKind.DECISION,
}


async def ensure_indexes() -> None:
    from app.shared.mongo import collection

    from . import legacy


    await legacy.ensure_indexes()
    await _fact_store.ensure_indexes()
    await collection("events").create_index([("thread_id", 1), ("timestamp", -1)])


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
    from . import legacy


    event = Event(
        thread_id=ref_id,
        role=_ROLE_MAP.get(actor_role, EventRole.SYSTEM),
        kind=_KIND_MAP.get(event_type, EventKind.SYSTEM),
        content=(content or "")[:4000],
        metadata={"domain": domain, "account_id": account_id, "event_type": event_type, **(payload or {})},
        timestamp=datetime.now(UTC),
    )
    await _event_store.append(event)
    return await legacy.record_event(
        domain=domain,
        ref_id=ref_id,
        account_id=account_id,
        event_type=event_type,
        content=content,
        payload=payload,
        actor_role=actor_role,
    )


async def timeline(ref_id: str, *, domain: str = "", limit: int = 50) -> list[dict[str, Any]]:
    events = await _event_store.timeline(ref_id, limit=min(limit, 200))
    items = [
        {
            "event_id": e.event_id,
            "thread_id": e.thread_id,
            "role": e.role.value,
            "kind": e.kind.value,
            "content": e.content,
            "metadata": e.metadata,
            "created_at": e.timestamp.isoformat(),
        }
        for e in events
    ]
    if domain:
        items = [x for x in items if x["metadata"].get("domain") == domain]
    return items[-limit:]


async def recall(query: str, *, ref_id: str = "", account_id: str = "", domain: str = "", limit: int = 10, mode: str = "semantic") -> list[dict[str, Any]]:
    from . import legacy


    if mode == "lexical":
        return await legacy.recall(query, ref_id=ref_id, account_id=account_id, limit=limit)
    try:
        hits = await _vector_store.recall(query, thread_id=ref_id or None, limit=limit * 3 if domain else limit)
    except Exception as exc:  # noqa: BLE001 - 向量库不可用时降级词法召回，不冒泡 500
        import logging

        from app.shared.metrics import inc


        logging.getLogger("salebot.memory").warning("vector recall degraded to lexical: %s", type(exc).__name__)
        inc("salebot_memory_recall_degraded_total", {"reason": "vector_unavailable"})
        return await legacy.recall(query, ref_id=ref_id, account_id=account_id, limit=limit)
    if account_id and not ref_id:
        hits = [h for h in hits if h.get("metadata", {}).get("account_id") == account_id]
    if domain:
        hits = [h for h in hits if h.get("metadata", {}).get("domain") == domain]
    return [
        {
            "event_id": h.get("event_id") or h.get("chunk_id"),
            "ref_id": h.get("thread_id", ""),
            "event_type": h.get("metadata", {}).get("event_type", "message"),
            "content": h.get("content", ""),
            "score": h.get("score"),
            "created_at": h.get("timestamp") or h.get("created_at"),
        }
        for h in hits[:limit]
    ]


def fact_entity_to_view(entity: FactEntity) -> dict[str, Any]:
    """把统一事实映射回旧 `memory_facts` 视图，保持管理端接口契约不变。"""
    updated = entity.updated_at or entity.last_mentioned_at
    return {
        "account_id": entity.fans_id,
        "key": entity.fact_key,
        "value": entity.fact_value,
        "confidence": entity.confidence,
        "source": entity.source or "",
        "updated_at": updated.isoformat() if updated else "",
        "fact_id": entity.fact_id,
        "version": entity.version,
    }


async def facts(account_id: str, limit: int = 50) -> list[dict[str, Any]]:
    """统一从 `unified_facts` 读取活跃事实（已撤回/已取代/已过期不再返回）。"""
    entities = await _fact_store.get_active("per_advocate", account_id, limit=limit)
    return [fact_entity_to_view(entity) for entity in entities]


legacy._fact_reader = facts


async def apply_llm_facts(account_id: str, items: list[dict[str, Any]], *, source: str = "") -> list[dict[str, Any]]:
    applied = []
    for item in items:
        key = str(item.get("fact_key", "")).strip()
        value = str(item.get("fact_value", "")).strip()
        if not key:
            continue
        op_raw = str(item.get("operation", "ADD")).upper()
        op = FactOperation.DELETE if op_raw == "DELETE" else FactOperation.UPDATE if op_raw == "UPDATE" else FactOperation.ADD
        entity = await _fact_store.apply(
            op,
            persona_id="per_advocate",
            fans_id=account_id,
            fact_key=key,
            fact_value=value,
            confidence=float(item.get("confidence", 0.85)),
            source=source or "llm",
        )
        if op is FactOperation.DELETE:
            # 撤回同步清理旧表残留与摘要缓存，避免已撤回事实继续被引用。
            await collection("memory_facts").delete_many({"account_id": account_id, "key": key})
            await collection("memory_summaries").delete_many({"account_id": account_id})
        elif settings.memory_legacy_write:
            await upsert_fact(account_id, key, value, source=source, confidence=float(item.get("confidence", 0.85)))
        applied.append({"key": key, "operation": op.value, "fact_id": getattr(entity, "fact_id", None)})
    return applied


async def erase_account_memory(account_id: str, *, extra_thread_ids: list[str] | None = None) -> dict[str, int]:
    """隐私擦除：清空该账号在新旧两套事件、事实、摘要与向量索引中的全部残留。"""
    thread_ids = [f"customer:{account_id}", *(extra_thread_ids or [])]
    thread_filter = [{"metadata.account_id": account_id}, {"thread_id": {"$in": thread_ids}}]
    vector_errors = 0
    for tid in thread_ids:
        try:
            await _vector_store.delete_thread(tid)
        except Exception:  # noqa: BLE001 - 向量库不可达不阻断主库与事件擦除，计入审计
            vector_errors += 1
    unified = await collection("unified_facts").delete_many({"fans_id": account_id})
    events = await collection("events").delete_many({"$or": thread_filter})
    legacy_facts = await collection("memory_facts").delete_many({"account_id": account_id})
    return {
        "unified_facts": unified.deleted_count,
        "events": events.deleted_count,
        "memory_facts": legacy_facts.deleted_count,
        "vector_delete_errors": vector_errors,
    }


async def purge_account_data(account_id: str) -> dict[str, Any]:
    """隐私擦除处理器：清理新旧记忆、摘要、消息反馈与事件流 Redis 残留。"""
    


    thread_id = f"customer:{account_id}"
    erased = await erase_account_memory(account_id)
    ev_res = await collection("memory_events").delete_many({"account_id": account_id})
    sum_res = await collection("memory_summaries").delete_many({"account_id": account_id})
    fb_res = await collection("message_feedback").delete_many({"account_id": account_id})
    redis_deleted = int(await redis_client.delete(f"events:stream:{thread_id}") or 0)
    async for key in redis_client.scan_iter(match=f"events:stream:dedup:{thread_id}:*", count=200):
        redis_deleted += int(await redis_client.delete(key) or 0)
    return {
        **erased,
        "memory_events": ev_res.deleted_count,
        "memory_summaries": sum_res.deleted_count,
        "message_feedback": fb_res.deleted_count,
        "redis_keys": redis_deleted,
    }


async def context_for(account_id: str, *, ref_id: str, domain: str = "sales", query_text: str = "") -> str:
    lines: list[str] = []
    fact_items = await facts(account_id, limit=6)
    if fact_items:
        lines.append("客户事实：" + "；".join(f"{item['key']}={item['value']}" for item in fact_items))
    if query_text.strip():
        try:
            hits = await asyncio.wait_for(
                recall(query_text, ref_id=ref_id, domain=domain, limit=2),
                timeout=settings.memory_context_timeout_sec,
            )
            if hits:
                lines.append("相关历史：" + " / ".join(str(h["content"])[:80] for h in hits))
        except Exception as _err:
                import logging
                logging.getLogger("salebot").debug("suppressed %s: %s", type(_err).__name__, _err)
    return "\n".join(lines) if lines else ""


async def query(account_id: str, *, limit: int = 20) -> dict[str, Any]:
    data = await timeline(f"customer:{account_id}", limit=limit)
    return {
        "account_id": account_id,
        "facts": await facts(account_id),
        "events": data,
        "summaries": await summary(f"customer:{account_id}"),
    }
