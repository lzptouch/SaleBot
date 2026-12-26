"""后台定时任务注册表与主循环。

具体业务补偿逻辑归属各业务域（handoff / sales / delivery / help_center / pool / memory），
通过 ``register_job`` 在组合根（bootstrap）注册，核心调度器不反向依赖业务模块。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable

from app.shared.config import settings

logger = logging.getLogger("salebot.scheduler")

JobFunc = Callable[[], Awaitable[Any]]
_JOBS: list[tuple[str, JobFunc]] = []


def register_job(name: str, func: JobFunc) -> None:
    """注册一个定时补偿步骤；同名重复注册会覆盖旧实现。"""
    global _JOBS
    _JOBS = [(n, f) for n, f in _JOBS if n != name]
    _JOBS.append((name, func))


def registered_jobs() -> list[str]:
    return [name for name, _ in _JOBS]


def clear_jobs() -> None:
    _JOBS.clear()


async def run_once() -> dict[str, Any]:
    result: dict[str, Any] = {}
    for name, func in list(_JOBS):
        try:
            result[name] = await func()
        except Exception as exc:  # noqa: BLE001 - 定时任务不能因单步失败退出
            logger.warning("scheduler step %s failed: %s", name, exc)
            result[name] = {"error": str(exc)}
    return result


async def loop(stop: asyncio.Event) -> None:
    logger.info("scheduler started interval=%ss", settings.scheduler_interval)
    while not stop.is_set():
        await run_once()
        try:
            await asyncio.wait_for(stop.wait(), timeout=max(5, settings.scheduler_interval))
        except TimeoutError:
            continue
    logger.info("scheduler stopped")


def start(stop: asyncio.Event) -> asyncio.Task:
    return asyncio.create_task(loop(stop), name="salebot-scheduler")
