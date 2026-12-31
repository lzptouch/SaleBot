"""商城支付方式配置：启停、排序、使用场景与展示信息。

配置存 `SystemConfig`，不保存任何渠道密钥；真实密钥仍走环境变量。后台保存后下一次
下单/充值会重新读取，所以关闭某渠道无需重启进程。
"""

from __future__ import annotations

import json
from typing import Any

from app.bootstrap.models import SystemConfig
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.logger import get_logger

CONFIG_KEY = "mall_pay_methods"

DEFAULT_PAY_METHODS: tuple[dict[str, Any], ...] = (
    {
        "code": "balance",
        "name": "余额支付",
        "enabled": True,
        "sort_order": 10,
        "icon": "",
        "scenes": ["order"],
        "description": "使用商城余额支付订单",
    },
    {
        "code": "mock",
        "name": "模拟支付",
        "enabled": True,
        "sort_order": 20,
        "icon": "",
        "scenes": ["order", "recharge"],
        "description": "仅用于演示与联调的模拟渠道",
    },
    {
        "code": "wechat",
        "name": "微信支付（沙箱）",
        "enabled": True,
        "sort_order": 30,
        "icon": "",
        "scenes": ["order", "recharge"],
        "description": "异步渠道，未配置真实商户时按沙箱回调",
    },
    {
        "code": "alipay",
        "name": "支付宝（沙箱）",
        "enabled": True,
        "sort_order": 40,
        "icon": "",
        "scenes": ["order", "recharge"],
        "description": "异步渠道，未配置真实商户时按沙箱回调",
    },
    {
        "code": "cod",
        "name": "货到付款",
        "enabled": True,
        "sort_order": 50,
        "icon": "",
        "scenes": ["order"],
        "description": "下单后待发货，不发起在线扣款",
    },
)


def _defaults() -> list[dict[str, Any]]:
    return [dict(item) for item in DEFAULT_PAY_METHODS]


def _merged(stored: Any) -> list[dict[str, Any]]:
    defaults = _defaults()
    if not isinstance(stored, list):
        return defaults
    saved = {
        str(item.get("code") or ""): item
        for item in stored
        if isinstance(item, dict) and item.get("code")
    }
    merged: list[dict[str, Any]] = []
    for base in defaults:
        item = dict(base)
        override = saved.get(base["code"])
        if override:
            item["name"] = str(override.get("name") or item["name"])
            item["enabled"] = bool(override.get("enabled", item["enabled"]))
            item["sort_order"] = int(override.get("sort_order", item["sort_order"]))
            item["icon"] = str(override.get("icon") or "")[:512]
            item["description"] = str(override.get("description") or item["description"])[:255]
            scenes = override.get("scenes")
            if isinstance(scenes, list):
                item["scenes"] = [str(scene) for scene in scenes if scene in {"order", "recharge"}]
        merged.append(item)
    merged.sort(key=lambda item: (int(item.get("sort_order") or 0), item["code"]))
    return merged


async def get_pay_methods(*, scene: str = "", enabled_only: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
        stored: Any = None
        if row and row.config_value:
            try:
                stored = json.loads(row.config_value)
            except (TypeError, ValueError) as exc:
                get_logger("mall.config").warning(
                    "config parse failed key=%s: %s", CONFIG_KEY, exc
                )
    methods = _merged(stored)
    result = []
    for item in methods:
        if scene and scene not in item.get("scenes", []):
            continue
        if enabled_only and not item.get("enabled", False):
            continue
        result.append(item)
    return result


async def save_pay_methods(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    raw = payload.get("methods") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        raise DomainError("VALIDATION_ERROR", "methods 必须为数组", 422)
    known = {item["code"] for item in DEFAULT_PAY_METHODS}
    current = {item["code"]: item for item in await get_pay_methods()}
    for entry in raw:
        if not isinstance(entry, dict) or entry.get("code") not in known:
            raise DomainError("VALIDATION_ERROR", "包含不支持的支付方式", 422)
        item = current[entry["code"]]
        item["enabled"] = bool(entry.get("enabled", item["enabled"]))
        if "name" in entry:
            name = str(entry.get("name") or "").strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "支付方式名称不能为空", 422)
            item["name"] = name[:64]
        if "sort_order" in entry:
            item["sort_order"] = int(entry.get("sort_order", item["sort_order"]))
        if "icon" in entry:
            item["icon"] = str(entry.get("icon") or "")[:512]
        if "description" in entry:
            item["description"] = str(entry.get("description") or "")[:255]
        if "scenes" in entry:
            scenes = entry.get("scenes")
            if not isinstance(scenes, list):
                raise DomainError("VALIDATION_ERROR", "scenes 必须为数组", 422)
            item["scenes"] = [str(s) for s in scenes if s in {"order", "recharge"}]
    methods = sorted(current.values(), key=lambda x: (int(x.get("sort_order") or 0), x["code"]))
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            value = json.dumps(methods, ensure_ascii=False)
            if row is None:
                row = SystemConfig(
                    config_key=CONFIG_KEY,
                    config_value=value,
                    value_type="json",
                    category="mall",
                    description="商城支付方式配置",
                )
                db.add(row)
            else:
                row.config_value = value
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
    return methods


async def assert_method_enabled(method: str, scene: str = "order") -> None:
    methods = await get_pay_methods(scene=scene, enabled_only=True)
    if method not in {item["code"] for item in methods}:
        raise DomainError(
            "MALL_PAYMENT_METHOD_DISABLED",
            f"支付方式 {method} 未启用或不适用于当前场景",
            409,
        )


__all__ = [
    "CONFIG_KEY",
    "DEFAULT_PAY_METHODS",
    "assert_method_enabled",
    "get_pay_methods",
    "save_pay_methods",
]
