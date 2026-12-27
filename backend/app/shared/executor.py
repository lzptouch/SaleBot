"""任务执行器抽象：把「任务集合 + 调度循环」与「在哪里执行」解耦。

- ``InProcessExecutor``（默认）：单进程内周期执行，单步异常隔离（既有语义）；
- ``StreamExecutor``（W7-8，SALEBOT_EXECUTOR=stream）：api 进程做**生产者**
  （每轮把注册任务名 XADD 到 Redis Stream ``salebot:jobs``），worker 进程做
  **消费者**（XREADGROUP 认领执行后 XACK，闲置 60s 的悬挂条目 XAUTOCLAIM 重投）。
  至少一次语义：任务幂等由各 job 内部既有保证（dedup_key/条件更新/日期键）。
"""

from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Awaitable, Callable, Protocol

logger = logging.getLogger("salebot.executor")

JobFunc = Callable[[], Awaitable[Any]]
JobSource = Callable[[], list[tuple[str, JobFunc]]]

STREAM_KEY = "salebot:jobs"
CONSUMER_GROUP = "executors"
RECLAIM_MIN_IDLE_MS = 60_000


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


class StreamExecutor:
    """Redis Stream 执行器：producer 发布任务名，consumer 认领执行（W7-8）。"""

    def __init__(self, jobs: JobSource, interval_seconds: float, *, mode: str, consumer: str) -> None:
        if mode not in {"producer", "consumer"}:
            raise ValueError(f"未知 StreamExecutor 模式: {mode}")
        self._jobs = jobs
        self._interval = max(5.0, interval_seconds)
        self._mode = mode
        self._consumer = consumer or f"consumer-{os.getpid()}"

    # ---------------------------------------------------------------- 生产
    async def publish_once(self) -> int:
        """把当前注册表全部任务名发布到 Stream；返回发布条数。"""
        from app.shared.redis_client import redis_client

        names = [name for name, _ in self._jobs()]
        for name in names:
            await redis_client.xadd(STREAM_KEY, {"job": name})
        return len(names)

    # ---------------------------------------------------------------- 消费
    async def _ensure_group(self) -> None:
        from app.shared.redis_client import redis_client

        try:
            await redis_client.xgroup_create(STREAM_KEY, CONSUMER_GROUP, id="0", mkstream=True)
        except Exception as exc:  # noqa: BLE001 - BUSYGROUP 表示已存在
            if "BUSYGROUP" not in str(exc):
                raise

    async def _run_named(self, name: str) -> None:
        funcs = dict(self._jobs())
        func = funcs.get(name)
        if func is None:
            logger.warning("stream job %s 未注册，跳过", name)
            return
        try:
            await func()
        except Exception as exc:  # noqa: BLE001 - 单任务失败不中断消费循环
            logger.warning("stream job %s failed: %s", name, exc)

    async def consume_once(self, batch_size: int = 10) -> int:
        """认领一批任务执行并 ACK；悬挂条目（闲置 60s）重投。返回处理条数。"""
        from app.shared.redis_client import redis_client

        await self._ensure_group()
        handled = 0
        # redis-py 各版本返回形状不同：(next_id, entries[, deleted])，统一取 entries
        reclaimed = await redis_client.xautoclaim(
            STREAM_KEY, CONSUMER_GROUP, self._consumer, min_idle_time=RECLAIM_MIN_IDLE_MS, start_id="0-0", count=batch_size
        )
        reclaimed_entries = reclaimed[1] if isinstance(reclaimed, (list, tuple)) and len(reclaimed) >= 2 else []
        for entry_id, fields in reclaimed_entries:
            await self._run_named(_decode_job(fields))
            await redis_client.xack(STREAM_KEY, CONSUMER_GROUP, entry_id)
            handled += 1
        claimed = await redis_client.xreadgroup(
            CONSUMER_GROUP, self._consumer, {STREAM_KEY: ">"}, count=batch_size, block=1
        )
        for _stream, entries in claimed or []:
            for entry_id, fields in entries:
                await self._run_named(_decode_job(fields))
                await redis_client.xack(STREAM_KEY, CONSUMER_GROUP, entry_id)
                handled += 1
        return handled

    async def run_forever(self, stop: asyncio.Event) -> None:
        logger.info("stream executor started mode=%s consumer=%s interval=%ss", self._mode, self._consumer, self._interval)
        while not stop.is_set():
            try:
                if self._mode == "producer":
                    await self.publish_once()
                else:
                    await self.consume_once()
            except Exception as exc:  # noqa: BLE001 - 单轮失败（Redis 抖动等）不退出
                logger.warning("stream executor round failed: %s", exc)
            try:
                await asyncio.wait_for(stop.wait(), timeout=self._interval)
            except TimeoutError:
                continue
        logger.info("stream executor stopped mode=%s", self._mode)


def _decode_job(fields: Any) -> str:
    if isinstance(fields, dict):
        value = fields.get("job", "")
        if isinstance(value, bytes):
            return value.decode("utf-8", "replace")
        return str(value)
    if isinstance(fields, (list, tuple)) and len(fields) >= 2:
        return _decode_job({str(fields[0]): fields[1]})
    return ""


_default_factory: Callable[[JobSource, float], JobExecutor] | None = None


def create_executor(jobs: JobSource, interval_seconds: float) -> JobExecutor:
    """按配置构造执行器：SALEBOT_EXECUTOR=stream 时按 SALEBOT_ROLE 选择生产/消费。"""
    if _default_factory is not None:
        return _default_factory(jobs, interval_seconds)
    from app.shared.config import settings

    if settings.executor_backend == "stream":
        mode = "consumer" if settings.salebot_role == "worker" else "producer"
        return StreamExecutor(jobs, interval_seconds, mode=mode, consumer=f"{settings.salebot_role}-{os.getpid()}")
    return InProcessExecutor(jobs, interval_seconds)
