"""YAML 提示词加载。

模板变量使用 ``{{name}}`` 双花括号，避免 JSON 示例里的单花括号被 ``str.format``
误解析。模板内容放 ``backend/app/prompts/``，与代码解耦，便于评审和版本管理。
"""

from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable

import yaml

PROMPT_DIR = Path(__file__).resolve().parent.parent / "prompts"
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}")

# 加载钩子（W5-1 Prompt 版本契约）：由 platform.agent.prompt_registry 注入，
# shared 层不得反向依赖 platform，故用注册回调反转依赖方向。
_LoadHook = Callable[[str, str], None]
_LOAD_HOOKS: list[_LoadHook] = []


def add_load_hook(hook: _LoadHook) -> None:
    """注册提示词加载完成后的回调（path_key, version）。"""
    _LOAD_HOOKS.append(hook)


def _notify_hooks(path: Path) -> None:
    if not _LOAD_HOOKS or not path.is_relative_to(PROMPT_DIR):
        return
    path_key = path.relative_to(PROMPT_DIR).with_suffix("").as_posix()
    try:
        version = str((yaml.safe_load(path.read_text(encoding="utf-8")) or {}).get("version", "") or "")
    except Exception:  # noqa: BLE001 - 钩子失败不回退加载
        version = ""
    for hook in list(_LOAD_HOOKS):
        hook(path_key, version)


@lru_cache(maxsize=32)
def load_prompt(name: str) -> dict[str, str]:
    path = PROMPT_DIR / f"{name}.yaml"
    if not path.is_file() and "/" not in name:
        legacy_names = {
            "sales_actor": "sales/actor",
            "sales_intent": "sales/intent",
            "sales_strategy": "sales/strategy",
            "service_answer": "service/answer",
            "service_answer_stream": "service/answer_stream",
            "service_intent": "service/intent",
            "compliance_review": "platform/compliance_review",
            "eval_judge": "platform/eval_judge",
        }
        path = PROMPT_DIR / f"{legacy_names.get(name, name)}.yaml"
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
