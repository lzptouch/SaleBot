import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

logger = logging.getLogger("salebot.utils")
_tasks: set[asyncio.Task] = set()


def spawn_background(coro: Coroutine[Any, Any, Any], name: str | None = None) -> asyncio.Task:
    task = asyncio.create_task(coro, name=name)
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return task
