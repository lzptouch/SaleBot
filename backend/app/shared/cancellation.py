"""统一取消契约（移植自 SaleHelper `core/cancellation.py`）。

先给 drain 宽限让写库类任务自然完成，再统一 cancel 并用 grace 限时等待，
避免 wait_for(shield(task)) 幽灵任务与无限 gather 卡死关闭。
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CancelPolicy:
    drain: float = 0.0
    grace: float = 0.2


async def cancel_all(
    tasks: list[asyncio.Task[Any] | Awaitable[Any]],
    policy: CancelPolicy | None = None,
    *,
    observe: Callable[[str], None] | None = None,
) -> dict[str, int]:
    policy = policy or CancelPolicy()
    pending = [t for t in tasks if not t.done()]
    if not pending:
        return {"drained": 0, "cancelled": 0, "timed_out": 0}
    wrapped = [t if isinstance(t, asyncio.Task) else asyncio.ensure_future(t) for t in pending]

    if policy.drain > 0:
        done, wrapped = await asyncio.wait(wrapped, timeout=policy.drain)
    else:
        done = set()

    for task in wrapped:
        task.cancel()
    if wrapped:
        _, still_running = await asyncio.wait(wrapped, timeout=policy.grace)
    else:
        still_running = set()

    if still_running and observe:
        observe("cancel_timeout")
    for task in wrapped:
        if task.done() and not task.cancelled():
            _ = task.exception()  # 消费异常，避免 never retrieved
    return {
        "drained": len(done),
        "cancelled": len(wrapped) - len(still_running),
        "timed_out": len(still_running),
    }
