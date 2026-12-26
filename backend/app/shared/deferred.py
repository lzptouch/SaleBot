"""响应后置任务（复制自 imageIdentify `app/infra/deferred.py`）。

约束：任务异常必须被消费（否则 asyncio 打 "Task exception was never retrieved"）；
停机必须 drain，否则审计日志丢尾部。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable

from app.shared.logger import get_logger

logger = get_logger(__name__)
_pending: set[asyncio.Task] = set()


def _on_done(task: asyncio.Task) -> None:
    _pending.discard(task)
    if task.cancelled():
        return
    exc = task.exception()
    if exc is not None:
        logger.error("后置任务失败: %s: %s", type(exc).__name__, exc, exc_info=exc)


def schedule(coro: Awaitable[None]) -> None:
    """把协程转为后台任务执行（响应立即返回，任务异步完成）。"""
    task = asyncio.ensure_future(coro)
    _pending.add(task)
    task.add_done_callback(_on_done)


async def drain(timeout: float = 5.0) -> None:
    """等待未完成后置任务收尾（lifespan 关闭时调用）。"""
    if not _pending:
        return
    await asyncio.wait(set(_pending), timeout=timeout)
