"""情景记忆 EventStore。

分层设计
--------
============  ==========================  =========================
层            载体                         作用
============  ==========================  =========================
热层          Redis Stream                 近期事件，按时间线顺序回放；
                                          TTL 30 天自动过期
归档层        Mongo 集合 ``events``        长期保存；Redis 过期 / 重启后
                                          仍可回读（**断点续传不丢事件**）
============  ==========================  =========================

写入路径
--------
1. 先写 Redis Stream（``XADD``），同时用 ``event_id`` 做**幂等去重**；
2. 再写 Mongo（归档）—— 失败不影响主流程（事件流是辅助能力）。

读取路径
--------
``timeline(thread_id, limit)``：

* 先从 Redis Stream 取**最近** ``limit`` 条（``XREVRANGE`` 倒序取再翻转，按 ``seq`` 升序返回）；
* 不足 ``limit`` 条且热层确实被裁剪（``XINFO STREAM`` 的 ``entries-added > length``）
  / 无法判定 / key 已过期时，与 **Mongo 归档合并去重**后再取最近 ``limit`` 条 ——
  这就是"断点续传不丢事件"的实现点（第 29 批 T29-0 起才真正成立：
  改造前只有 Redis **完全为空**才回落，被 ``maxlen`` 裁剪后历史会被热层遮住）。

**Redis 与 Mongo 都不可用时放行**（fail-open）：情景记忆是辅助能力，
不该因为存储故障把正常对话一起拒掉。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from app.schemas.agent.event import Event
from app.shared.config import config
from app.shared.logger import get_logger

logger = get_logger(__name__)

#: Mongo 集合名
EVENTS_COLLECTION = "events"
#: Redis Stream key 前缀
EVENT_STREAM_PREFIX = "events:stream:"


class EventStore:
    """情景记忆事件存储（Redis Stream + Mongo 归档）。"""

    def __init__(
        self,
        redis_factory=None,
        mongo_collection=None,
        ttl_seconds: Optional[int] = None,
        max_stream_len: Optional[int] = None,
        vector_store=None,
        index_events: Optional[bool] = None,
        index_inline: bool = False,
    ) -> None:
        self._redis_factory = redis_factory
        self._mongo_collection = mongo_collection
        # 事件索引：写入后 best-effort 同步到外部 events namespace。
        # vector_store 显式注入（测试）；index_events=False 可强制关闭；
        # index_inline=True 时同步索引（测试用），默认后台 task 不阻塞写路径。
        self._vector_store = vector_store
        self._index_events = index_events
        self._index_inline = index_inline
        self.ttl_seconds = int(
            ttl_seconds
            if ttl_seconds is not None
            else int(getattr(config, "EVENT_STORE_TTL_SECONDS", 30 * 24 * 3600) or 30 * 24 * 3600)
        )
        self.max_stream_len = int(
            max_stream_len
            if max_stream_len is not None
            else int(getattr(config, "EVENT_STORE_MAX_LEN", 2000) or 2000)
        )

    # ------------------------------------------------------------------ 基础设施

    def _redis(self):
        if self._redis_factory is not None:
            return self._redis_factory()
        from app.infrastructure.connector.redis_manager import get_redis_client


        return get_redis_client()

    def _collection(self):
        if self._mongo_collection is not None:
            return self._mongo_collection
        from app.infrastructure.connector.mongo_manager import get_collection


        return get_collection(EVENTS_COLLECTION)

    @staticmethod
    def stream_key(thread_id: str) -> str:
        return f"{EVENT_STREAM_PREFIX}{thread_id}"

    @staticmethod
    def dedup_key(thread_id: str, event_id: str) -> str:
        return f"{EVENT_STREAM_PREFIX}dedup:{thread_id}:{event_id}"

    # ------------------------------------------------------------------ 写入

    async def append(self, event: Event) -> bool:
        """写入一条事件（Redis Stream + Mongo 归档）。

        幂等：同一 ``event_id`` 重复写入**只生效一次**（Redis 去重键）。

        Returns:
            True 表示这是一条**新**事件（已写入）；False 表示重复事件或写入失败。
        """
        if not event.thread_id:
            return False
        # 幂等去重：先抢去重键，抢不到说明这条事件已经写过
        try:
            redis = self._redis()
            dedup = self.dedup_key(event.thread_id, event.event_id)
            claimed = await redis.set(dedup, "1", nx=True, ex=self.ttl_seconds)
            if not claimed:
                return False
        except Exception as exc:  # noqa: BLE001 - Redis 不可用时靠 Mongo 幂等兜底
            logger.warning("[EventStore] Redis 去重失败（继续写 Mongo）: %s", exc)

        written = False
        try:
            written = await self._append_redis(event) or written
        except Exception as exc:  # noqa: BLE001 - 热层失败不影响归档层
            logger.warning("[EventStore] Redis 写入失败（继续写 Mongo）: %s", exc)
        try:
            written = await self._append_mongo(event) or written
        except Exception as exc:  # noqa: BLE001 - 归档失败不影响主流程
            logger.warning("[EventStore] Mongo 写入失败: %s", exc)
        if written:
            await self._index_vector(event)
        return written

    # ------------------------------------------------------------------ 向量索引（第 19 批 F19）

    def _resolve_vector_store(self):
        """解析向量索引存储：显式关闭优先；注入实例其次；否则按配置懒取进程级实例。"""
        if self._index_events is False:
            return None
        if self._vector_store is not None:
            return self._vector_store
        if not getattr(config, "EVENT_MEMORY_VECTOR_ENABLED", True):
            return None
        from app.platform.memory.components.event_vector_store import get_event_vector_store


        return get_event_vector_store()

    async def _index_vector(self, event: Event) -> None:
        """事件写入后的向量索引钩子（best-effort，绝不抛出）。

        默认经 ``spawn_background`` 后台索引（带引用保护，不阻塞写路径）；
        ``index_inline=True``（测试）时同步等待。
        """
        try:
            store = self._resolve_vector_store()
            if store is None or not getattr(store, "enabled", True):
                return
            if self._index_inline:
                await store.index_event(event)
            else:
                from app.shared.utils import spawn_background


                spawn_background(store.index_event(event))
        except Exception as exc:  # noqa: BLE001 - 索引失败不影响事件写入
            logger.warning("[EventStore] 事件向量索引失败（已跳过）: %s", exc)

    async def _append_redis(self, event: Event) -> bool:
        redis = self._redis()
        dedup = self.dedup_key(event.thread_id, event.event_id)
        payload = {
            "event_id": event.event_id,
            "thread_id": event.thread_id,
            "role": event.role.value,
            "kind": event.kind.value,
            "content": event.content,
            "metadata": json.dumps(event.metadata, ensure_ascii=False, default=str),
            "timestamp": event.timestamp.isoformat(),
            "seq": str(event.seq),
        }
        await redis.xadd(
            self.stream_key(event.thread_id),
            payload,
            maxlen=self.max_stream_len,
            approximate=True,
        )
        # TTL 30 天：过期后自动清理
        await redis.expire(self.stream_key(event.thread_id), self.ttl_seconds)
        await redis.expire(dedup, self.ttl_seconds)
        return True

    async def _append_mongo(self, event: Event) -> bool:
        collection = self._collection()
        # 注意：必须用 python 模式 dump —— ``to_dict()`` 走 ``mode="json"`` 会把
        # timestamp 序列化成 ISO 字符串，而 Mongo TTL 索引只对 BSON Date 生效
        # （第 23 批 · 06 篇 F27：events 归档 TTL 365 天因此才能真正执行）。
        # 读取侧 ``Event.from_dict`` 对 datetime 与 ISO 字符串均可解析，向后兼容。
        await collection.update_one(
            {"event_id": event.event_id, "thread_id": event.thread_id},
            {"$set": event.model_dump()},
            upsert=True,
        )
        return True

    async def append_many(self, events: List[Event]) -> int:
        """批量写入，返回成功条数。"""
        count = 0
        for event in events:
            if await self.append(event):
                count += 1
        return count

    # ------------------------------------------------------------------ 读取

    async def timeline(
        self, thread_id: str, limit: int = 100
    ) -> List[Event]:
        """读取**最近** ``limit`` 条事件，按时间正序（旧→新）返回。

        改造前（原 03 篇 F5）两个缺陷：

        * ``XRANGE ... count=limit`` 从**最旧**开始取 —— 想拿"最近 50 条"，
          实际拿到"最早 50 条"，长会话里最新的对话永远读不到；
        * 只有 Redis **完全为空**才回落 Mongo —— Redis Stream 被
          ``maxlen`` 裁剪或 key 过期后，剩下的热层数据把归档层彻底遮住，
          历史事件静默丢失（与模块文档承诺的"被裁剪时回落 Mongo 补齐"不符）。

        现在：热层取最近 ``limit`` 条；若不足且热层确实被裁剪（``XINFO``
        的 ``entries-added > length``）或无法判定，则与归档层**合并去重**后
        再取最近 ``limit`` 条。两层都不可用时 fail-open 返回已有部分。
        """
        if not thread_id:
            return []
        limit = max(1, int(limit))
        redis_key = self.stream_key(thread_id)

        events: List[Event] = []
        try:
            events = await self._read_redis(thread_id, limit)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[EventStore] Redis 读取失败（回落到 Mongo）: %s", exc)

        # 取满 limit 条 ⇒ 这 limit 条就是热层里最新的 limit 条，必然完整；
        # 不足时才需要判断"该线程本来就这么少"还是"热层被裁剪/过期"。
        if len(events) < limit:
            truncated = await self._is_truncated(redis_key)
            if truncated is not False:
                try:
                    archived = await self._read_mongo(thread_id, limit)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("[EventStore] Mongo 读取失败: %s", exc)
                else:
                    events = self._merge(events, archived)

        return self._finalize(events, limit)

    async def _is_truncated(self, redis_key: str) -> Optional[bool]:
        """热层是否被裁剪过（True/False）；无法判定时返回 None（保守当作已裁剪）。"""
        try:
            redis = self._redis()
            xinfo = getattr(redis, "xinfo_stream", None)
            if not callable(xinfo):
                return None
            info = await xinfo(redis_key)
        except Exception:  # noqa: BLE001 - key 不存在 / 客户端不支持
            return None
        if not isinstance(info, dict):
            return None
        length = info.get("length")
        added = info.get("entries-added", info.get("entries_added"))
        try:
            length_i = int(length)
            added_i = int(added)
        except (TypeError, ValueError):
            return None
        return added_i > length_i

    @staticmethod
    def _merge(newer: List[Event], older: List[Event]) -> List[Event]:
        """合并热层与归档层（按 ``event_id`` 去重，同 id 以热层为准）。"""
        merged: Dict[str, Event] = {item.event_id: item for item in older}
        for item in newer:
            merged[item.event_id] = item
        return list(merged.values())

    @staticmethod
    def _finalize(events: List[Event], limit: int) -> List[Event]:
        """去重 + 按时间线序号升序 + 只保留最近 ``limit`` 条。"""
        unique = {item.event_id: item for item in events}
        ordered = sorted(
            unique.values(),
            key=lambda item: (item.seq, item.timestamp, item.event_id),
        )
        return ordered[-limit:] if len(ordered) > limit else ordered

    async def _read_redis(self, thread_id: str, limit: int) -> List[Event]:
        """读热层**最近** ``limit`` 条（倒序取再翻转，保持旧→新）。"""
        redis = self._redis()
        key = self.stream_key(thread_id)
        xrevrange = getattr(redis, "xrevrange", None)
        if callable(xrevrange):
            rows = list(await xrevrange(key, max="+", min="-", count=limit) or [])
            rows.reverse()
        else:
            # 老客户端 / 替身只有 XRANGE：取尾部 limit 条（count=None 全量，
            # stream 本身受 maxlen 约束，不是无界读）
            rows = list(await redis.xrange(key, count=None) or [])[-limit:]
        events: List[Event] = []
        for _stream_id, fields in rows:
            raw: Dict[str, Any] = {}
            for key_name, value in (fields or {}).items():
                name = key_name.decode() if isinstance(key_name, bytes) else str(key_name)
                raw[name] = value
            try:
                events.append(Event.from_dict(raw))
            except Exception as exc:  # noqa: BLE001 - 单条坏数据不应影响整条时间线
                logger.warning("[EventStore] 事件解析失败（跳过）: %s", exc)
        events.sort(key=lambda item: (item.seq, item.timestamp))
        return events

    async def _read_mongo(self, thread_id: str, limit: int) -> List[Event]:
        """读归档层**最近** ``limit`` 条（倒序取再翻转，保持旧→新）。"""
        collection = self._collection()
        cursor = (
            collection.find({"thread_id": thread_id})
            .sort([("seq", -1), ("timestamp", -1)])
            .limit(limit)
        )
        events: List[Event] = []
        async for doc in cursor:
            doc.pop("_id", None)
            try:
                events.append(Event.from_dict(doc))
            except Exception as exc:  # noqa: BLE001
                logger.warning("[EventStore] Mongo 事件解析失败（跳过）: %s", exc)
        events.reverse()
        return events

    async def clear(self, thread_id: str) -> bool:
        """清理某线程的 Redis、Mongo 与外部事件索引（幂等）。

        任一外部删除失败都会让总结果为 False，避免调用方把半完成清理当成成功。
        """
        if not thread_id:
            return False
        ok = False
        try:
            redis = self._redis()
            await redis.delete(self.stream_key(thread_id))
            ok = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("[EventStore] Redis 清理失败: %s", exc)
        try:
            collection = self._collection()
            await collection.delete_many({"thread_id": thread_id})
            ok = True
        except Exception as exc:  # noqa: BLE001
            logger.warning("[EventStore] Mongo 清理失败: %s", exc)
        try:
            vector_store = self._vector_store
            if vector_store is None:
                from app.platform.memory.components.event_vector_store import get_event_vector_store


                vector_store = get_event_vector_store()
            await vector_store.delete_thread(thread_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[EventStore] 外部事件清理失败: %s", exc)
            return False
        return ok


#: 进程级实例
_store: Optional[EventStore] = None


def get_event_store() -> EventStore:
    global _store
    if _store is None:
        _store = EventStore()
    return _store


__all__ = [
    "EVENTS_COLLECTION",
    "EVENT_STREAM_PREFIX",
    "EventStore",
    "get_event_store",
]
