"""阶段守卫共用的纯函数谓词（与任何具体业务通道无关）。"""

from __future__ import annotations

from typing import Any, Mapping

_QUALIFICATION_FIELDS = (
    "occupation",
    "capital_tier",
    "risk_tolerance",
    "investment_preference",
    "investment_goals",
    "investment_experience",
    "broker_name",
    "account_type",
)
_EMPTY_VALUES = {"", "unknown", "***", "none", "null"}


def as_bool(value: Any) -> bool:
    """把任意布尔型标志（bool / "true" / "1" 字符串等）统一为 bool。"""
    if isinstance(value, bool):
        return value
    return str(value or "").strip().lower() in ("true", "1")


def as_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump()
    if hasattr(value, "dict"):
        return value.dict()
    return {}


def has_qualification_context(user_profile: Any) -> bool:
    """判断系统是否已经了解至少一项有意义的用户信息。"""
    profile = as_mapping(user_profile)
    for field in _QUALIFICATION_FIELDS:
        value = profile.get(field)
        if isinstance(value, (list, tuple, set, dict)):
            if value:
                return True
            continue
        if value is not None and str(value).strip().lower() not in _EMPTY_VALUES:
            return True
    return False
