from __future__ import annotations

import time
import uuid

import uvicorn
from fastapi import FastAPI, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.bootstrap.lifespan import lifespan
from app.bootstrap.routers import register_routers
from app.modules.vision.chat_ocr import UPLOAD_DIR, verify_upload_signature
from app.platform.identity.auth import ROLE_PERMISSIONS, cookie_names

# noqa: F401 - 注册 4 张 image_* 表
from app.shared import metrics
from app.shared.config import settings
from app.shared.context import trace_id_var
from app.shared.errors import DomainError, register_errors
from app.shared.ratelimit import RateLimitMiddleware
from app.shared.redis_client import redis_client
from app.shared.ws import manager

app = FastAPI(title="SaleBot", version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def trace_middleware(request: Request, call_next):
    trace_id = request.headers.get("x-trace-id") or f"trc_{uuid.uuid4().hex[:16]}"
    request.state.trace_id = trace_id
    context_token = trace_id_var.set(trace_id)
    started = time.perf_counter()
    status_code = "500"
    try:
        response = await call_next(request)
        status_code = str(response.status_code)
    finally:
        route = request.scope.get("route")
        route_path = getattr(route, "path", request.url.path)
        labels = {"method": request.method, "path": route_path}
        elapsed_ms = (time.perf_counter() - started) * 1000
        metrics.inc("salebot_http_requests_total", {**labels, "status": status_code})
        metrics.observe("salebot_http_request_duration_seconds", elapsed_ms / 1000, labels)
        trace_id_var.reset(context_token)
    response.headers["X-Trace-Id"] = trace_id
    response.headers["X-Response-Time-Ms"] = str(round(elapsed_ms, 2))
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    if settings.env == "prod":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# 全局限流位于最外层（W7-3）：先于 trace 记录，429 请求也计入 trace 与指标
app.add_middleware(RateLimitMiddleware)


register_errors(app)
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


@app.get("/uploads/{file_path:path}", include_in_schema=False)
async def serve_upload(
    file_path: str,
    request: Request,
    expires: int | None = Query(default=None),
    sig: str = Query(default=""),
):
    if not verify_upload_signature(file_path, expires, sig):
        sid = request.cookies.get(cookie_names(request.headers.get("x-client-app"))[0]) or request.cookies.get(settings.cookie_name)
        raw = await redis_client.get(f"auth:sid:{sid}") if sid else None
        if not raw:
            raise DomainError("FORBIDDEN", "图片链接无效或已过期", 403)
    target = (UPLOAD_DIR / file_path).resolve()
    if not target.is_relative_to(UPLOAD_DIR.resolve()) or not target.is_file():
        raise DomainError("NOT_FOUND", "文件不存在", 404)
    return FileResponse(target)

register_routers(app)


@app.get("/api/v1/meta")
async def meta():
    return {"code": 1, "message": "ok", "data": {"name": "SaleBot", "roles": list(ROLE_PERMISSIONS), "ws": manager.stats()}}


if __name__ == "__main__":
    if settings.salebot_role == "worker":
        raise SystemExit("SALEBOT_ROLE=worker 请使用 `python -m app.worker` 启动（不注册 HTTP 路由，只消费任务）")
    uvicorn.run("app.main:app", host="0.0.0.0", port=settings.app_port, reload=False)
