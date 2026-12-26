"""VL 客户端：图片理解（T-503）。

改造前全仓 **没有**任何视觉模型接入（``qwen_vl`` / ``vision_llm`` 等 0 命中，
只存在于早期设计稿的伪代码）；前端协议里虽有
``ContentAttachment``（``kind: 'image_ref' | ...``），但**只是消息字段** ——
无上传、无解析、无送模型。

本模块提供 Qwen-VL（**OpenAI 兼容多模态接口**）的最小客户端：

* 图片以 ``data:image/*;base64,...`` 或 URL 形式进入 chat messages；
* 输出**结构化描述**（可选 JSON schema 约束）；
* 走**独立并发闸门**（``salehelper_vision_*``）—— 视觉模型更贵更慢，
  不能与文本 LLM 抢槽位（T-505）。

配置（均可用环境变量覆盖）：
``VISION_API_BASE`` / ``VISION_MODEL`` / ``VISION_API_KEY`` /
``VISION_MAX_CONCURRENCY`` / ``VISION_TIMEOUT_SECONDS``。
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from app.shared.bulkhead import Bulkhead, BulkheadRejected
from app.shared.config import config
from app.shared.logger import get_logger
from app.shared.monitoring import VISION_INFLIGHT, VISION_REJECTED

logger = get_logger(__name__)



@dataclass
class VisionResult:
    """一次图片理解的结果。"""

    text: str = ""
    #: 结构化解析结果（调用方给了 schema 时）
    parsed: Optional[Dict[str, Any]] = None
    #: 耗时（毫秒）
    latency_ms: float = 0.0
    #: 失败原因（空 = 成功）
    error: str = ""
    rejected: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return {
            "text": self.text,
            "parsed": self.parsed,
            "latency_ms": round(self.latency_ms, 1),
            "error": self.error,
            "rejected": self.rejected,
        }


def _guess_content_type(source: str) -> str:
    lowered = source.lower()
    for suffix, mime in (
        (".png", "image/png"),
        (".jpg", "image/jpeg"),
        (".jpeg", "image/jpeg"),
        (".webp", "image/webp"),
        (".gif", "image/gif"),
    ):
        if lowered.endswith(suffix):
            return mime
    return "image/png"


class VisionClient:
    """Qwen-VL（OpenAI 兼容多模态）客户端。"""

    def __init__(
        self,
        *,
        api_base: Optional[str] = None,
        model: Optional[str] = None,
        api_key: Optional[str] = None,
        timeout: Optional[float] = None,
        bulkhead: Optional[Bulkhead] = None,
        http_client: Any = None,
    ) -> None:
        self.api_base = (
            api_base or getattr(config, "VISION_API_BASE", "") or ""
        ).rstrip("/")
        self.model = model or getattr(config, "VISION_MODEL", "") or "qwen3-vl-plus"
        self.api_key = api_key or getattr(config, "VISION_API_KEY", None)
        self.timeout = float(
            timeout
            if timeout is not None
            else getattr(config, "VISION_TIMEOUT_SECONDS", 60) or 60
        )
        self._http = http_client
        self._bulkhead = bulkhead or Bulkhead(
            limit=int(getattr(config, "VISION_MAX_CONCURRENCY", 4) or 4),
            name="vision",
            acquire_timeout=float(
                getattr(config, "VISION_ACQUIRE_TIMEOUT_SECONDS", 10) or 10
            ),
            inflight_gauge=VISION_INFLIGHT,
            rejected_counter=VISION_REJECTED,
        )

    # ------------------------------------------------------------------ 内部

    def _client(self):
        if self._http is None:
            import httpx

            self._http = httpx.AsyncClient(timeout=self.timeout)
        return self._http

    def build_messages(
        self, prompt: str, image_url: str, schema: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """构造 OpenAI 兼容的多模态 messages。"""
        content: List[Dict[str, Any]] = [
            {"type": "image_url", "image_url": {"url": image_url}},
            {"type": "text", "text": prompt},
        ]
        return [{"role": "user", "content": content}]

    def build_payload(
        self, prompt: str, image_url: str, schema: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """构造请求体。

        结构化输出只用 ``response_format={"type":"json_object"}``：DeepSeek 等厂商
        不支持 ``json_schema``，而本模块是直连（不经 LangChain，也不再有本地代理）。
        schema 以文本形式写进 prompt，由调用方的解析器兜底校验。
        """
        if schema:
            prompt = (
                f"{prompt}\n\nReturn ONLY a single JSON object that conforms to this "
                f"JSON Schema (no markdown, no commentary):\n"
                f"{json.dumps(schema, ensure_ascii=False)}"
            )
        payload: Dict[str, Any] = {
            "model": self.model,
            "messages": self.build_messages(prompt, image_url, schema),
            "temperature": 0.1,
        }
        if schema:
            payload["response_format"] = {"type": "json_object"}
        return payload

    # ------------------------------------------------------------------ 调用

    async def describe(
        self,
        image_url: str,
        prompt: str = "请详细描述这张图片的内容。",
        schema: Optional[Dict[str, Any]] = None,
    ) -> VisionResult:
        """理解一张图片。

        并发超限时**快速拒绝**（不堆积），返回 ``rejected=True``。
        """
        started = time.perf_counter()
        try:
            async with self._bulkhead.slot():
                # 闸门水位显式埋点（T-505）：指标对象直接传给 Bulkhead 时，
                # 静态校验脚本无法确认"这个指标真的会被写"。
                VISION_INFLIGHT.labels(name="vision").set(self._bulkhead.stats()["in_flight"])
                if getattr(config, "VISION_USE_GATEWAY", True) and self._http is None:
                    from app.shared.llm import get_gateway, parse_json

                    result = await get_gateway().chat_vision(
                        messages=self.build_messages(prompt, image_url, schema),
                        scene="vision_ocr",
                        temperature=0.1,
                        max_tokens=2048,
                        json_mode=bool(schema),
                        model=self.model,
                        timeout=self.timeout,
                    )
                    text = result.text
                    parsed = None
                    if text.strip().startswith("{"):
                        try:
                            parsed = parse_json(text)
                        except Exception:
                            parsed = None
                    return VisionResult(text=text, parsed=parsed, latency_ms=(time.perf_counter() - started) * 1000)
                payload = self.build_payload(prompt, image_url, schema)
                headers = {"Content-Type": "application/json"}
                if self.api_key:
                    headers["Authorization"] = f"Bearer {self.api_key}"
                response = await self._client().post(
                    f"{self.api_base}/chat/completions", json=payload, headers=headers
                )
                response.raise_for_status()
                data = response.json()
        except BulkheadRejected as exc:
            logger.warning("[Vision] 并发闸门拒绝: %s", exc)
            VISION_REJECTED.labels(name="vision").inc()
            return VisionResult(error=str(exc), rejected=True)
        except Exception as exc:  # noqa: BLE001 - 视觉失败不应打断主流程
            logger.warning("[Vision] 图片理解失败: %s", exc)
            return VisionResult(error=str(exc)[:200])
        finally:
            VISION_INFLIGHT.labels(name="vision").set(self._bulkhead.stats()["in_flight"])

        text, parsed = _parse_response(data)
        return VisionResult(
            text=text,
            parsed=parsed,
            latency_ms=(time.perf_counter() - started) * 1000,
        )

    def stats(self) -> Dict[str, Any]:
        return self._bulkhead.stats()


def _parse_response(data: Any) -> tuple[str, Optional[Dict[str, Any]]]:
    """解析 OpenAI 兼容响应，返回 (文本, 结构化结果)。"""
    try:
        choice = (data.get("choices") or [])[0]
        content = (choice.get("message") or {}).get("content") or ""
    except Exception:  # noqa: BLE001 - 响应形状异常时返回空
        return "", None
    if isinstance(content, list):
        content = "".join(
            part.get("text", "") for part in content if isinstance(part, dict)
        )
    parsed: Optional[Dict[str, Any]] = None
    text = str(content)
    if text.strip().startswith("{"):
        try:
            parsed = json.loads(text)
        except (TypeError, ValueError):
            parsed = None
    return text, parsed


#: 进程级实例
_client: Optional[VisionClient] = None


def get_vision_client() -> VisionClient:
    global _client
    if _client is None:
        _client = VisionClient()
    return _client


