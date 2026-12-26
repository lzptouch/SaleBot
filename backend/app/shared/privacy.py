"""隐私数据擦除处理器注册表（共享内核，不依赖具体业务域）。"""

from __future__ import annotations

from typing import Any, Awaitable, Callable

PurgeHandler = Callable[[str], Awaitable[dict[str, Any]]]

_HANDLERS: dict[str, PurgeHandler] = {}


def register_purge_handler(name: str, handler: PurgeHandler) -> None:
    _HANDLERS[name] = handler


def clear_purge_handlers() -> None:
    _HANDLERS.clear()


async def run_purge_handlers(account_id: str) -> dict[str, Any]:
    report: dict[str, Any] = {}
    for name, handler in list(_HANDLERS.items()):
        report[name] = await handler(account_id)
    return report
