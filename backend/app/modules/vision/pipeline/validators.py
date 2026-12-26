"""购物场景图像分析产出校验。"""

from __future__ import annotations

from typing import Any

from app.modules.vision.pipeline.agents.common import normalize_brief_result, validate_brief_result
from app.shared.logger import get_logger

logger = get_logger(__name__)


def validate_output_payload(
    data: dict[str, Any] | None,
    results: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """端点最终输出前校验：归一化字段并做软校验，完全无有效内容时返回 None。"""
    if data is None or not isinstance(data, dict):
        return None
    if not any(str(data.get(k) or "").strip() for k in ("description", "ocr_text", "order_no", "product_name", "tracking_no")):
        logger.warning("validate_output_payload: 分析结果为空，降级 None")
        return None
    normalized = normalize_brief_result(data)
    validate_brief_result(normalized)
    for key in ("is_valid", "issues"):
        normalized.pop(key, None)
    return normalized
