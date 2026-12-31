"""营销活动公共原语：时间窗、业务日（Asia/Shanghai）、状态机断言与参数解析。"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.shared.errors import DomainError

BUSINESS_TZ_OFFSET = timedelta(hours=8)


def parse_dt(value: Any, field: str = "时间", *, required: bool = False) -> datetime | None:
    """解析 ISO 时间字符串为 UTC naive datetime；无时区按 UTC 处理。"""
    if value in (None, ""):
        if required:
            raise DomainError("VALIDATION_ERROR", f"缺少{field}", 422)
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        except ValueError as exc:
            raise DomainError("VALIDATION_ERROR", f"{field}格式不正确", 422) from exc
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


def in_window(starts_at: datetime | None, ends_at: datetime | None, moment: datetime) -> bool:
    if starts_at and starts_at > moment:
        return False
    return not (ends_at and ends_at <= moment)


def assert_transition(current: str, target: str, transitions: dict[str, set[str]], code: str) -> None:
    if target not in transitions.get(current, set()):
        raise DomainError(code, f"状态不能从 {current} 变更为 {target}", 409, {"current": current, "target": target})


def business_day(moment: datetime | None = None) -> date:
    """业务日按 Asia/Shanghai（UTC+8）计算。"""
    current = moment or datetime.now(UTC).replace(tzinfo=None)
    return (current + BUSINESS_TZ_OFFSET).date()


def business_day_str(moment: datetime | None = None) -> str:
    return business_day(moment).isoformat()


def previous_day(date_str: str) -> str:
    return (date.fromisoformat(date_str) - timedelta(days=1)).isoformat()


__all__ = [
    "assert_transition",
    "business_day",
    "business_day_str",
    "in_window",
    "parse_dt",
    "previous_day",
]
