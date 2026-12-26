"""长期记忆仓储层

4 个 Repository 类，均继承 MongoRepository[T] 复用 create/get_by_id/find_by_filter，
自定义 upsert 走 get_collection()。按实体类型拆分实现高内聚。
"""

import asyncio
import hashlib
import re
from datetime import datetime, timezone
from typing import Any, Optional
from weakref import WeakValueDictionary

from app.shared.config import config
from app.shared.logger import get_logger

logger = get_logger(__name__)


def memory_decay_score(
    confidence: float,
    last_time: Optional[datetime],
) -> float:
    """结构化记忆衰减得分 = confidence × 0.5^(距今天数/半衰期)。

    半衰期置 0 或时间缺失时豁免衰减（保持原置信度）；
    供 User*Repository 排序与 Digest 截断共用（repo 打分辅助）。
    """
    half_life = config.MEMORY_DECAY_HALF_LIFE_DAYS
    if half_life <= 0 or last_time is None:
        return confidence
    ts = last_time if last_time.tzinfo else last_time.replace(tzinfo=timezone.utc)
    days = max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 86400.0)
    return confidence * 0.5 ** (days / half_life)

# ---- 承诺去重：L1 本地等值 + L2 外部 nearest ----
# 进程内锁只减少重复外部调用；跨 worker 的幂等由稳定 commitment_id + Mongo 原子 upsert 保证，
# 不把外部 nearest 误当成带原子性的分布式锁。
_commitment_locks: WeakValueDictionary = WeakValueDictionary()


def _get_commitment_lock(persona_id: str, fans_id: str) -> asyncio.Lock:
    key = f"{persona_id}:{fans_id}"
    lock = _commitment_locks.get(key)
    if lock is None:
        lock = asyncio.Lock()
        _commitment_locks[key] = lock
    return lock


def _safe_parse_iso(value: Any) -> Optional[datetime]:
    """防御性解析 LLM 提取的时间字符串。

    提取模型可能输出 'None' / 自由文本 / 非法 ISO 格式，
    直接 fromisoformat 会抛异常并拖垮整批 persist_extractions，
    这里一律降级为 None 保持写入不中断。
    """
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except (ValueError, TypeError):
        return None


def _normalize_text(text: str) -> str:
    """承诺文本归一化：小写 + 去空白/标点（保留中日韩与字母数字），用于 L1 等值比对。"""
    return re.sub(r"[\W_]+", "", text.lower())


def _external_rag_client():
    from app.platform.knowledge.rag.external_rag_client import get_external_rag_client


    return get_external_rag_client()


def _isoformat(value: Any) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value or datetime.now(timezone.utc).isoformat())


async def query_user_memory_chunks(
    source_id: str,
    limit: int = 1000,
    cursor: Optional[str] = None,
    *,
    with_cursor: bool = False,
) -> Any:
    """从外部 ``user_memory`` namespace 分页列举用户记忆。

    旧调用方默认仍收到 list；清理/隐私删除传 ``with_cursor=True`` 获取
    ``{"items": ..., "next_cursor": ...}``，从而不会只清第一页。
    """
    page = await _external_rag_client().list_documents(
        namespace="user_memory",
        source_id=source_id,
        knowledge_type="user_memory",
        limit=max(1, int(limit)),
        cursor=cursor,
    )
    items = list(page.get("items") or [])
    if with_cursor:
        return {"items": items, "next_cursor": page.get("next_cursor")}
    return items


async def write_user_memory_chunk(
    chunk_id: str,
    content: str,
    source_id: str,
    metadata: dict,
    created_at: Any = None,
) -> bool:
    """把压缩记忆/会话总结写入外部 RAG，保留业务 created_at。"""
    try:
        await _external_rag_client().upsert(
            namespace="user_memory",
            documents=[
                {
                    "chunk_id": chunk_id,
                    "content": content,
                    "source_id": source_id,
                    "knowledge_type": "user_memory",
                    "metadata": dict(metadata or {}),
                    "created_at": _isoformat(created_at),
                }
            ],
        )
        return True
    except Exception as exc:  # noqa: BLE001 - Mongo 中的总结仍是真相源
        logger.warning("[Memory] 外部 user_memory 写入失败: %s", exc)
        return False


def _graph_source_id(persona_id: str, fans_id: str) -> str:
    return f"{persona_id}:{fans_id}"


def _graph_chunk_id(persona_id: str, fans_id: str, fact_key: str, edge_key: str = "") -> str:
    raw = f"{persona_id}\0{fans_id}\0{fact_key}\0{edge_key}"
    return f"graph-{hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]}"


async def _delete_graph_fact(persona_id: str, fans_id: str, fact_key: str) -> bool:
    """删除某事实在外部 graph namespace 的全部三元组。"""
    try:
        await _external_rag_client().delete(
            namespace="graph",
            source_id=_graph_source_id(persona_id, fans_id),
            knowledge_type="graph",
            filters={"fact_key": fact_key},
        )
        return True
    except Exception as exc:  # noqa: BLE001 - 本地状态变更不被索引故障回滚
        logger.warning("[FactStore] 外部图事实删除失败: %s", exc)
        return False


