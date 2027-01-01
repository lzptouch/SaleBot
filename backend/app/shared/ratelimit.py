"""全局限流中间件（固定窗口桶，Redis 后端）。

设计要点：
- 按「会话 Cookie > Widget vid > IP」解析客户端标识，每标识每分钟独立窗口；
- 路径规则可配：默认窗口宽松，登录端点单独收紧（防爆破）；
- 健康探针、指标、静态上传等路径豁免，避免误伤基础设施与签名直链；
- Redis 故障时降级为放行并计数告警指标，限流器不能成为新的可用性单点。
"""

from __future__ import annotations

import time
from typing import Awaitable, Callable

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.shared import metrics
from app.shared.config import settings
from app.shared.redis_client import redis_client

# 窗口长度固定 60 秒；值与配置键对应（每分钟配额）
_WINDOW_SECONDS = 60

# 路径前缀豁免：探针、指标、文档、签名上传直链
_EXEMPT_PREFIXES = (
    "/health",
    "/livez",
    "/readyz",
    "/healthz",
    "/metrics",
    "/docs",
    "/openapi.json",
    "/uploads/",
)

# 登录等预认证端点恒按 IP 计数：登录会轮换会话 Cookie，按 sid 计数会被绕过（W4 修复）
_IP_ONLY_PREFIXES = (
    "/api/v1/auth/login",
    "/api/v1/auth/mobile/login",
    "/api/v1/auth/mobile/password/request",
    "/api/v1/auth/mobile/password/reset",
)

_RULES: list[tuple[str, int]] = [
    ("/api/v1/auth/login", settings.rate_limit_login_per_minute),
    ("/api/v1/auth/mobile/login", settings.rate_limit_login_per_minute),
    ("/api/v1/auth/mobile/password/request", settings.rate_limit_login_per_minute),
    ("/api/v1/auth/mobile/password/reset", settings.rate_limit_login_per_minute),
]

DEFAULT_LIMIT = settings.rate_limit_per_minute


def _client_key(request: Request) -> str:
    path = request.url.path
    if not path.startswith(_IP_ONLY_PREFIXES):
        sid = request.cookies.get(settings.cookie_name)
        if sid:
            return f"sid:{sid}"
        vid = request.cookies.get("salebot_widget_vid") or request.query_params.get("vid")
        if vid:
            return f"vid:{vid}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def _rule_for(path: str) -> tuple[str, int]:
    for prefix, limit in _RULES:
        if path.startswith(prefix):
            return prefix, limit
    return "default", DEFAULT_LIMIT


async def _window_hits(key: str) -> tuple[int, bool]:
    """返回 (当前窗口计数, redis 是否可用)。固定窗口：INCR + 首击置过期。"""
    try:
        hits = await redis_client.incr(key)
        if hits == 1:
            await redis_client.expire(key, _WINDOW_SECONDS)
        return int(hits), True
    except Exception:  # noqa: BLE001 - 限流器故障必须放行主链路
        return 0, False


class RateLimitMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        path = request.url.path
        if not settings.rate_limit_enabled or request.method == "OPTIONS" or path.startswith(_EXEMPT_PREFIXES):
            return await call_next(request)

        rule, limit = _rule_for(path)
        if limit <= 0:
            return await call_next(request)

        key = f"rate:{_client_key(request)}:{rule}"
        hits, ok = await _window_hits(key)
        if not ok:
            metrics.inc("salebot_ratelimit_degraded_total", help_text="Rate limiter degraded: redis unavailable, requests allowed")
            return await call_next(request)

        remaining = max(0, limit - hits)
        if hits > limit:
            metrics.inc("salebot_http_rate_limited_total", {"rule": rule}, help_text="Requests rejected by global rate limit")
            return JSONResponse(
                status_code=429,
                content={
                    "code": "RATE_LIMITED",
                    "message": "请求过于频繁，请稍后再试",
                    "data": None,
                    "http_status": 429,
                    "path": path,
                    "method": request.method,
                    "trace_id": getattr(request.state, "trace_id", ""),
                },
                headers={
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                    "Retry-After": str(max(1, _WINDOW_SECONDS - int(time.time()) % _WINDOW_SECONDS)),
                },
            )

        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response
