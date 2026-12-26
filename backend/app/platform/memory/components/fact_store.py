"""统一事实存储（FactType / scope / superseded_by / decay_score + ADD/UPDATE/DELETE）。

核心语义
--------
* **ADD / UPDATE**：同一 ``(persona_id, fans_id, fact_key)`` 只允许一条
  ``active``。写入时旧版本**不覆盖**，而是置为 ``superseded`` 并挂
  ``superseded_by`` 指向新版本 —— 改口历史完整留痕（冲突可审计）；
* **DELETE**：**软删除**（``retracted``），不物理删行；
* **衰减**：读取时用 :func:`memory_decay_score` 现算并回落到 ``decay_score``
  字段；``decay < 0.1`` 的版本置 ``expired``（**不删**，见 `01` 篇 §十二）；
* 并发：per-(subject, fact_key) 异步锁串行化「读旧 → 取代 → 写新」，
  与承诺去重同一把 WeakValueDictionary 模式。

迁移策略
--------
**双写过渡**：``UserFactRepository.upsert_fact`` 照旧写 ``user_facts`` 表
（所有存量读者不受影响），同时把每次写入转发进本存储（失败仅记日志）。
新消费者（冲突审计 / 语义召回 / 运营查询）一律读本存储。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from weakref import WeakValueDictionary

from app.platform.memory.components.long_term_memory import memory_decay_score
from app.schemas.agent.fact import (
    DECAY_EXPIRE_THRESHOLD,
    FactEntity,
    FactOperation,
    FactScope,
    FactStatus,
    FactType,
)
from app.shared.logger import get_logger

logger = get_logger(__name__)


COLLECTION = "unified_facts"

_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _subject_lock(persona_id: str, fans_id: str, fact_key: str) -> asyncio.Lock:
    key = f"{persona_id}:{fans_id}:{fact_key}"
    lock = _locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _locks[key] = lock
    return lock


class FactStore:
    """统一事实存储（Mongo ``unified_facts`` 集合）。"""

    def __init__(self, collection: Any = None) -> None:
        self._collection = collection

    def _coll(self):
        if self._collection is None:
            from app.infrastructure.connector.mongo_manager import get_collection


            self._collection = get_collection(COLLECTION)
        return self._collection

    async def ensure_indexes(self) -> None:
        """常用查询索引（幂等，启动时调用一次）。"""
        try:
            coll = self._coll()
            await coll.create_index(
                [("persona_id", 1), ("fans_id", 1), ("fact_key", 1), ("status", 1)],
                name="subject_key_status",
            )
            await coll.create_index(
                [("persona_id", 1), ("fans_id", 1), ("fact_type", 1), ("status", 1)],
                name="subject_type_status",
            )
        except Exception as exc:  # noqa: BLE001 - 索引失败不影响运行
            logger.warning("[FactStore] 索引创建失败（忽略）: %s", exc)

    # ------------------------------------------------------------------ 写

    async def apply(
        self,
        operation: FactOperation,
        *,
        persona_id: str,
        fans_id: str,
        fact_type: FactType = FactType.FACT,
        fact_key: str,
        fact_value: str = "",
        confidence: float = 0.7,
        scope: FactScope = FactScope.USER,
        source: Optional[str] = None,
    ) -> Optional[FactEntity]:
        """应用一次事实操作（ADD/UPDATE/DELETE），返回最新版本（DELETE 返回被撤回的版本）。"""
        async with _subject_lock(persona_id, fans_id, fact_key):
            active = await self._find_active(persona_id, fans_id, fact_key)
            now = datetime.now(timezone.utc)

            if operation is FactOperation.DELETE:
                if active is None:
                    return None
                await self._coll().update_one(
                    {"fact_id": active.fact_id},
                    {"$set": {"status": FactStatus.RETRACTED.value, "updated_at": now}},
                )
                active.status = FactStatus.RETRACTED
                from app.platform.memory.components.long_term_memory import _delete_graph_fact


                await _delete_graph_fact(persona_id, fans_id, fact_key)
                return active

            # ADD / UPDATE：同 key 旧版本一律取代（审计链），语义统一为「新版本」
            new_id = f"fact-{uuid.uuid4().hex[:16]}"
            version = 1
            mention_count = 1
            if active is not None:
                version = active.version + 1
                merged_confidence = max(active.confidence, confidence)
                if operation is FactOperation.ADD and active.fact_value == fact_value:
                    # 同值重复提及：置信度取高、提及次数累积（与旧 upsert 语义一致）
                    mention_count = active.mention_count + 1
                confidence = merged_confidence
                await self._coll().update_one(
                    {"fact_id": active.fact_id},
                    {
                        "$set": {
                            "status": FactStatus.SUPERSEDED.value,
                            "superseded_by": new_id,
                            "updated_at": now,
                        }
                    },
                )

            entity = FactEntity(
                fact_id=new_id,
                persona_id=persona_id,
                fans_id=fans_id,
                fact_type=fact_type,
                fact_key=fact_key,
                fact_value=fact_value,
                confidence=confidence,
                scope=scope,
                status=FactStatus.ACTIVE,
                version=version,
                mention_count=mention_count,
                decay_score=memory_decay_score(confidence, now),
                source=source,
                last_mentioned_at=now,
            )
            await self._coll().insert_one(entity.model_dump())
            return entity

    # ------------------------------------------------------------------ 读

    async def get_active(
        self,
        persona_id: str,
        fans_id: str,
        *,
        fact_types: Optional[List[FactType]] = None,
        min_decay: float = DECAY_EXPIRE_THRESHOLD,
        limit: int = 50,
    ) -> List[FactEntity]:
        """取某主体的活跃事实（衰减分降序）。

        读取时现算衰减：低于过期阈值的版本**就地置 expired**（不删），
        达到 ``min_decay`` 的才返回 —— 「保证读到的一定是新的」。
        """
        query: Dict[str, Any] = {
            "persona_id": persona_id,
            "fans_id": fans_id,
            "status": FactStatus.ACTIVE.value,
        }
        if fact_types:
            query["fact_type"] = {"$in": [t.value for t in fact_types]}
        cursor = self._coll().find(query)
        docs = await cursor.to_list(length=500)

        alive: List[FactEntity] = []
        for doc in docs:
            doc.pop("_id", None)
            entity = FactEntity(**doc)
            score = memory_decay_score(entity.confidence, entity.last_mentioned_at)
            if score < DECAY_EXPIRE_THRESHOLD:
                await self._mark_expired(entity, score)
                continue
            entity.decay_score = score
            if score >= min_decay:
                alive.append(entity)
        alive.sort(key=lambda item: item.decay_score, reverse=True)
        return alive[:limit]

    async def history(
        self, persona_id: str, fans_id: str, fact_key: str
    ) -> List[FactEntity]:
        """某谓词键的**全版本审计链**（含 superseded / retracted / expired）。"""
        cursor = self._coll().find(
            {"persona_id": persona_id, "fans_id": fans_id, "fact_key": fact_key}
        )
        docs = await cursor.to_list(length=200)
        entities = []
        for doc in docs:
            doc.pop("_id", None)
            entities.append(FactEntity(**doc))
        entities.sort(key=lambda item: item.version)
        return entities

    # ------------------------------------------------------------------ 内部

    async def _find_active(
        self, persona_id: str, fans_id: str, fact_key: str
    ) -> Optional[FactEntity]:
        doc = await self._coll().find_one(
            {
                "persona_id": persona_id,
                "fans_id": fans_id,
                "fact_key": fact_key,
                "status": FactStatus.ACTIVE.value,
            }
        )
        if not doc:
            return None
        doc.pop("_id", None)
        return FactEntity(**doc)

    async def _mark_expired(self, entity: FactEntity, score: float) -> None:
        try:
            await self._coll().update_one(
                {"fact_id": entity.fact_id},
                {
                    "$set": {
                        "status": FactStatus.EXPIRED.value,
                        "decay_score": score,
                        "updated_at": datetime.now(timezone.utc),
                    }
                },
            )
        except Exception as exc:  # noqa: BLE001
            logger.debug("[FactStore] 置 expired 失败（忽略）: %s", exc)
            return
        from app.platform.memory.components.long_term_memory import _delete_graph_fact


        await _delete_graph_fact(entity.persona_id, entity.fans_id, entity.fact_key)


#: 进程级单例
_store: Optional[FactStore] = None


def get_fact_store() -> FactStore:
    global _store
    if _store is None:
        _store = FactStore()
    return _store


