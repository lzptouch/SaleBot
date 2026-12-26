"""跨通道生成幂等（移植自 SaleHelper `core/generation_guard.py`）。

以业务 request_message_id 为键：重复请求直接回放结果，同键异体抛 409，
并发未决返回 REQUEST_IN_PROGRESS；Redis 故障 Fail-Open 放行。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from app.shared.config import settings
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.redis_client import redis_client

logger = get_logger(__name__)


def _fingerprint(payload: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


async def begin(request_message_id: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    """返回非 None 表示可直接回放；返回 None 表示获取执行权。"""
    if not request_message_id:
        return None
    fp = _fingerprint(payload)
    pending_key = f"gen_idem:{request_message_id}:pending"
    result_key = f"gen_idem:{request_message_id}:result"
    try:
        cached = await redis_client.get(result_key)
        if cached:
            data = json.loads(cached)
            if data.get("fp") == fp:
                return data["result"]
            raise DomainError("IDEMPOTENCY_CONFLICT", "同一 request_message_id 对应不同请求内容", 409)
        acquired = await redis_client.set(pending_key, fp, ex=settings.generation_guard_pending_ttl, nx=True)
        if not acquired:
            existing = await redis_client.get(pending_key)
            if existing and existing != fp:
                raise DomainError("IDEMPOTENCY_CONFLICT", "同一 request_message_id 对应不同请求内容", 409)
            raise DomainError("REQUEST_IN_PROGRESS", "相同请求正在处理中，请稍候", 409)
    except DomainError:
        raise
    except Exception as exc:  # noqa: BLE001 - Fail-Open
        logger.warning("GenerationGuard 读取异常（放行）: %s", exc)
    return None


async def complete(request_message_id: str, payload: dict[str, Any], result: dict[str, Any]) -> None:
    if not request_message_id:
        return
    try:
        await redis_client.set(
            f"gen_idem:{request_message_id}:result",
            json.dumps({"fp": _fingerprint(payload), "result": result}, ensure_ascii=False),
            ex=settings.generation_guard_result_ttl,
        )
        await redis_client.delete(f"gen_idem:{request_message_id}:pending")
    except Exception as exc:  # noqa: BLE001
        logger.warning("GenerationGuard 写入异常: %s", exc)


async def release(request_message_id: str) -> None:
    if not request_message_id:
        return
    try:
        await redis_client.delete(f"gen_idem:{request_message_id}:pending")
    except Exception as exc:  # noqa: BLE001
        logger.debug("释放生成幂等键失败: %s", exc)
