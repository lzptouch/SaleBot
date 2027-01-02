"""微信相关测试配置的保存/恢复夹具（只改测试指定的键）。"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any, AsyncIterator

from app.modules.mall import settings as mall_settings


@asynccontextmanager
async def wechat_settings(
    *,
    wechat: dict[str, Any] | None = None,
    features: dict[str, Any] | None = None,
) -> AsyncIterator[None]:
    groups = [("wechat", wechat or {}), ("features", features or {})]
    originals: dict[str, Any] = {}
    for group, overrides in groups:
        for key in overrides:
            originals[key] = await mall_settings.get_setting(key)
        if overrides:
            # 不传 actor，避免测试配置写入产生 audit.forward 事件挤压 outbox 原语测试。
            await mall_settings.save_group_settings(group, overrides)
    try:
        yield
    finally:
        for group, overrides in groups:
            if overrides:
                await mall_settings.save_group_settings(
                    group,
                    {key: originals[key] for key in overrides},
                )


__all__ = ["wechat_settings"]
