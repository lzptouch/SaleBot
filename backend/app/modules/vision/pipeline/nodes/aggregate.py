"""汇总节点：整理内容键命中或待提取的单图结果（无分类节点）。"""

from __future__ import annotations

from typing import Any

from app.modules.vision.pipeline import monitor, repository
from app.modules.vision.pipeline.state import ImageProcessState
from app.schemas.image import PerImageResult
from app.shared.logger import get_logger

logger = get_logger(__name__)


@monitor.timed_node("aggregate")
async def aggregate_node(state: ImageProcessState) -> dict[str, Any]:
    image_id = state.image_id
    matched = state.matched
    description = state.description
    trade_result: dict[str, Any] | None = None

    if matched:
        historical = state.request_historical or await repository.get_analysis(state.image_id)
        if historical:
            description = historical.get("description") or description
            trade_result = historical.get("trade_result")
            return {
                "results": [
                    *state.results,
                    PerImageResult(
                        index=state.current_index,
                        image_id=image_id,
                        matched=True,
                        description=description,
                        trade_result=trade_result,
                        extraction=trade_result,
                        confidence=historical.get("confidence") or _confidence_of(trade_result),
                        low_confidence_fields=list(historical.get("low_confidence_fields") or _low_confidence_of(trade_result)),
                    ),
                ],
                "trade_result": trade_result,
                "description": description,
            }
        logger.info("[%s] 内容键命中但历史结果缺失，转入提取流程", image_id)
        return {"matched": False, "description": description}

    extraction = state.extraction
    result_item = PerImageResult(
        index=state.current_index,
        image_id=image_id,
        matched=False,
        description=description,
        trade_result=extraction,
        extraction=extraction,
        confidence=_confidence_of(extraction),
        low_confidence_fields=_low_confidence_of(extraction),
    )
    return {
        "results": [*state.results, result_item],
        "trade_result": extraction,
        "description": description,
    }


def _confidence_of(extraction: dict[str, Any] | None) -> float | None:
    """W4-1：模型自评置信度（0~1），非法值按未提供处理。"""
    if not isinstance(extraction, dict):
        return None
    try:
        value = float(extraction.get("confidence"))
    except (TypeError, ValueError):
        return None
    return round(min(1.0, max(0.0, value)), 4)


def _low_confidence_of(extraction: dict[str, Any] | None) -> list[str]:
    """W4-1：低置信字段列表（模型自评），过滤非字符串项。"""
    if not isinstance(extraction, dict):
        return []
    raw = extraction.get("low_confidence_fields")
    if not isinstance(raw, list):
        return []
    return [str(item)[:64] for item in raw if item]
