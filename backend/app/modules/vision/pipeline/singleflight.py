"""按内容键（md5）的请求合并（single-flight）。

同一内容键的并发请求共享同一次分析流水线执行（preprocess + content_key +
aggregate + 购物场景结构化提取与落库），避免「并发窗口内重复分析」。

设计边界：
- 只共享「单图工作流执行」（L2 层），不共享「请求级组装」（trade_result 提取 /
  messageId / 落库），因此 form_fields 等请求级字段的差异不受影响；
- 只广播成功结果，失败不共享（避免瞬态抖动放大为批量失败）；
- dry_run / skip_llm 请求旁路（避免模拟流量污染真实请求）；
- 进程内 single-flight：当前单副本部署有效；多副本需换 Redis 分布式锁。
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from app.shared.logger import get_logger

logger = get_logger(__name__)

T = TypeVar("T")

_MAX_INFLIGHT = 256
"""在飞任务表容量上限（超出淘汰最旧），防内存泄漏。"""

_inflight: OrderedDict[str, asyncio.Task[Any]] = OrderedDict()
"""md5 → 在飞单图工作流任务。get→create 之间无 await（单事件循环内天然原子）。"""


async def run_singleflight(
    key: str,
    factory: Callable[[], Awaitable[T]],
    *,
    bypass: bool = False,
) -> tuple[T, bool]:
    """执行「按 key 合并」的协程；返回 (结果, 是否为复用 follower)。

    :param bypass: True 时完全旁路（/monitor/simulate 的 dry_run / skip_llm 场景）。
    """
    if bypass or not key:
        return await factory(), False  # 完全旁路

    task = _inflight.get(key)
    if task is not None and task.done():
        task = None  # 已完成但尚未清理：当新 leader

    if task is None:
        task = asyncio.ensure_future(factory())
        _inflight[key] = task
        _inflight.move_to_end(key)
        task.add_done_callback(lambda _t: _inflight.pop(key, None))  # 完成即清理
        if len(_inflight) > _MAX_INFLIGHT:
            _inflight.popitem(last=False)
        reused = False
    else:
        _inflight.move_to_end(key)
        reused = True

    try:
        result = await asyncio.shield(task)  # shield：follower 取消不连带取消 leader
    except asyncio.CancelledError:
        raise
    except Exception:
        if reused:
            # follower 侧：leader 失败不共享，自行重试一次
            return await factory(), False
        raise
    return result, reused
