"""Prompt 版本注册表（W5-1）。

运行时由 ``shared.prompts`` 加载钩子登记；管理端经 :func:`list_prompts` 获取
全量清单（含未版本化模板）。注册表以「文件路径键」为唯一键（如 ``sales/actor``），
重复加载覆盖旧记录——同一进程内版本单调。
"""

from __future__ import annotations

from typing import Any

import yaml

from app.schemas.common.prompt_ref import PromptRef, validate_version
from app.shared.prompts import PROMPT_DIR

_REGISTRY: dict[str, PromptRef] = {}


def register(ref: PromptRef) -> None:
    _REGISTRY[ref.full_key] = ref


def register_from_file(path_key: str, version: str = "") -> PromptRef:
    """按文件路径键登记；带版本时校验格式。供 ``shared.prompts`` 加载钩子调用。"""
    domain, _, name = path_key.partition("/")
    ref = PromptRef(domain=domain, name=name, version=validate_version(version) if version else "", versioned=bool(version))
    register(ref)
    return ref


def get(path_key: str) -> PromptRef | None:
    return _REGISTRY.get(path_key)


def registered_count() -> dict[str, int]:
    total = len(_REGISTRY)
    return {"total": total, "versioned": sum(1 for r in _REGISTRY.values() if r.versioned)}


def list_prompts() -> dict[str, Any]:
    """管理端全量清单：注册表 + 磁盘扫描补漏（未被加载过的模板也列出）。"""
    for path in sorted(PROMPT_DIR.rglob("*.yaml")):
        path_key = path.relative_to(PROMPT_DIR).with_suffix("").as_posix()
        if path_key in _REGISTRY:
            continue
        try:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        except Exception:  # noqa: BLE001 - 清单页不阻断于单文件解析失败
            data = {}
        version = str(data.get("version", "") or "")
        try:
            register_from_file(path_key, version)
        except ValueError:
            register(PromptRef(domain=path_key.partition("/")[0], name=path_key.partition("/")[2], version="", versioned=False))
    items = [r.to_dict() for r in sorted(_REGISTRY.values(), key=lambda x: x.full_key)]
    return {"prompts": items, **registered_count()}


def clear_registry() -> None:
    """测试专用：清空注册表。"""
    _REGISTRY.clear()


# 加载钩子接线：提示词每次加载即登记版本（shared→platform 依赖反转，见 shared.prompts）
from app.shared import prompts as _prompts  # noqa: E402

_prompts.add_load_hook(lambda path_key, version: register_from_file(path_key, version))
HOOK_ATTACHED = True
