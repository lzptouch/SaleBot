"""内容键全等快查节点（Redis → MySQL Cache-Aside）。"""

from __future__ import annotations

from typing import Any

from app.modules.vision.pipeline import monitor, repository
from app.modules.vision.pipeline.state import ImageProcessState
from app.shared.config import settings
from app.shared.logger import get_logger
from app.shared.metrics import inc

logger = get_logger(__name__)
CONTENT_KEY_HIT_SCORE = 1.0


async def fetch_by_content_key(md5: str) -> dict[str, Any] | None:
    try:
        return await repository.get_analysis(md5)
    except Exception as exc:  # noqa: BLE001 - 快查失败仅降级为未命中
        logger.warning("内容键快查失败（降级为未命中）: md5=%s err=%s", md5[:8], exc)
        return None


@monitor.timed_node("content_key", predicate=lambda _s: settings.image.persistence_enabled)
async def content_key_node(state: ImageProcessState) -> dict[str, Any]:
    image_count = state.image_count or 1
    if image_count > 1:
        logger.info("[%s] 多图请求跳过逐图内容键复用", state.image_id)
        return {"matched": False}
    if not settings.image.persistence_enabled:
        return {"matched": False}

    md5 = state.md5
    if md5 and await fetch_by_content_key(md5):
        inc(monitor.CONTENT_KEY_HIT, {"kind": "single"})
        logger.info("[%s] 内容键命中（复用历史分析）: md5=%s", state.image_id, md5[:8])
        return {"matched": True}

    inc(monitor.CONTENT_KEY_MISS, {"kind": "single"})
    return {"matched": False}
