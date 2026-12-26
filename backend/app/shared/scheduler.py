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


def snapshot_jobs() -> list[tuple[str, JobFunc]]:
    """返回当前注册表的不可变快照，供执行器（shared.executor）驱动。"""
    return list(_JOBS)


def clear_jobs() -> None:
    _JOBS.clear()


async def run_once() -> dict[str, Any]:
    """手动执行一轮全部任务（测试与内部触发用）；生产循环走 executor.InProcessExecutor。"""
    from app.shared import executor

    exec_impl = executor.InProcessExecutor(snapshot_jobs, settings.scheduler_interval)
    return await exec_impl.run_once()


async def loop(stop: asyncio.Event) -> None:
    from app.shared import executor

    await executor.InProcessExecutor(snapshot_jobs, settings.scheduler_interval).run_forever(stop)


def start(stop: asyncio.Event) -> asyncio.Task:
    return asyncio.create_task(loop(stop), name="salebot-scheduler")
