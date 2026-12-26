"""跨域共享的序列化工具（零业务依赖）。"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any


def json_value(value: Any) -> Any:
    if isinstance(value, datetime):
        # 库里是无时区的 UTC，统一补 +00:00，前端才能按本地时区正确渲染
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC).isoformat()
    if isinstance(value, Decimal):
        # 金额统一走 DECIMAL 存储；序列化时转 float 以匹配前端数字契约
        return float(value)
    if isinstance(value, dict):
        return {k: json_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_value(v) for v in value]
    return value


def model_dict(obj: Any) -> dict[str, Any]:
    return json_value({k: v for k, v in obj.__dict__.items() if not k.startswith("_")})
