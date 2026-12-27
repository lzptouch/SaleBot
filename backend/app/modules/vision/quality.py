"""图像解析质量看板（W4-5）：低置信率 / 字段缺失率 / 按场景切片。

口径：
- 统计对象：``image_analysis`` 近期记录（默认 30 天，上限 2000 条），
  含内容键复用记录（matched）——它们代表用户实际看到的解析结果；
- 低置信：``trade_result.confidence`` 低于 ``IMAGE_CONFIDENCE_THRESHOLD``；
  无置信度字段的历史记录计入 ``without_confidence``，不进入低置信分子分母
  （避免旧数据稀释比率，覆盖度单独呈现）；
- 字段缺失：关键购物字段为 null/空串即缺失（scene_type 缺失归为 other）。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.modules.vision.models import ImageAnalysis
from app.shared.config import settings
from app.shared.db import SessionLocal

KEY_FIELDS = ("scene_type", "product_name", "order_no", "amount", "tracking_no")
WINDOW_MAX_DAYS = 90
SAMPLE_LIMIT = 2000


def _is_missing(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


async def build_quality(days: int = 30) -> dict[str, Any]:
    days = max(1, min(WINDOW_MAX_DAYS, days))
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(ImageAnalysis.trade_result, ImageAnalysis.matched)
                .where(ImageAnalysis.created_at >= since, ImageAnalysis.error.is_(None))
                .order_by(ImageAnalysis.created_at.desc())
                .limit(SAMPLE_LIMIT)
            )
        ).all()

    total = len(rows)
    threshold = settings.image.confidence_threshold
    with_confidence = 0
    low_confidence = 0
    confidence_sum = 0.0
    missing_counts = {field: 0 for field in KEY_FIELDS}
    rows_with_extraction = 0
    by_scene: dict[str, dict[str, Any]] = {}

    for trade_result, _matched in rows:
        result = trade_result if isinstance(trade_result, dict) else {}
        scene = str(result.get("scene_type") or "other")
        scene_row = by_scene.setdefault(scene, {"scene_type": scene, "total": 0, "low_confidence": 0, "with_confidence": 0})
        scene_row["total"] += 1

        confidence = result.get("confidence")
        try:
            confidence_value = float(confidence)
        except (TypeError, ValueError):
            confidence_value = None
        if confidence_value is not None:
            with_confidence += 1
            confidence_sum += confidence_value
            scene_row["with_confidence"] += 1
            if confidence_value < threshold:
                low_confidence += 1
                scene_row["low_confidence"] += 1

        if result:
            rows_with_extraction += 1
            for field in KEY_FIELDS:
                if _is_missing(result.get(field)):
                    missing_counts[field] += 1

    def rate(part: int, whole: int) -> float | None:
        return round(part / whole, 4) if whole else None

    return {
        "days": days,
        "threshold": threshold,
        "total": total,
        "with_confidence": with_confidence,
        "without_confidence": total - with_confidence,
        "coverage": rate(with_confidence, total),
        "low_confidence": low_confidence,
        "low_confidence_rate": rate(low_confidence, with_confidence),
        "avg_confidence": round(confidence_sum / with_confidence, 4) if with_confidence else None,
        "missing_fields": {
            field: {"missing": missing_counts[field], "rate": rate(missing_counts[field], rows_with_extraction)}
            for field in KEY_FIELDS
        },
        "rows_with_extraction": rows_with_extraction,
        "by_scene": sorted(by_scene.values(), key=lambda item: -item["total"]),
    }
