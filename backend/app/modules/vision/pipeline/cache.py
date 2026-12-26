"""图像分析缓存与失败冷却（Fail-Open：Redis 异常只降级，不阻断主流程）。"""

from __future__ import annotations

import json
import time
from typing import Any

from app.modules.vision.pipeline import monitor
from app.shared import metrics
from app.shared.config import settings
from app.shared.logger import get_logger
from app.shared.redis_client import redis_client

logger = get_logger(__name__)


def _analysis_key(image_id: str) -> str:
    return f"{settings.image.cache_key_prefix}{image_id}"


def _fail_key(kind: str, scope: str) -> str:
    return f"{settings.image.fail_key_prefix}{kind}:{scope}"


async def get_analysis(image_id: str) -> dict[str, Any] | None:
    if not settings.image.persistence_enabled or not monitor.switches.get("cache_enabled") or not image_id:
        return None
    try:
        raw = await redis_client.get(_analysis_key(image_id))
        if raw:
            data = json.loads(raw)
            return data if isinstance(data, dict) else None
    except Exception as exc:  # noqa: BLE001 - Fail-Open
        logger.warning("分析缓存读取失败（回源 MySQL）: %s", exc)
    return None


async def set_analysis(image_id: str, payload: dict[str, Any]) -> None:
    if not settings.image.persistence_enabled or not monitor.switches.get("cache_enabled") or not image_id:
        return
    try:
        await redis_client.set(
            _analysis_key(image_id),
            json.dumps(payload, ensure_ascii=False, default=str),
            ex=max(60, settings.image.cache_ttl_sec),
        )
    except Exception as exc:  # noqa: BLE001 - Fail-Open
        logger.warning("分析缓存写入失败（跳过缓存）: %s", exc)


async def delete_analysis(image_id: str) -> tuple[bool, int]:
    """删除缓存；返回 (是否成功, 尝试次数)。重试耗尽只记 ERROR，不抛异常。"""
    attempts = 0
    for attempt in range(1, max(1, settings.image.consistency_retry_times) + 1):
        attempts = attempt
        try:
            await redis_client.delete(_analysis_key(image_id))
            return True, attempts
        except Exception as exc:  # noqa: BLE001
            wait = settings.image.consistency_retry_backoff_sec * (2 ** (attempt - 1))
            wait += wait * settings.image.consistency_retry_jitter
            logger.warning("缓存删除失败（第 %s 次）: %s", attempt, exc)
            if attempt < settings.image.consistency_retry_times:
                import asyncio

                await asyncio.sleep(wait)
    logger.error("缓存删除重试耗尽，残留由后续对账清理: image_id=%s", image_id)
    return False, attempts


async def purge_prefix(prefix: str) -> int:
    """按 image_id 前缀清理缓存（管理端 A24）。返回删除键数。"""
    pattern = f"{settings.image.cache_key_prefix}{prefix}*"
    deleted = 0
    try:
        async for key in redis_client.scan_iter(match=pattern, count=200):
            if await redis_client.delete(key):
                deleted += 1
    except Exception as exc:  # noqa: BLE001
        logger.warning("缓存批量清理失败: %s", exc)
    return deleted


async def is_in_cooldown(kind: str, scope: str) -> bool:
    if settings.image.fail_cooldown_sec <= 0 or not monitor.switches.get("fail_cooldown_enabled") or not scope:
        return False
    try:
        hit = bool(await redis_client.exists(_fail_key(kind, scope)))
        if hit:
            metrics.inc(monitor.FAIL_COOLDOWN_HIT, {"kind": kind})
        return hit
    except Exception as exc:  # noqa: BLE001
        logger.warning("失败冷却读取异常（Fail-Open 放行）: %s", exc)
        return False


async def mark_cooldown(kind: str, scope: str) -> None:
    if settings.image.fail_cooldown_sec <= 0 or not scope:
        return
    try:
        await redis_client.set(_fail_key(kind, scope), str(int(time.time())), ex=settings.image.fail_cooldown_sec)
    except Exception as exc:  # noqa: BLE001
        logger.warning("失败冷却写入异常: %s", exc)
