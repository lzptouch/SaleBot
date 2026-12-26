"""购物场景图像分析 Agent（经 SaleBot LLMGateway 调用视觉模型）。

提供：购物场景结构化字段别名归一、JSON 截断修复、max_tokens 递减退避、
用户补充说明合并、请求级 deadline 感知（剩余预算不足时快速失败）。
"""

from __future__ import annotations

import asyncio
import json
import random
import time
from typing import Any

from app.modules.vision.pipeline import monitor
from app.modules.vision.pipeline.agents.common import (
    normalize_brief_result,
    try_parse_json,
    validate_brief_result,
)
from app.modules.vision.pipeline.exceptions import ExtractionError
from app.shared.config import settings
from app.shared.deadline import remaining_budget
from app.shared.llm import get_gateway
from app.shared.logger import get_logger
from app.shared.metrics import inc, observe
from app.shared.prompts import load_image_prompt

logger = get_logger(__name__)

_PREFILL_KEYS = ("user_text", "product_name", "order_no", "sku", "amount", "currency", "tracking_no", "issue_type")


def _merge_prefill(parsed: dict[str, Any], prefilled: dict[str, Any]) -> dict[str, Any]:
    out = dict(parsed)
    for key, value in (prefilled or {}).items():
        if key in _PREFILL_KEYS and value is not None and value != "":
            out[key] = value
    return out


def _build_messages(data_urls: list[str], prefilled: dict[str, Any]) -> list[dict[str, Any]]:
    prompt = load_image_prompt(settings.image.prompt_extractor)
    active = {k: v for k, v in (prefilled or {}).items() if k in _PREFILL_KEYS and v is not None and v != ""}
    if active:
        prompt += f"\n\n调用方已提供以下业务字段（请优先采用并保持一致）：\n{json.dumps(active, ensure_ascii=False)}"
    content: list[dict[str, Any]] = [{"type": "image_url", "image_url": {"url": u}} for u in data_urls if u]
    content.append({"type": "text", "text": prompt})
    return [{"role": "user", "content": content}]


class TradeExtractAgent:
    """无状态提取 Agent：max_tokens 重试递减在调用内局部计算，天然并发安全。"""

    async def extract(
        self,
        data_urls: list[str],
        *,
        prefilled: dict[str, Any] | None = None,
        deadline_ts: float | None = None,
        request_key: str = "",
    ) -> dict[str, Any]:
        if not data_urls:
            raise ExtractionError("提取输入无图片")
        if settings.image.fail_cooldown_sec > 0 and request_key:
            from app.modules.vision.pipeline import cache


            if await cache.is_in_cooldown("extract", request_key):
                raise ExtractionError(f"提取冷却期内快速失败: {request_key}")

        cfg = settings.image
        messages = _build_messages(data_urls, prefilled or {})
        max_tokens = cfg.extract_max_tokens
        last_exc: Exception | None = None

        for attempt in range(1, max(1, cfg.extract_retry_times) + 1):
            if remaining_budget(deadline_ts) < cfg.call_min_budget_sec:
                last_exc = ExtractionError("提取剩余预算不足，快速失败", 504)
                break
            timeout = min(cfg.extract_call_timeout_sec, max(cfg.call_min_budget_sec, remaining_budget(deadline_ts)))
            start = time.perf_counter()
            try:
                result = await get_gateway().chat(
                    scene="image_extract",
                    messages=messages,
                    temperature=cfg.extract_temperature,
                    max_tokens=max_tokens,
                    json_mode=True,
                    timeout=timeout,
                )
                elapsed = time.perf_counter() - start
                observe(monitor.MODEL_SECONDS, elapsed, {"scene": "extract"})
                inc(monitor.MODEL_CALLS_TOTAL, {"scene": "extract", "status": "ok"})
                parsed = normalize_brief_result(_merge_prefill(try_parse_json(result.text), prefilled or {}))
                checked = validate_brief_result(parsed)
                if not checked.get("is_valid", True):
                    # 与源系统一致：记录软校验 issues（如 A股人民币不在美/港/欧枚举内），不阻断结果
                    logger.info("提取软校验提示（不阻断）: %s", checked.get("issues"))
                checked["model_name"] = result.model
                checked["elapsed_ms"] = int(elapsed * 1000)
                checked["retry_count"] = attempt - 1
                return checked
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                observe(monitor.MODEL_SECONDS, time.perf_counter() - start, {"scene": "extract"})
                inc(monitor.MODEL_CALLS_TOTAL, {"scene": "extract", "status": "error"})
                logger.warning("提取第 %s/%s 次失败（max_tokens=%s）: %s", attempt, cfg.extract_retry_times, max_tokens, exc)
                max_tokens = max(cfg.extract_max_tokens_floor, int(max_tokens * 0.8))
                if attempt < cfg.extract_retry_times:
                    wait = cfg.extract_retry_backoff_sec * attempt
                    await asyncio.sleep(wait + random.uniform(0, wait * cfg.extract_retry_jitter))

        if request_key:
            from app.modules.vision.pipeline import cache


            await cache.mark_cooldown("extract", request_key)
        monitor.error_store.record(stage="extract", message=str(last_exc), level="ERROR")
        raise ExtractionError(f"购物图像分析失败: {last_exc}", 504 if "预算" in str(last_exc) else 503)


extract_agent = TradeExtractAgent()
