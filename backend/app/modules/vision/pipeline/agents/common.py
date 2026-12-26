"""agents 包内公共纯函数模块（无状态）：购物场景分析结果的解析与归一化。"""

from __future__ import annotations

import json
import re
from typing import Any

from app.modules.vision.pipeline.fields import FIELD_ALIASES, OUTPUT_FIELDS
from app.schemas.image import SCENE_TYPES, URGENCY_LEVELS

# ---------------------------------------------------------------------------
# 推理模型输出清洗（MiniMax M3 等把思维链内联进 content 的兼容层）
# ---------------------------------------------------------------------------

_REASONING_CLOSED_RE = re.compile(r"(?s)<think>.*?</think>")
_REASONING_OPEN_RE = re.compile(r"(?s)<think>.*$")


def strip_reasoning(text: str) -> str:
    """剥离内联在 content 中的 ``<think>…</think>`` 思维链。

    MiniMax-M3 等模型会把推理过程内联进 ``content``（而非独立的
    ``reasoning_content``），形如 ``<think>…</think>\\n\\n{json}``：
    - 思维链内可能含花括号/引号，会污染 ``try_parse_json`` 的 ``\\{.*`` 起截；
    - ``finish_reason=length`` 截断时思维链可能**未闭合**（只有 ``<think>`` 没有
      ``</think>``），需把其后的全部内容一并剔除，否则会从推理文本里错截 JSON。
    """
    if "<think>" not in text:
        return text
    cleaned = _REASONING_CLOSED_RE.sub("", text)
    cleaned = _REASONING_OPEN_RE.sub("", cleaned)
    return cleaned.strip()


# ---------------------------------------------------------------------------
# 购物场景分析结果解析
# ---------------------------------------------------------------------------

def try_parse_json(text: str):
    """尝试解析 JSON，含截断修复：补全缺失的结尾 } 或 ] 后重试。"""
    text = strip_reasoning(text).strip()
    if not text:
        raise ValueError("JSON解析失败: 空内容")
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        _json_failed = True  # 落入下方正则提取
    for pattern in (r'\{.*', r'\[.*'):
        m = re.search(pattern, text, re.DOTALL)
        if not m:
            continue
        candidate = m.group()
        try:
            return json.loads(candidate)
        except json.JSONDecodeError as _err:
                import logging
                logging.getLogger("salebot").debug("suppressed %s: %s", type(_err).__name__, _err)
        closer = '}' if candidate.startswith('{') else ']'
        for suffix in (closer, closer * 3):
            try:
                return json.loads(candidate + suffix)
            except json.JSONDecodeError:
                continue
        last_complete = re.search(
            r'"[^"]*"\s*:\s*("[^"]*"|\d+\.?\d*|true|false|null)\s*$',
            candidate
        )
        if last_complete:
            truncated = candidate[:last_complete.end()] + closer
            try:
                return json.loads(truncated)
            except json.JSONDecodeError:
                continue
    raise ValueError(f"JSON解析失败: {text[:200]}")


def normalize_brief_result(raw: dict) -> dict:
    """规范化购物场景分析结果：确保契约字段齐全，缺失填 null / 默认值。"""
    if raw.get("error"):
        raise ValueError(f"分析结果含 error: {raw['error']}")

    normalized: dict[str, Any] = {}
    for canonical in OUTPUT_FIELDS:
        value = raw.get(canonical)
        if value is None:
            for alias in FIELD_ALIASES.get(canonical, ()):
                if raw.get(alias) is not None:
                    value = raw[alias]
                    break
        normalized[canonical] = value

    if normalized["scene_type"] not in SCENE_TYPES:
        normalized["scene_type"] = "other"
    if normalized["urgency"] not in URGENCY_LEVELS:
        normalized["urgency"] = "normal"
    if normalized["currency"] in (None, "", "CNY", "RMB", "元"):
        normalized["currency"] = "人民币" if normalized["amount"] is not None else normalized["currency"]
    if not isinstance(normalized["reply_points"], list):
        normalized["reply_points"] = [str(normalized["reply_points"])] if normalized["reply_points"] else []
    else:
        normalized["reply_points"] = [str(x) for x in normalized["reply_points"] if x][:5]
    normalized["description"] = str(normalized["description"] or "")[:500]
    normalized["ocr_text"] = str(normalized["ocr_text"] or "")[:2000]
    return {k: normalized.get(k) for k in OUTPUT_FIELDS}


def validate_brief_result(result):
    """软校验：字段完整性与金额格式，不阻断主流程。"""
    if result.get("error"):
        return result
    issues: list[str] = []
    if result.get("scene_type") not in SCENE_TYPES:
        issues.append(f"scene_type 值非法: {result.get('scene_type')}")
    if result.get("amount") is not None and not isinstance(result.get("amount"), (int, float)):
        try:
            result["amount"] = float(str(result["amount"]).replace(",", ""))
        except (TypeError, ValueError):
            issues.append(f"amount 非数值: {result.get('amount')}")
            result["amount"] = None
    if not result.get("description") and not result.get("ocr_text"):
        issues.append("description 与 ocr_text 均为空")
    result["is_valid"] = len(issues) == 0
    result["issues"] = issues
    return result
