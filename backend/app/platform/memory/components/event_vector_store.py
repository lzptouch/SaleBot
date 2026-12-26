"""情景记忆事件的外部 RAG 索引与语义召回。

事件本体仍以 Redis Stream / Mongo 为真相源；本模块只负责把文本事件同步到
外部 ``events`` namespace，并把外部 ``DocumentChunk`` 适配回原有事件字典。
本地不生成向量、不维护索引，也不把外部故障伪装成合法的空召回。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from app.schemas.agent.event import Event
from app.shared.config import config
from app.shared.logger import get_logger
from app.shared.monitoring import EVENT_VECTOR_OPS

logger = get_logger(__name__)

_CANONICAL_METADATA_KEYS = {
    "event_id",
    "thread_id",
    "role",
    "kind",
    "seq",
    "timestamp",
    "persona_id",
    "fans_id",
}


def _iso(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def _subject_fields(thread_id: str) -> Dict[str, str]:
    """保存隐私删除所需的主体字段，兼容 persona:fans 与 private:account:fans。"""
    parts = str(thread_id or "").split(":")
    if len(parts) < 2 or not parts[-1]:
        return {}
    fields = {"fans_id": parts[-1]}
    if len(parts) == 2 and parts[0]:
        fields["persona_id"] = parts[0]
    return fields


class EventVectorStore:
    """情景记忆事件的外部索引与召回。

    ``client`` 是可注入的外部 RAG 客户端；生产缺省使用进程级客户端。
    ``enabled`` 只控制索引和召回，不控制隐私/清理删除。
    """

    def __init__(self, client: Any = None, enabled: Optional[bool] = None) -> None:
        self._client = client
        self.enabled = (
            bool(enabled)
            if enabled is not None
            else bool(getattr(config, "EVENT_MEMORY_VECTOR_ENABLED", True))
        )

    def _rag(self):
        if self._client is not None:
            return self._client
        from app.platform.knowledge.rag.external_rag_client import get_external_rag_client


        return get_external_rag_client()

    async def index_event(self, event: Event) -> bool:
        """把一条事件 upsert 到外部 ``events`` namespace（写路径 best-effort）。"""
        if not self.enabled:
            return False
        content = (event.content or "").strip()
        if not content:
            return False
        metadata = {
            **dict(event.metadata or {}),
            "event_id": event.event_id,
            "thread_id": event.thread_id,
            "role": event.role.value,
            "kind": event.kind.value,
            "seq": int(event.seq),
            "timestamp": event.timestamp.isoformat(),
            **_subject_fields(event.thread_id),
        }
        try:
            await self._rag().upsert(
                namespace="events",
                documents=[
                    {
                        "chunk_id": event.event_id,
                        "source_id": event.thread_id,
                        "content": content[:65535],
                        "knowledge_type": "event",
                        "created_at": event.timestamp.isoformat(),
                        "metadata": metadata,
                    }
                ],
            )
        except Exception as exc:  # noqa: BLE001 - 索引失败不影响事件本体写入
            logger.warning("[EventVectorStore] 外部事件索引失败: %s", exc)
            EVENT_VECTOR_OPS.labels(op="index", result="error").inc()
            return False
        EVENT_VECTOR_OPS.labels(op="index", result="ok").inc()
        return True

    async def recall(
        self,
        query: str,
        thread_id: Optional[str] = None,
        limit: int = 5,
        *,
        start_time: Any = None,
        end_time: Any = None,
        filters: Optional[Dict[str, Any]] = None,
    ) -> List[Dict[str, Any]]:
        """从外部召回事件；外部异常向调用方传播，与合法空结果严格区分。"""
        if not self.enabled:
            return []
        query_text = (query or "").strip()
        if not query_text or limit <= 0:
            return []

        query_filters: Dict[str, Any] = dict(filters or {})
        if thread_id:
            query_filters["thread_id"] = thread_id
        if start_time is not None:
            query_filters["start_time"] = _iso(start_time)
        if end_time is not None:
            query_filters["end_time"] = _iso(end_time)

        try:
            chunks = await self._rag().search(
                namespace="events",
                query=query_text,
                knowledge_types=["event"],
                top_k=int(limit),
                min_score=0.0,
                filters=query_filters,
            )
        except Exception as exc:
            EVENT_VECTOR_OPS.labels(op="recall", result="error").inc()
            logger.warning("[EventVectorStore] 外部事件召回失败: %s", exc)
            raise

        hits: List[Dict[str, Any]] = []
        for chunk in chunks:
            metadata = dict(getattr(chunk, "metadata", None) or {})
            created_at = getattr(chunk, "created_at", None)
            hits.append(
                {
                    "event_id": chunk.chunk_id,
                    "thread_id": metadata.get("thread_id") or chunk.source_id,
                    "content": chunk.content,
                    "role": metadata.get("role"),
                    "kind": metadata.get("kind"),
                    "seq": int(metadata.get("seq") or 0),
                    "timestamp": metadata.get("timestamp") or _iso(created_at),
                    "metadata": {
                        key: value
                        for key, value in metadata.items()
                        if key not in _CANONICAL_METADATA_KEYS and key != "route"
                    },
                    "score": chunk.score,
                }
            )
        EVENT_VECTOR_OPS.labels(op="recall", result="ok" if hits else "empty").inc()
        return hits

    async def delete_thread(self, thread_id: str) -> bool:
        """幂等删除线程的外部事件；失败抛出，由清理入口汇总为失败状态。"""
        await self._rag().delete(namespace="events", source_id=thread_id)
        EVENT_VECTOR_OPS.labels(op="delete", result="ok").inc()
        return True


#: 进程级实例
_store: Optional[EventVectorStore] = None


def get_event_vector_store() -> EventVectorStore:
    global _store
    if _store is None:
        _store = EventVectorStore()
    return _store


__all__ = [
    "EVENT_VECTOR_OPS",
    "EventVectorStore",
    "get_event_vector_store",
]
