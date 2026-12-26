"""请求级落库闸门：图像分析失败零入库（无业务分类概念）。"""

from __future__ import annotations

from app.schemas.image import PerImageResult


def should_persist_request_result(
    results: list[PerImageResult],
    analysis_result: dict | None,
) -> tuple[bool, str]:
    """返回 (是否落库, 原因)。

    - no_valid_result：全部图 error 或被 deadline 截断；
    - extract_failed：未命中历史缓存且结构化分析失败。
    """
    if not any(not r.error for r in results):
        return False, "no_valid_result"
    if not analysis_result:
        return False, "extract_failed"
    return True, ""
