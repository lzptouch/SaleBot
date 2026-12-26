"""预处理节点：初始化单图状态 + 单图入口级内容键前置去重。"""

from __future__ import annotations

from typing import Any

from app.modules.vision.pipeline import monitor
from app.modules.vision.pipeline.nodes.content_key import CONTENT_KEY_HIT_SCORE, fetch_by_content_key
from app.modules.vision.pipeline.state import ImageProcessState
from app.shared.config import settings
from app.shared.logger import get_logger
from app.shared.metrics import inc

logger = get_logger(__name__)


async def preprocess_node(state: ImageProcessState) -> dict[str, Any]:
    image_id = state.image_id
    md5 = state.meta.md5 if state.meta else ""
    historical = state.request_historical
    if historical is None and (state.image_count or 1) == 1 and md5 and settings.image.persistence_enabled:
        historical = await fetch_by_content_key(md5)
        if historical:
            inc(monitor.CONTENT_KEY_HIT, {"kind": "single"})
            logger.info("[%s] preprocess 阶段命中复用: md5=%s score=%.1f", image_id, md5[:8], CONTENT_KEY_HIT_SCORE)

    if historical:
        return {
            "matched": True,
            "description": historical.get("description") or "",
            "trade_result": historical.get("trade_result"),
            "extraction": historical.get("trade_result"),
            "parse_method": "content_key_hit",
            "md5": md5,
        }

    return {
        "matched": False,
        "description": "",
        "parse_method": "",
        "error": None,
        "md5": md5,
    }
