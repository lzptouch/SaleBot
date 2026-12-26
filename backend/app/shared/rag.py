"""外部 RAG 客户端（Kquery / 通用检索服务）。

参照 KAiSupport ``services/external_rag_client.py`` 与 SaleHelper
``infrastructure/external_rag_client.py``：SaleBot **不在本地做解析、切片、
Embedding 或索引**，所有知识库读写都转发到外部 RAG 服务。

* 配置缺失时抛 ``RagConfigError``，路由映射为 503，禁止静默使用本地语料；
* 独立连接池、并发信号量、总超时预算，对 429/5xx 与网络错误做有限重试；
* 每次调用记录 Prometheus 指标，不向上游异常消息泄露响应体。
"""

from __future__ import annotations

import asyncio
import math
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote, urlsplit
from uuid import uuid4

import httpx

from app.shared.config import settings
from app.shared.context import trace_id_var
from app.shared.metrics import inc, observe, set_gauge


class ExternalRagError(RuntimeError):
    pass


class ExternalRagTimeout(ExternalRagError):
    pass


class ExternalRagConfigError(ExternalRagError):
    pass


class ExternalRagClient:
    _RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._semaphore: asyncio.Semaphore | None = None

    def _config(self) -> dict[str, Any]:
        provider = (settings.rag_provider or "generic").strip().lower()
        if provider not in {"generic", "kquery"}:
            raise ExternalRagConfigError("RAG_PROVIDER 只能是 generic 或 kquery")
        base = (settings.rag_base_url or "").strip().rstrip("/")
        if not base:
            raise ExternalRagConfigError("未配置 RAG_BASE_URL，外部知识库不可用")
        parsed = urlsplit(base)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ExternalRagConfigError("RAG_BASE_URL 必须是合法的 http(s) 地址")
        default_search = "/ask" if provider == "kquery" else "/search"
        default_upload = "/knowledge/upload" if provider == "kquery" else "/documents"
        default_files = "/knowledge/files" if provider == "kquery" else "/documents"
        search_path = settings.rag_search_path or default_search
        upload_path = settings.rag_upload_path or default_upload
        files_path = settings.rag_files_path or default_files
        for name, value in (("search", search_path), ("upload", upload_path), ("files", files_path), ("health", settings.rag_health_path)):
            if not value.startswith("/") or ".." in value or "\\" in value:
                raise ExternalRagConfigError(f"RAG {name} 路径非法: {value}")
        return {
            "provider": provider,
            "base_url": base,
            "search_url": f"{base}{search_path}",
            "upload_url": f"{base}{upload_path}",
            "files_url": f"{base}{files_path}",
            "health_url": f"{base}{settings.rag_health_path}",
            "api_key": settings.rag_api_key.strip(),
            "timeout": settings.rag_timeout,
            "connect_timeout": settings.rag_connect_timeout,
            "upload_timeout": settings.rag_upload_timeout,
            "max_retries": max(0, settings.rag_max_retries),
            "max_concurrency": max(1, settings.rag_max_concurrency),
        }

    def _headers(self, cfg: dict[str, Any], request_id: str | None = None) -> dict[str, str]:
        headers = {"X-Request-ID": request_id or trace_id_var.get("") or f"rag_{uuid4().hex[:16]}"}
        if cfg["api_key"]:
            headers["Authorization"] = f"Bearer {cfg['api_key']}"
        return headers

    def _get_client(self, cfg: dict[str, Any]) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(cfg["timeout"], connect=cfg["connect_timeout"], pool=10.0),
                limits=httpx.Limits(max_connections=cfg["max_concurrency"] * 2, max_keepalive_connections=cfg["max_concurrency"]),
                follow_redirects=False,
            )
        return self._client

    def _sem(self, limit: int) -> asyncio.Semaphore:
        if self._semaphore is None:
            self._semaphore = asyncio.Semaphore(limit)
        return self._semaphore

    async def aclose(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    @staticmethod
    def _retry_after(response: httpx.Response) -> float | None:
        value = response.headers.get("Retry-After")
        if not value:
            return None
        try:
            delay = float(value)
            return max(0.0, delay) if math.isfinite(delay) else None
        except ValueError:
            try:
                retry_at = parsedate_to_datetime(value)
                if retry_at.tzinfo is None:
                    retry_at = retry_at.replace(tzinfo=timezone.utc)
                return max(0.0, (retry_at - datetime.now(timezone.utc)).total_seconds())
            except (TypeError, ValueError):
                return None

    async def _request(self, method: str, url: str, *, label: str, cfg: dict[str, Any], timeout: float, json_body: dict | None = None, files: dict | None = None) -> httpx.Response:
        sem = self._sem(cfg["max_concurrency"])
        deadline = time.monotonic() + timeout
        started = time.perf_counter()
        status = "error"
        set_gauge("salebot_rag_inflight", float(getattr(self, "_inflight", 0) + 1))
        self._inflight = getattr(self, "_inflight", 0) + 1
        try:
            await asyncio.wait_for(sem.acquire(), timeout=max(0.1, deadline - time.monotonic()))
            try:
                client = self._get_client(cfg)
                for attempt in range(cfg["max_retries"] + 1):
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise ExternalRagTimeout(f"external RAG {label} timed out")
                    try:
                        response = await client.request(
                            method,
                            url,
                            json=json_body,
                            files=files,
                            headers={**self._headers(cfg), **({"Content-Type": "application/json"} if json_body is not None else {})},
                            timeout=httpx.Timeout(remaining, connect=min(cfg["connect_timeout"], remaining)),
                        )
                    except (httpx.TimeoutException, httpx.RequestError) as exc:
                        if attempt < cfg["max_retries"]:
                            inc("salebot_rag_retries_total", {"label": label, "reason": "network"})
                            await asyncio.sleep(min(0.1 * (2**attempt), max(0.0, deadline - time.monotonic())))
                            continue
                        raise ExternalRagError(f"external RAG {label} network error") from exc
                    if response.status_code in {200, 201}:
                        status = "ok"
                        return response
                    if response.status_code in self._RETRY_STATUSES and attempt < cfg["max_retries"]:
                        delay = self._retry_after(response) or 0.1 * (2**attempt)
                        inc("salebot_rag_retries_total", {"label": label, "reason": "429" if response.status_code == 429 else "5xx"})
                        await asyncio.sleep(min(delay, max(0.0, deadline - time.monotonic())))
                        continue
                    raise ExternalRagError(f"external RAG {label} failed with HTTP {response.status_code}")
            finally:
                sem.release()
        except asyncio.TimeoutError as exc:
            raise ExternalRagTimeout(f"external RAG {label} timed out waiting for slot") from exc
        finally:
            self._inflight = max(0, getattr(self, "_inflight", 1) - 1)
            set_gauge("salebot_rag_inflight", float(self._inflight))
            observe("salebot_rag_request_duration_seconds", time.perf_counter() - started, {"label": label})
            inc("salebot_rag_requests_total", {"label": label, "status": status})
        raise ExternalRagError(f"external RAG {label} failed")

    @staticmethod
    def _payload(response: httpx.Response) -> Any:
        try:
            data = response.json()
        except ValueError as exc:
            raise ExternalRagError("external RAG returned non-JSON response") from exc
        if isinstance(data, dict) and "code" in data and "data" in data and data.get("code") not in {1, 0, 200}:
            raise ExternalRagError(f"external RAG returned error code {data.get('code')}")
        return data

    @staticmethod
    def _normalize_hit(item: dict[str, Any], rank: int) -> dict[str, Any]:
        content = str(item.get("content") or item.get("text") or "").strip()
        if not content:
            raise ExternalRagError("external RAG hit missing content")
        doc_id = str(item.get("doc_id") or item.get("document_id") or item.get("file_id") or "")
        chunk_id = str(item.get("chunk_id") or item.get("id") or f"{doc_id or 'chunk'}#{rank}")
        try:
            score = float(item.get("score") or item.get("similarity") or 0.0)
        except (TypeError, ValueError):
            score = 0.0
        return {
            "chunk_id": chunk_id,
            "doc_id": doc_id,
            "title": str(item.get("title") or item.get("filename") or item.get("source") or "知识库"),
            "content": content,
            "score": round(max(0.0, min(1.0, score)), 4),
        }

    async def search(self, query: str, top_k: int = 5) -> list[dict[str, Any]]:
        cfg = self._config()
        if cfg["provider"] == "kquery":
            body = {"question": query, "top_k": top_k, "mode": "auto"}
        else:
            body = {"query": query, "top_k": top_k, "score_threshold": 0.0, "tenant_id": "default", "request_id": trace_id_var.get("")}
        response = await self._request("POST", cfg["search_url"], label="search", cfg=cfg, timeout=cfg["timeout"], json_body=body)
        payload = self._payload(response)
        if cfg["provider"] == "kquery":
            data = payload.get("data") if isinstance(payload, dict) else None
            raw = (data or {}).get("evidence") if isinstance(data, dict) else None
            items = [item for item in (raw or []) if isinstance(item, dict) and item.get("used") is not False]
        else:
            data = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), (list, dict)) else payload
            if isinstance(data, dict):
                items = data.get("chunks") or data.get("documents") or data.get("hits") or []
            else:
                items = data if isinstance(data, list) else []
        hits = [self._normalize_hit(item, index + 1) for index, item in enumerate(items) if isinstance(item, dict)]
        return hits[:top_k]

    async def upload_document(self, filename: str, data: bytes, content_type: str = "application/octet-stream") -> dict[str, Any]:
        cfg = self._config()
        files = {"file": (filename, data, content_type)}
        response = await self._request("POST", cfg["upload_url"], label="upload", cfg=cfg, timeout=cfg["upload_timeout"], files=files)
        payload = self._payload(response)
        result = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
        if not isinstance(result, dict):
            raise ExternalRagError("external RAG upload returned invalid response")
        return result

    async def upload_text(self, title: str, content: str) -> dict[str, Any]:
        cfg = self._config()
        if cfg["provider"] == "kquery":
            return await self.upload_document(f"{title}.txt", content.encode("utf-8"), "text/plain")
        response = await self._request("POST", cfg["upload_url"], label="upload_text", cfg=cfg, timeout=cfg["timeout"], json_body={"title": title, "content": content})
        payload = self._payload(response)
        result = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
        return result if isinstance(result, dict) else {"raw": result}

    async def list_documents(self) -> list[dict[str, Any]]:
        cfg = self._config()
        response = await self._request("GET", cfg["files_url"], label="list", cfg=cfg, timeout=cfg["timeout"])
        payload = self._payload(response)
        data = payload.get("data") if isinstance(payload, dict) and "data" in payload else payload
        if isinstance(data, list):
            return [x for x in data if isinstance(x, dict)]
        if isinstance(data, dict):
            return [x for x in (data.get("documents") or data.get("files") or data.get("items") or []) if isinstance(x, dict)]
        raise ExternalRagError("external RAG list returned invalid response")

    async def delete_document(self, doc_id: str) -> dict[str, Any]:
        cfg = self._config()
        response = await self._request("DELETE", f"{cfg['files_url']}/{quote(doc_id, safe='')}", label="delete", cfg=cfg, timeout=cfg["upload_timeout"])
        payload = self._payload(response)
        result = payload.get("data") if isinstance(payload, dict) and isinstance(payload.get("data"), dict) else payload
        return result if isinstance(result, dict) else {"deleted": True}

    async def health(self) -> dict[str, Any]:
        cfg = self._config()
        response = await self._request("GET", cfg["health_url"], label="health", cfg=cfg, timeout=min(cfg["timeout"], 10.0))
        payload = self._payload(response)
        return {"ok": True, "provider": cfg["provider"], "upstream": payload if isinstance(payload, dict) else {"status": "ok"}}


rag_service = ExternalRagClient()


async def close_rag_client() -> None:
    await rag_service.aclose()


class RagFeatureUnsupported(ExternalRagError):
    pass


async def get_document(doc_id: str) -> dict[str, Any]:
    docs = await rag_service.list_documents()
    for doc in docs:
        if str(doc.get("doc_id") or doc.get("id")) == doc_id:
            return doc
    raise ExternalRagError(f"document {doc_id} not found")


async def get_document_content(doc_id: str) -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("GET", f"{cfg['files_url'].rsplit('/', 1)[0]}/preview/{quote(doc_id, safe='')}", label="preview", cfg=cfg, timeout=cfg["timeout"])
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def reparse_document(doc_id: str) -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("POST", f"{cfg['files_url'].rsplit('/', 1)[0]}/{quote(doc_id, safe='')}/reparse", label="reparse", cfg=cfg, timeout=cfg["upload_timeout"], json_body={})
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def get_ingest_task(task_id: str) -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("GET", f"{cfg['base_url']}/knowledge/ingest/tasks/{quote(task_id, safe='')}", label="ingest_task", cfg=cfg, timeout=cfg["timeout"])
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def retry_ingest_task(task_id: str) -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("POST", f"{cfg['base_url']}/knowledge/ingest/tasks/{quote(task_id, safe='')}/retry", label="ingest_retry", cfg=cfg, timeout=cfg["upload_timeout"], json_body={})
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def graph_build() -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("POST", f"{cfg['base_url']}/graph/build", label="graph_build", cfg=cfg, timeout=cfg["upload_timeout"], json_body={})
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def graph_build_status(task_id: str) -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("GET", f"{cfg['base_url']}/graph/build/{quote(task_id, safe='')}", label="graph_task", cfg=cfg, timeout=cfg["timeout"])
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def graph_stats() -> dict[str, Any]:
    cfg = rag_service._config()
    resp = await rag_service._request("GET", f"{cfg['base_url']}/knowledge/stats", label="graph_stats", cfg=cfg, timeout=cfg["timeout"])
    payload = rag_service._payload(resp)
    return payload.get("data") if isinstance(payload, dict) and "data" in payload else payload


async def image_search(query: str, top_k: int = 5) -> list[dict[str, Any]]:
    cfg = rag_service._config()
    if cfg["provider"] == "kquery":
        raise RagFeatureUnsupported("当前 Kquery 版本未提供独立以文搜图端点")
    hits = await rag_service.search(query, top_k=top_k)
    return [h for h in hits if "image" in str(h).lower()]
