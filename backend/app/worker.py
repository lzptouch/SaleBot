"""Worker 进程入口（W7-7）：不注册 HTTP 路由，只初始化基础设施并运行任务消费循环。

用法：SALEBOT_ROLE=worker SALEBOT_EXECUTOR=stream python -m app.worker

- 组合根复用与 lifespan 相同的基础设施装配（Mongo/记忆索引、任务与清理处理器注册）；
- 执行器模式：stream 时作为 Redis Stream 消费者（任务由 api 进程生产）；
  inprocess 时作为独立轮询进程（单 worker 形态可用，勿与 api 进程同时跑）；
- SIGTERM/SIGINT 触发优雅停机（与 api 进程同一套组件关闭顺序）。
"""

from __future__ import annotations

import asyncio
import logging
import signal

logger = logging.getLogger("salebot.worker")


async def run() -> None:
    from app.bootstrap.jobs import register_default_jobs
    from app.bootstrap.purge import register_default_purge_handlers
    from app.modules.sales.persona import ensure_persona_speech_indexes
    from app.modules.sales.service import ensure_mongo_indexes
    from app.platform.audit.service import audit  # noqa: F401 - 注册 audit.forward 消费 handler
    from app.platform.memory import ensure_indexes as ensure_memory_indexes
    from app.shared import executor, scheduler
    from app.shared.config import settings
    from app.shared.db import engine
    from app.shared.llm import close_gateway
    from app.shared.rag import close_rag_client
    from app.shared.retention import ensure_retention_ttl_indexes

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    logger.info("worker starting role=%s executor=%s", settings.salebot_role, settings.executor_backend)

    await ensure_mongo_indexes()
    await ensure_memory_indexes()
    await ensure_persona_speech_indexes()
    await ensure_retention_ttl_indexes()
    register_default_jobs()
    register_default_purge_handlers()

    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - 非 Unix 平台
            logger.warning("平台不支持信号处理器，worker 将依赖其他停机方式")

    exec_impl = executor.create_executor(scheduler.snapshot_jobs, float(settings.scheduler_interval))
    task = asyncio.create_task(exec_impl.run_forever(stop), name="salebot-worker-executor")
    logger.info("worker started")
    try:
        await task
    finally:
        await close_gateway()
        await close_rag_client()
        await engine.dispose()
        logger.info("worker stopped")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
