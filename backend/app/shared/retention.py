"""数据保留策略集中登记（借鉴 SaleHelper `core/retention.py`）。

启动时幂等创建 Mongo TTL 索引；通过 `retention_table()` 在 `/internal/runtime` 暴露给审计。
"""

from __future__ import annotations

from typing import Any

from app.shared.config import settings
from app.shared.logger import get_logger
from app.shared.mongo import collection

logger = get_logger(__name__)

# (集合, 时间字段, 保留秒数, 说明)
RETENTION_POLICIES: list[tuple[str, str, int, str]] = [
    ("events", "timestamp", 365 * 86400, "统一事件流保留 365 天"),
    ("client_errors", "created_at", 90 * 86400, "前端异常遥测保留 90 天"),
    ("web_vitals", "created_at", 90 * 86400, "前端性能遥测保留 90 天"),
]


async def ensure_retention_ttl_indexes() -> dict[str, int]:
    if not settings.retention_enabled:
        return {"created": 0, "skipped": len(RETENTION_POLICIES)}
    created = 0
    for name, field, seconds, _ in RETENTION_POLICIES:
        try:
            await collection(name).create_index([(field, 1)], expireAfterSeconds=seconds, name=f"ttl_{field}")
            created += 1
        except Exception as exc:  # noqa: BLE001 - 单索引失败不阻断启动
            logger.warning("创建保留 TTL 索引失败 %s.%s: %s", name, field, exc)
    return {"created": created, "skipped": 0}


def retention_table() -> list[dict[str, Any]]:
    return [
        {"collection": name, "field": field, "retention_days": seconds // 86400, "description": desc}
        for name, field, seconds, desc in RETENTION_POLICIES
    ]
