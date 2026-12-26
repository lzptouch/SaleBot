"""请求级共享预算（复制自 imageIdentify `app/core/budget.py`）。

为什么不是每级一个固定超时：固定分段之和必然超过边缘预算，而单级又无法判断
"再等几秒就能成功"。共享 deadline 让每级都只看剩余预算，cap 只用于防止某一级吃光预算。
"""

from __future__ import annotations

import time
from contextvars import ContextVar

from app.shared.config import settings

request_start_ts: ContextVar[float | None] = ContextVar("request_start_ts", default=None)


def start_request() -> float:
    """在请求进门第一刻调用，返回基准时间戳。"""
    now = time.monotonic()
    request_start_ts.set(now)
    return now


def current_deadline() -> float | None:
    """当前请求的绝对 deadline（time.monotonic 基准）；未启用或无上下文返回 None。"""
    start = request_start_ts.get()
    if start is None:
        return None
    deadline_sec = settings.image.request_deadline_sec
    return start + deadline_sec if deadline_sec > 0 else None


def wait_budget(deadline_ts: float | None, cap: float) -> float:
    """某级排队/等待的实际超时：``min(cap, 剩余预算)``，下限 0.5s 防立即失败。"""
    if deadline_ts is None:
        return cap
    remaining = deadline_ts - time.monotonic()
    return max(0.5, min(cap, remaining))


def remaining_budget(deadline_ts: float | None) -> float:
    """剩余预算秒数；未启用返回 inf。"""
    if deadline_ts is None:
        return float("inf")
    return deadline_ts - time.monotonic()
