"""任务执行器抽象：把「任务集合 + 调度循环」与「在哪里执行」解耦。

默认 ``InProcessExecutor`` 保持既有语义（单事件循环内周期执行、单步异常隔离），
未来 ``StreamExecutor``（Redis Stream + 租约，见对齐计划 W7-8）只需实现同一协议，
业务任务注册代码零改动。
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Awaitable, Callable, Protocol

logger = logging.getLogger("salebot.executor")

JobFunc = Callable[[], Awaitable[Any]]
JobSource = Callable[[], list[tuple[str, JobFunc]]]


class JobExecutor(Protocol):
    """后台任务执行器协议。"""

    async def run_forever(self, stop: asyncio.Event) -> None:
        """运行调度循环直至 ``stop`` 被置位；单步异常不得导致循环退出。"""
        ...


class InProcessExecutor:
    """进程内实现：周期驱动 JobSource 快照，单步失败仅记录不退出。"""

    def __init__(self, jobs: JobSource, interval_seconds: float) -> None:
        self._jobs = jobs
        self._interval = max(5.0, interval_seconds)

    async def run_once(self) -> dict[str, Any]:
        """执行一轮全部任务（供测试与手动触发），单步异常隔离。"""
        result: dict[str, Any] = {}
        for name, func in self._jobs():
            try:
                result[name] = await func()
            except Exception as exc:  # noqa: BLE001 - 定时任务不能因单步失败退出
                logger.warning("executor step %s failed: %s", name, exc)
                result[name] = {"error": str(exc)}
        return result

    async def run_forever(self, stop: asyncio.Event) -> None:
        logger.info("executor started interval=%ss", self._interval)
        while not stop.is_set():
            await self.run_once()
            try:
                await asyncio.wait_for(stop.wait(), timeout=self._interval)
            except TimeoutError:
                continue
        logger.info("executor stopped")


_default_factory: Callable[[JobSource, float], JobExecutor] | None = None


def create_executor(jobs: JobSource, interval_seconds: float) -> JobExecutor:
    """按配置构造执行器；未知/未配置实现回退进程内。"""
    if _default_factory is not None:
        return _default_factory(jobs, interval_seconds)
    return InProcessExecutor(jobs, interval_seconds)
