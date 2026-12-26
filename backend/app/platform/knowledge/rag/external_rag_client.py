"""SaleHelper 记忆模块使用的向量存储适配器。

知识库问答一律走 ``app.core.rag``（外部 Kquery）；本适配器只服务 SaleHelper
移植过来的长期/情景记忆（``events`` 与 ``user_memory`` 命名空间），使用真实
DashScope `text-embedding-v3` 生成向量，存入 Milvus 独立集合，不与 Kquery 混用。
"""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from typing import Any

import httpx
from pymilvus import CollectionSchema, DataType, FieldSchema, MilvusClient

from app.schemas.agent.knowledge import DocumentChunk
from app.shared.logger import get_logger

logger = get_logger(__name__)

EMBED_URL = os.getenv("MEMORY_EMBEDDING_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
EMBED_MODEL = os.getenv("MEMORY_EMBEDDING_MODEL", "text-embedding-v3")
EMBED_DIM = int(os.getenv("MEMORY_EMBEDDING_DIM", "1024"))
MILVUS_URI = os.getenv("MEMORY_MILVUS_URI", "http://127.0.0.1:19531")
NAMESPACE_COLLECTION = {
    "events": "salebot_events",
    "user_memory": "salebot_user_memory",
    "documents": "salebot_documents",
}


class ExternalRAGError(RuntimeError):
    pass


async def _embed(texts: list[str]) -> list[list[float]]:
    api_key = os.getenv("MEMORY_EMBEDDING_API_KEY", "")
    if not api_key:
        raise ExternalRAGError("未配置 MEMORY_EMBEDDING_API_KEY")
    async with httpx.AsyncClient(timeout=30) as client:
        resp = await client.post(
            f"{EMBED_URL.rstrip('/')}/embeddings",
            headers={"Authorization": f"Bearer {api_key}"},
            json={"model": EMBED_MODEL, "input": texts, "dimensions": EMBED_DIM},
        )
        if resp.status_code >= 400:
            raise ExternalRAGError(f"embedding HTTP {resp.status_code}")
        data = resp.json()["data"]
        return [item["embedding"] for item in sorted(data, key=lambda x: x["index"])]


class ExternalRAGClient:
    def __init__(self) -> None:
        self._milvus: MilvusClient | None = None
        self._ready: set[str] = set()

    def _client(self) -> MilvusClient:
        if self._milvus is None:
            self._milvus = MilvusClient(uri=MILVUS_URI)
        return self._milvus

    def _ensure_collection(self, namespace: str) -> str:
        name = NAMESPACE_COLLECTION.get(namespace, f"salebot_{namespace}")
        if name not in self._ready:
            client = self._client()
            if not client.has_collection(name):
                schema = CollectionSchema([
                    FieldSchema("id", DataType.VARCHAR, is_primary=True, max_length=128),
                    FieldSchema("vector", DataType.FLOAT_VECTOR, dim=EMBED_DIM),
                    FieldSchema("source_id", DataType.VARCHAR, max_length=256),
                    FieldSchema("content", DataType.VARCHAR, max_length=8192),
                    FieldSchema("knowledge_type", DataType.VARCHAR, max_length=64),
                    FieldSchema("created_at", DataType.VARCHAR, max_length=64),
                    FieldSchema("metadata", DataType.JSON),
                ])
                index_params = client.prepare_index_params()
                index_params.add_index(field_name="vector", index_type="AUTOINDEX", metric_type="COSINE")
                client.create_collection(collection_name=name, schema=schema, index_params=index_params)
            self._ready.add(name)
        return name

    async def upsert(self, *, namespace: str, documents: list[dict], tenant_id=None, department_id=None) -> dict:
        if not documents:
            return {"upserted": 0}
        name = self._ensure_collection(namespace)
        vectors = await _embed([str(d.get("content", "")) for d in documents])
        rows = []
        for doc, vec in zip(documents, vectors, strict=True):
            created = doc.get("created_at")
            if not created:
                created = datetime.now(UTC).isoformat()
            rows.append({
                "id": str(doc.get("chunk_id") or doc.get("id")),
                "vector": vec,
                "source_id": str(doc.get("source_id", "")),
                "content": str(doc.get("content", ""))[:8192],
                "knowledge_type": str(doc.get("knowledge_type", namespace)),
                "created_at": str(created),
                "metadata": doc.get("metadata") or {},
            })
        await asyncio.to_thread(self._client().upsert, collection_name=name, data=rows)
        return {"upserted": len(rows)}

    async def search(
        self,
        *,
        namespace: str,
        query: str,
        top_k: int = 5,
        min_score: float = 0.0,
        source_id: str | None = None,
        knowledge_types: list[str] | None = None,
        filters: dict[str, Any] | None = None,
        tenant_id=None,
        department_id=None,
    ) -> list[DocumentChunk]:
        name = self._ensure_collection(namespace)
        if not query.strip():
            return []
        vector = (await _embed([query]))[0]
        source_id = source_id or (filters or {}).get("thread_id")
        expr = f'source_id == "{source_id}"' if source_id else ""
        if knowledge_types:
            kinds = ", ".join(f'"{k}"' for k in knowledge_types)
            expr = f'{expr} and knowledge_type in [{kinds}]' if expr else f"knowledge_type in [{kinds}]"
        result = await asyncio.to_thread(
            self._client().search,
            collection_name=name,
            data=[vector],
            anns_field="vector",
            limit=max(top_k * 3, 10),
            filter=expr,
            output_fields=["source_id", "content", "knowledge_type", "created_at", "metadata"],
        )
        chunks: list[DocumentChunk] = []
        for hit in (result[0] if result else []):
            score = float(hit.get("distance", hit.get("score", 0.0)))
            if score < min_score:
                continue
            entity = hit.get("entity", {})
            raw_created = entity.get("created_at")
            try:
                created_at = datetime.fromisoformat(str(raw_created).replace("Z", "+00:00")) if raw_created else datetime.now(UTC)
            except ValueError:
                created_at = datetime.now(UTC)
            chunks.append(DocumentChunk(
                chunk_id=str(hit.get("id")),
                source_id=str(entity.get("source_id", "")),
                content=str(entity.get("content", "")),
                score=score,
                knowledge_type=str(entity.get("knowledge_type", namespace)),
                created_at=created_at,
                metadata=entity.get("metadata") or {},
            ))
        chunks.sort(key=lambda c: c.score or 0.0, reverse=True)
        return chunks[:top_k]

    async def delete(
        self,
        *,
        namespace: str,
        chunk_ids: list[str] | None = None,
        source_id: str | None = None,
        knowledge_type: str | None = None,
        tenant_id=None,
        department_id=None,
        filters: dict | None = None,
    ) -> dict:
        name = self._ensure_collection(namespace)
        if chunk_ids:
            expr = "id in [" + ", ".join(f'"{cid}"' for cid in chunk_ids) + "]"
        elif source_id:
            expr = f'source_id == "{source_id}"'
            if knowledge_type:
                expr += f' and knowledge_type == "{knowledge_type}"'
        else:
            return {"deleted": 0}
        await asyncio.to_thread(self._client().delete, collection_name=name, filter=expr)
        return {"deleted": len(chunk_ids or [])}


_external_rag_client: ExternalRAGClient | None = None


def get_external_rag_client() -> ExternalRAGClient:
    global _external_rag_client
    if _external_rag_client is None:
        _external_rag_client = ExternalRAGClient()
    return _external_rag_client
