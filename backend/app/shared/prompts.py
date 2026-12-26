"""YAML 提示词加载。

模板变量使用 ``{{name}}`` 双花括号，避免 JSON 示例里的单花括号被 ``str.format``
误解析。模板内容放 ``backend/app/prompts/``，与代码解耦，便于评审和版本管理。
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import yaml

from app.shared.context import prompt_ref_var

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")

# 加载钩子（W5-1 Prompt 版本契约）：由 platform.agent.prompt_registry 注入，
# shared 层不得反向依赖 platform，故用注册回调反转依赖方向。
_LoadHook = Callable[[str, str], None]
_LOAD_HOOKS: list[_LoadHook] = []
# W1-1：path_key → 声明的版本（_notify_hooks 顺手登记，供 prompt_scope 绑定调用上下文）
_VERSIONS: dict[str, str] = {}


def add_load_hook(hook: _LoadHook) -> None:
    """注册提示词加载完成后的回调（path_key, version）。"""
    _LOAD_HOOKS.append(hook)


def _notify_hooks(path: Path) -> None:
    if not path.is_relative_to(PROMPT_DIR):
        return
    path_key = path.relative_to(PROMPT_DIR).with_suffix("").as_posix()
    try:
        version = str((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("version", "") or "")
    except Exception:  # noqa: BLE001 - 钩子失败不回退加载
        version = ""
    if version:
        _VERSIONS[path_key] = version
    for hook in list(_LOAD_HOOKS):
        hook(path_key, version)


_LEGACY_NAMES = {
    "sales_actor": "sales/actor",
    "sales_intent": "sales/intent",
    "sales_strategy": "sales/strategy",
    "service_answer": "service/answer",
    "service_answer_stream": "service/answer_stream",
    "service_intent": "service/intent",
    "compliance_review": "platform/compliance_review",
    "eval_judge": "platform/eval_judge",
}


def resolve_path_key(name: str) -> str:
    """把模板名解析为 path_key（含旧别名映射，与 load_prompt 同一口径）。"""
    if (PROMPT_DIR / f"{name}.yaml").is_file() or "/" in name:
        return name
    return _LEGACY_NAMES.get(name, name)


def current_prompt_ref(name: str) -> str:
    """已加载模板的版本引用（声明原样）；未版本化或未加载返回空串。"""
    return _VERSIONS.get(resolve_path_key(name), "")


@contextmanager
def prompt_scope(name: str):
    """绑定提示词版本到当前调用上下文（W1-1）：网关落库与日志据此归因。"""
    token = prompt_ref_var.set(current_prompt_ref(name))
    try:
        yield
    finally:
        prompt_ref_var.reset(token)


@lru_cache(maxsize=32)
def load_prompt(name: str) -> dict[str, str]:
    path_key = resolve_path_key(name)
    path = PROMPT_DIR / f"{path_key}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"缺少提示词模板: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    _notify_hooks(path)
    return {"system": str(data["system_prompt"]), "user": str(data.get("user_prompt", "{{input}}"))}


def render_template(text: str, variables: dict[str, Any]) -> str:
    return _PLACEHOLDER.sub(lambda match: str(variables.get(match.group(1), "")), text)


@lru_cache(maxsize=8)
def load_image_prompt(name: str) -> str:
    """加载图像识别提示词（image/classifier_v1、image/extractor_v4）。

    源 YAML 使用 ``prompt`` 单键，与对话提示词的 ``system_prompt`` 契约不同；
    独立加载避免影响现有 ``load_prompt``。
    """
    path = PROMPT_DIR / f"{name}.yaml"
    if not path.is_file():
        raise FileNotFoundError(f"缺少图像提示词模板: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("prompt"):
        raise ValueError(f"图像提示词 YAML 缺少 prompt 字段: {path}")
    _notify_hooks(path)
    return str(data["prompt"]).strip()


def build_messages(name: str, **variables: Any) -> list[dict[str, str]]:
    template = load_prompt(name)
    return [
        {"role": "system", "content": render_template(template["system"], variables)},
        {"role": "user", "content": render_template(template["user"], variables)},
    ]
