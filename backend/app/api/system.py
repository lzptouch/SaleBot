from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Header, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import func, select, text

from app.bootstrap.models import OfflineMessage, QueueEntry
from app.modules.service import delivery
from app.shared.config import settings
from app.shared.context import trace_id_var
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok
from app.shared.llm import get_gateway
from app.shared.metrics import inc, observe, registry, set_gauge
from app.shared.mongo import collection, ping_mongo
from app.shared.redis_client import redis_client
from app.shared.ws import manager

router = APIRouter(tags=["系统"])


async def dependencies() -> dict[str, Any]:
    result = {}
    try:
        await redis_client.ping()
        result["redis"] = True
    except Exception:
        result["redis"] = False
    try:
        async with SessionLocal() as db:
            await db.execute(text("SELECT 1"))
        result["mysql"] = True
    except Exception:
        result["mysql"] = False
    result["mongo"] = await ping_mongo()
    return result


@router.get("/health/live")
async def live():
    return ok({"alive": True})


@router.get("/health/ready")
async def ready():
    deps = await dependencies()
    critical = all(deps.values())
    return JSONResponse(ok(deps), status_code=200 if critical else 503)


@router.get("/health")
async def health():
    return ok({"service": "salebot", "deps": await dependencies()})


# Kquery 风格分层探针别名（W7-5）：编排系统与云探针按此约定路由流量
@router.get("/livez")
async def livez():
    return await live()


@router.get("/readyz")
async def readyz():
    return await ready()


@router.get("/healthz")
async def healthz():
    return await health()


@router.get("/metrics")
async def metrics():
    stats = manager.stats()
    set_gauge("salebot_ws_connections", stats["connections"], help_text="Current WebSocket connections")
    set_gauge("salebot_ws_accounts", stats["accounts"], help_text="Accounts with active WebSocket connections")
    from prometheus_client import generate_latest

    # 双轨合并导出：自研 Registry + 官方 prometheus_client（按指标名去重）
    custom_text = registry.render()
    official_text = generate_latest().decode("utf-8")
    official_lines = [
        line for line in official_text.splitlines()
        if not line.startswith("# HELP salebot_ws_") and not any(line.startswith(f"{n}_") or line.startswith(f"{n}{{") for n in ("salebot_http_requests_total", "salebot_http_request_duration_seconds"))
    ]
    return PlainTextResponse(custom_text + "\n".join(official_lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")


def internal_required(x_internal_token: str = Header(default="")) -> None:
    if x_internal_token != settings.internal_token:
        raise DomainError("FORBIDDEN", "内部令牌错误", 403)


@router.get("/internal/runtime")
async def runtime(_: None = Depends(internal_required)):
    from app.shared.retention import retention_table


    return ok({"ws": manager.stats(), "pid": "single-process", "env": settings.env, "llm": get_gateway().health(), "retention": retention_table()})


@router.get("/internal/queues")
async def queues(_: None = Depends(internal_required)):
    async with SessionLocal() as db:
        waiting = await db.scalar(select(func.count()).select_from(QueueEntry).where(QueueEntry.status == "waiting"))
        offline = await db.scalar(select(func.count()).select_from(OfflineMessage).where(OfflineMessage.status == "pending"))
    return ok({"queue_waiting": waiting or 0, "offline_pending": offline or 0})


@router.post("/internal/queues/{queue_name}/dlq/replay")
async def dlq_replay(queue_name: str, _: None = Depends(internal_required)):
    from app.modules.service.pool import pool_service


    replayed = await pool_service.dispatch_queued() if queue_name in {"default", "dlq"} else 0
    return ok({"queue": queue_name, "replayed": replayed})


@router.post("/internal/handoff/timeout-scan")
async def handoff_timeout_scan(_: None = Depends(internal_required)):
    from app.modules.service import handoff


    return ok(await handoff.scan_handoff_timeouts())


@router.post("/internal/candidates/expire-scan")
async def candidate_expire_scan(_: None = Depends(internal_required)):
    from app.modules.sales import service as sales


    return ok(await sales.expire_candidates())


@router.post("/internal/offline/replay")
async def offline_replay(_: None = Depends(internal_required)):
    return ok(await delivery.replay_pending())


_TELEMETRY_HITS: dict[str, list[float]] = {}


def _telemetry_allowed(request: Request) -> None:
    import time

    limit = settings.telemetry_rate_limit_per_min
    if limit <= 0:
        return
    ip = request.client.host if request.client else "unknown"
    now = time.monotonic()
    hits = [ts for ts in _TELEMETRY_HITS.get(ip, []) if ts > now - 60]
    if len(hits) >= limit:
        raise DomainError("RATE_LIMITED", "遥测上报过于频繁", 429)
    hits.append(now)
    _TELEMETRY_HITS[ip] = hits


@router.post("/api/v1/observability/client-errors")
async def client_error(payload: dict[str, Any], request: Request):
    _telemetry_allowed(request)
    doc = {
        "app": str(payload.get("app", "unknown"))[:32],
        "message": str(payload.get("message", ""))[:500],
        "stack": str(payload.get("stack", ""))[:2000],
        "url": str(payload.get("url", ""))[:500],
        "trace_id": trace_id_var.get(""),
        "created_at": datetime.now(UTC),
    }
    await collection("client_errors").insert_one(dict(doc))
    inc("salebot_client_errors_total", {"app": doc["app"]})
    return ok({"stored": True})


@router.post("/api/v1/observability/web-vitals")
async def web_vital(payload: dict[str, Any], request: Request):
    _telemetry_allowed(request)
    metric_name = str(payload.get("metric", ""))[:32]
    value = float(payload.get("value", 0))
    if metric_name and value >= 0:
        observe("salebot_web_vital_seconds", value / 1000, {"app": str(payload.get("app", "unknown"))[:32], "metric": metric_name})
    doc = {
        "app": str(payload.get("app", "unknown"))[:32],
        "metric": metric_name,
        "value": value,
        "rating": str(payload.get("rating", ""))[:16],
        "url": str(payload.get("url", ""))[:500],
        "created_at": datetime.now(UTC),
    }
    await collection("web_vitals").insert_one(dict(doc))
    return ok({"stored": True})


@router.get("/")
async def root():
    return ok({"name": "SaleBot", "version": "0.1.0", "docs": "/docs"})
