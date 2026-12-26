"""时间工具（schemas 共享层）。

``now_dt`` 原在 ``core.utils`` —— 但 ``schemas/`` 按规范**不得引用其他层**
（03 篇 §9），而大量实体（persistence 等）的字段默认值
需要它，因此下沉到 schemas 共享区；``core.utils`` 再导出保持兼容。
"""

from __future__ import annotations

from datetime import datetime, timezone

__all__ = ["now_dt"]


def now_dt() -> datetime:
    """获取当前 UTC 时间（标准化时间戳）。"""
    return datetime.now(timezone.utc)
