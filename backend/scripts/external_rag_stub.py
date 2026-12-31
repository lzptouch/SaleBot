"""外部 RAG 契约 Stub（移植 SaleHelper `external_rag_stub`）。

实现 SaleBot `app/shared/rag.py` 消费的 generic 契约（`/search`、`/documents`、
`/health`）以及 Kquery 别名（`/ask`、`/knowledge/upload`、`/knowledge/files`），
并补齐图谱构建与统计端点（`/graph/build`、`/graph/build/{task_id}`、
`/knowledge/stats`），使管理端知识库代理的全路由验收可闭环。
支持请求头注入故障，供 G-01 验收与 CI 使用：
* `x-rag-stub-delay`: 人为延迟秒数（用于触发客户端超时）
* `x-rag-stub-status`: 强制返回 HTTP 状态码（如 500 / 429）
* `x-rag-stub-invalid-json: 1`: 返回非法 JSON

用法：
    uv run python -m scripts.external_rag_stub --port 19100
    uv run python -m scripts.external_rag_stub --self-test
"""

from __future__ import annotations

import argparse
import asyncio
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response

app = FastAPI(title="SaleBot External RAG Stub")
_DOCUMENTS: dict[str, dict[str, Any]] = {
    "doc-refund": {
        "doc_id": "doc-refund",
        "title": "退款政策",
        "content": "支持 7 天无理由退货，定制商品除外。",
        "score": 0.95,
    }
}


async def _fault(response_factory, request: Request):
    delay = float(request.headers.get("x-rag-stub-delay") or 0)
    if delay > 0:
        await asyncio.sleep(delay)
    status = int(request.headers.get("x-rag-stub-status") or 0)
    if status:
        return JSONResponse(status_code=status, content={"error": f"stub forced {status}"})
    if request.headers.get("x-rag-stub-invalid-json") == "1":
        return Response(content=b"{not-valid-json", media_type="application/json")
    return response_factory()


@app.get("/health")
async def health(request: Request):
    return await _fault(lambda: {"status": "ok"}, request)


def _match(query: str, content: str) -> bool:
    if not query:
        return True
    return query in content or any(ch in content for ch in query)


@app.post("/search")
async def search(request: Request):
    body = await request.json()
    query = str(body.get("query") or "")
    top_k = int(body.get("top_k") or 5)
    hits = [doc for doc in _DOCUMENTS.values() if _match(query, doc["content"])]
    return await _fault(lambda: {"data": {"chunks": hits[:top_k]}}, request)


@app.post("/documents")
async def upload(request: Request):
    if request.headers.get("content-type", "").startswith("multipart/form-data"):
        form = await request.form()
        filename = getattr(form.get("file"), "filename", "upload.txt")
        doc_id = f"doc-{len(_DOCUMENTS) + 1}"
        _DOCUMENTS[doc_id] = {"doc_id": doc_id, "title": filename, "content": "stub uploaded", "score": 1.0}
    else:
        body = await request.json()
        doc_id = f"doc-{len(_DOCUMENTS) + 1}"
        _DOCUMENTS[doc_id] = {"doc_id": doc_id, "title": body.get("title", doc_id), "content": body.get("content", ""), "score": 1.0}
    return await _fault(lambda: {"data": _DOCUMENTS[doc_id]}, request)


@app.get("/documents")
async def list_documents(request: Request):
    return await _fault(lambda: {"data": list(_DOCUMENTS.values())}, request)


@app.delete("/documents/{doc_id}")
async def delete_document(doc_id: str, request: Request):
    _DOCUMENTS.pop(doc_id, None)
    return await _fault(lambda: {"data": {"deleted": True}}, request)


@app.post("/ask")
async def ask(request: Request):
    body = await request.json()
    question = str(body.get("question") or "")
    evidence = [{**doc, "used": True} for doc in _DOCUMENTS.values() if _match(question, doc["content"])]
    return await _fault(lambda: {"code": 0, "data": {"evidence": evidence}}, request)


@app.post("/knowledge/upload")
async def kquery_upload(request: Request):
    return await upload(request)


@app.get("/knowledge/files")
async def kquery_files(request: Request):
    return await list_documents(request)


@app.delete("/knowledge/files/{doc_id}")
async def kquery_delete_file(doc_id: str, request: Request):
    """Kquery 风格删除别名，与 /documents/{doc_id} 行为一致。"""
    _DOCUMENTS.pop(doc_id, None)
    return await _fault(lambda: {"data": {"deleted": True}}, request)


# --- 图谱构建与统计（管理端 /admin/knowledge/graph/* 依赖） ---

_GRAPH_TASKS: dict[str, dict[str, Any]] = {}


@app.post("/graph/build")
async def graph_build(request: Request):
    """启动一次图谱构建任务，立即返回 task_id（异步语义，与真实服务一致）。"""
    task_id = f"gtask-{len(_GRAPH_TASKS) + 1}"
    _GRAPH_TASKS[task_id] = {
        "task_id": task_id,
        "status": "completed",
        "nodes": len(_DOCUMENTS),
        "edges": 0,
    }
    return await _fault(lambda: {"data": _GRAPH_TASKS[task_id]}, request)


@app.get("/graph/build/{task_id}")
async def graph_build_status(task_id: str, request: Request):
    task = _GRAPH_TASKS.get(task_id)
    if task is None:
        return await _fault(lambda: JSONResponse(status_code=404, content={"error": "task not found"}), request)
    return await _fault(lambda: {"data": task}, request)


@app.get("/knowledge/stats")
async def knowledge_stats(request: Request):
    """知识库统计：文档数、图谱节点数与边数。"""
    payload = {
        "documents": len(_DOCUMENTS),
        "nodes": len(_DOCUMENTS),
        "edges": 0,
        "graph_tasks": len(_GRAPH_TASKS),
    }
    return await _fault(lambda: {"data": payload}, request)


async def self_test() -> int:
    import httpx

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://stub") as client:
        ok = await client.post("/search", json={"query": "退款", "top_k": 3})
        forced = await client.post("/search", json={"query": "退款"}, headers={"x-rag-stub-status": "500"})
        invalid = await client.post("/search", json={"query": "退款"}, headers={"x-rag-stub-invalid-json": "1"})
        start = time.monotonic()
        await client.post("/search", json={"query": "退款"}, headers={"x-rag-stub-delay": "0.3"})
        delayed = time.monotonic() - start >= 0.25
        build = await client.post("/graph/build", json={})
        task_id = build.json()["data"]["task_id"]
        status = await client.get(f"/graph/build/{task_id}")
        stats = await client.get("/knowledge/stats")
    passed = (
        ok.status_code == 200
        and ok.json()["data"]["chunks"][0]["doc_id"] == "doc-refund"
        and forced.status_code == 500
        and invalid.status_code == 200
        and delayed
        and build.status_code == 200
        and status.json()["data"]["task_id"] == task_id
        and stats.json()["data"]["documents"] == len(_DOCUMENTS)
    )
    print(f"external_rag_stub self-test: {'PASS' if passed else 'FAIL'} (500={forced.status_code}, delay={delayed}, invalid_json={invalid.status_code == 200}, graph={build.status_code})")
    return 0 if passed else 1


def main() -> int:
    parser = argparse.ArgumentParser(description="外部 RAG 故障契约 Stub")
    parser.add_argument("--port", type=int, default=19100)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        return asyncio.run(self_test())
    import uvicorn

    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
