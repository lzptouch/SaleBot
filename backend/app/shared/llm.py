"""统一 LLM 网关。

设计参考 SaleHelper 的 ``components/llm_gateway``，按 SaleBot 的依赖边界重写：

* 上游用声明式 ``LLM_PROVIDERS``（JSON）描述，支持 OpenAI 兼容、Anthropic
  Messages、Gemini generateContent 三种协议，以及 ``/embeddings`` 向量接口；
* 路由按「场景匹配 → 未熔断 → priority → 成本」排序，支持 provider 级并发与
  RPM 限流，超限时排队等待而非立刻判故障；
* 连续失败达到阈值进入冷却，冷却结束只放行一个探测请求（半开）；
* 流式调用返回真实增量，非流式失败才允许切换 provider，已产出 token 后不再
  静默重试，避免重复文本；
* 每次调用写 Mongo ``llm_usage`` 并更新 Prometheus 指标，供管理端排障。
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import httpx

from app.shared.config import config as config_ns
from app.shared.config import settings
from app.shared.context import account_id_var, prompt_ref_var, trace_id_var
from app.shared.metrics import inc, observe
from app.shared.mongo import collection


def redact_text(text: str) -> str:
    text = re.sub(r"(sk-[A-Za-z0-9]{6})[A-Za-z0-9_-]+", r"\1***", text)
    return re.sub(r"(Bearer\s+)[^\s]+", r"\1***", text)


class ProviderKind(str, Enum):
    OPENAI = "openai"
    ANTHROPIC = "anthropic"
    GEMINI = "gemini"


@dataclass(frozen=True)
class ProviderSpec:
    name: str
    kind: ProviderKind
    base_url: str
    model: str
    api_key: str = ""
    priority: int = 0
    enabled: bool = True
    timeout: float = 60.0
    scenes: tuple[str, ...] = ()
    tier: str = ""
    cost_per_1k_input: float = 0.0
    cost_per_1k_output: float = 0.0
    max_concurrency: int = 0
    rpm: int = 0
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def cost(self) -> float:
        return self.cost_per_1k_input + self.cost_per_1k_output

    def supports_scene(self, scene: str) -> bool:
        return not self.scenes or not scene or scene in {"test", "main"} or scene in self.scenes

    def redacted(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind.value,
            "base_url": self.base_url,
            "model": self.model,
            "priority": self.priority,
            "scenes": list(self.scenes),
            "tier": self.tier,
            "cost": self.cost,
            "has_key": bool(self.api_key),
            "key_preview": f"{self.api_key[:4]}***" if self.api_key else "",
        }


def _provider_from_dict(raw: dict[str, Any]) -> ProviderSpec:
    kind_raw = str(raw.get("kind") or "openai").lower()
    kind = ProviderKind(kind_raw) if kind_raw in {k.value for k in ProviderKind} else ProviderKind.OPENAI
    key = raw.get("api_key") or (os.getenv(str(raw["api_key_env"])) if raw.get("api_key_env") else "")
    scenes = raw.get("scenes") or ()
    if isinstance(scenes, str):
        scenes = tuple(x.strip() for x in scenes.split(",") if x.strip())
    return ProviderSpec(
        name=str(raw.get("name") or f"provider-{raw.get('priority', 0)}"),
        kind=kind,
        base_url=str(raw.get("base_url") or "").rstrip("/"),
        model=str(raw.get("model") or ""),
        api_key=str(key or ""),
        priority=int(raw.get("priority") or 0),
        enabled=bool(raw.get("enabled", True)),
        timeout=float(raw.get("timeout") or 60.0),
        scenes=tuple(scenes),
        tier=str(raw.get("tier") or ""),
        cost_per_1k_input=float(raw.get("cost_per_1k_input") or 0.0),
        cost_per_1k_output=float(raw.get("cost_per_1k_output") or 0.0),
        max_concurrency=int(raw.get("max_concurrency") or 0),
        rpm=int(raw.get("rpm") or 0),
        extra=dict(raw.get("extra") or {}),
    )


def load_providers(raw: str | None = None) -> list[ProviderSpec]:
    payload = settings.llm_providers_raw if raw is None else raw
    specs: list[ProviderSpec] = []
    if payload.strip():
        data = json.loads(payload)
        if isinstance(data, dict):
            data = [data]
        specs = [_provider_from_dict(item) for item in data if isinstance(item, dict)]
    elif settings.llm_base_url:
        specs = [
            ProviderSpec(
                name="default",
                kind=ProviderKind.OPENAI,
                base_url=settings.llm_base_url.rstrip("/"),
                model=settings.llm_model,
                api_key=settings.llm_api_key,
                timeout=60.0,
            )
        ]
    return sorted((s for s in specs if s.enabled and s.base_url and s.model), key=lambda s: (s.priority, s.name))


class LLMError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool = True, provider: str = "", status: int = 0) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.provider = provider
        self.status = status


class LLMUnavailable(LLMError):
    pass


class LLMFormatError(LLMError):
    pass


class LLMRateLimited(LLMError):
    def __init__(self, provider: str, reason: str, wait_s: float) -> None:
        super().__init__(f"provider {provider} 限流: {reason} ({wait_s:.1f}s)", retryable=False, provider=provider)
        self.is_throttle = True
        self.reason = reason
        self.wait_s = wait_s


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    finish_reason: str = ""
    streaming: bool = False


@dataclass
class _Health:
    consecutive_failures: int = 0
    total_failures: int = 0
    total_successes: int = 0
    disabled_until: float = 0.0
    last_error: str = ""
    latencies: deque[float] = field(default_factory=lambda: deque(maxlen=64))

    @property
    def p95(self) -> float:
        if len(self.latencies) < 5:
            return 0.0
        ordered = sorted(self.latencies)
        return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


class _Bucket:
    def __init__(self, concurrency: int, rpm: int) -> None:
        self.semaphore = asyncio.Semaphore(concurrency) if concurrency > 0 else None
        self.hits: deque[float] = deque()
        self.lock = asyncio.Lock()
        self.rpm = rpm


class _Limiter:
    def __init__(self, default_concurrency: int, default_rpm: int) -> None:
        self.default_concurrency = default_concurrency
        self.default_rpm = default_rpm
        self.buckets: dict[str, _Bucket] = {}
        self.rpm = default_rpm

    async def acquire(self, spec: ProviderSpec, timeout: float) -> None:
        concurrency = spec.max_concurrency or self.default_concurrency
        rpm = spec.rpm or self.default_rpm
        if concurrency <= 0 and rpm <= 0:
            return
        bucket = self.buckets.get(spec.name)
        if bucket is None:
            bucket = self.buckets[spec.name] = _Bucket(concurrency, rpm)
        if bucket.rpm > 0:
            deadline = time.monotonic() + timeout
            while True:
                async with bucket.lock:
                    now = time.monotonic()
                    while bucket.hits and bucket.hits[0] <= now - 60:
                        bucket.hits.popleft()
                    if len(bucket.hits) < bucket.rpm:
                        bucket.hits.append(now)
                        break
                    wait = bucket.hits[0] + 60 - now
                if wait > max(0.0, deadline - time.monotonic()):
                    raise LLMRateLimited(spec.name, "rpm", wait)
                await asyncio.sleep(min(wait, max(0.0, deadline - time.monotonic())))
        if bucket.semaphore is not None:
            try:
                await asyncio.wait_for(bucket.semaphore.acquire(), timeout=timeout)
            except TimeoutError as exc:
                raise LLMRateLimited(spec.name, "concurrency", timeout) from exc
            # release 由 release() 显式调用，避免在上下文管理器外丢失配额。

    async def release(self, spec: ProviderSpec) -> None:
        bucket = self.buckets.get(spec.name)
        if bucket and bucket.semaphore is not None:
            bucket.semaphore.release()


class LLMGateway:
    def __init__(self, providers: list[ProviderSpec] | None = None) -> None:
        self.providers = load_providers() if providers is None else providers
        self._health = {p.name: _Health() for p in self.providers}
        self._probing: set[str] = set()
        self._limiter = _Limiter(settings.llm_max_concurrency, settings.llm_rpm)
        self._client: httpx.AsyncClient | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.providers)

    def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(60.0, connect=settings.llm_connect_timeout, pool=10.0),
                limits=httpx.Limits(max_connections=100, max_keepalive_connections=50),
            )
        return self._client

    async def aclose(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    def health(self) -> list[dict[str, Any]]:
        output = []
        for spec in self.providers:
            health = self._health[spec.name]
            output.append({
                **spec.redacted(),
                "available": health.disabled_until <= time.monotonic() and spec.name not in self._probing,
                "disabled_seconds": max(0.0, round(health.disabled_until - time.monotonic(), 1)),
                "consecutive_failures": health.consecutive_failures,
                "total_failures": health.total_failures,
                "total_successes": health.total_successes,
                "last_error": redact_text(health.last_error)[:200],
                "p95_latency_ms": round(health.p95, 1),
                "window_rpm": len(self._limiter.buckets.get(spec.name).hits) if spec.name in self._limiter.buckets else 0,
            })
        return output

    def _ordered(self, scene: str, preferred: str = "") -> list[ProviderSpec]:
        now = time.monotonic()
        candidates = [p for p in self.providers if p.supports_scene(scene)]
        if preferred:
            candidates = [p for p in candidates if p.name == preferred]
        candidates = [p for p in candidates if self._health[p.name].disabled_until <= now and p.name not in self._probing]
        return sorted(candidates, key=lambda p: (p.priority, p.cost if p.cost > 0 else 0.0, p.name))

    def _mark_success(self, spec: ProviderSpec, latency_ms: float) -> None:
        health = self._health[spec.name]
        health.consecutive_failures = 0
        health.total_successes += 1
        health.last_error = ""
        health.latencies.append(latency_ms)
        self._probing.discard(spec.name)
        set_gauge_state(spec, health, False)

    def _mark_failure(self, spec: ProviderSpec, error: BaseException) -> None:
        health = self._health[spec.name]
        health.consecutive_failures += 1
        health.total_failures += 1
        health.last_error = str(error)[:500]
        self._probing.discard(spec.name)
        if health.consecutive_failures >= settings.llm_circuit_threshold:
            health.disabled_until = time.monotonic() + settings.llm_circuit_cooldown
            set_gauge_state(spec, health, True)

    async def _acquire(self, spec: ProviderSpec) -> None:
        now = time.monotonic()
        health = self._health[spec.name]
        if health.disabled_until <= now and health.consecutive_failures >= settings.llm_circuit_threshold:
            if spec.name in self._probing:
                raise LLMRateLimited(spec.name, "half-open-probe", 1.0)
            self._probing.add(spec.name)
        try:
            await self._limiter.acquire(spec, spec.timeout)
        except BaseException:
            # 半开探测若因限流/超时未真正发出请求，必须清理标记，避免该 provider 被永久跳过
            self._probing.discard(spec.name)
            raise

    async def _release(self, spec: ProviderSpec) -> None:
        await self._limiter.release(spec)

    @staticmethod
    def _extra_body(spec: ProviderSpec) -> dict[str, Any]:
        extra = dict(spec.extra)
        nested = extra.pop("extra_body", None)
        if isinstance(nested, dict):
            extra.update(nested)
        return extra

    async def _call(self, spec: ProviderSpec, messages: list[dict[str, Any]], *, temperature: float, max_tokens: int, json_mode: bool, model: str, timeout: float) -> LLMResult:
        headers: dict[str, str] = {"Content-Type": "application/json"}
        body: dict[str, Any] = {"model": model, "max_tokens": max_tokens, **self._extra_body(spec)}
        if spec.kind == ProviderKind.OPENAI:
            body.update({"messages": messages, "temperature": temperature})
            if json_mode:
                body["response_format"] = {"type": "json_object"}
            if spec.api_key:
                headers["Authorization"] = f"Bearer {spec.api_key}"
            url = f"{spec.base_url}/chat/completions"
        elif spec.kind == ProviderKind.ANTHROPIC:
            system = "\n".join(m["content"] for m in messages if m["role"] == "system")
            turns = [m for m in messages if m["role"] != "system"]
            body.update({"messages": turns, "temperature": temperature, "stream": False})
            if system:
                body["system"] = system
            headers.update({"x-api-key": spec.api_key, "anthropic-version": "2023-06-01"})
            url = f"{spec.base_url}/v1/messages"
        else:
            system = "\n".join(m["content"] for m in messages if m["role"] == "system")
            turns = [m for m in messages if m["role"] != "system"]
            body = {
                **spec.extra,
                "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in turns],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            if json_mode:
                body["generationConfig"]["responseMimeType"] = "application/json"
            url = f"{spec.base_url}/v1beta/models/{model}:generateContent"
            if spec.api_key:
                url += f"?key={spec.api_key}"
        started = time.perf_counter()
        response = await self._http().post(url, headers=headers, json=body, timeout=timeout)
        latency = (time.perf_counter() - started) * 1000
        if response.status_code >= 400:
            raise LLMError(f"HTTP {response.status_code}: {response.text[:200]}", retryable=response.status_code in {408, 409, 425, 429} or response.status_code >= 500, provider=spec.name, status=response.status_code)
        data = response.json()
        if spec.kind == ProviderKind.OPENAI:
            choice = data["choices"][0]
            text = choice.get("message", {}).get("content", "")
            finish = choice.get("finish_reason", "")
            usage = data.get("usage") or {}
            input_tokens, output_tokens = int(usage.get("prompt_tokens", 0)), int(usage.get("completion_tokens", 0))
        elif spec.kind == ProviderKind.ANTHROPIC:
            text = "".join(block.get("text", "") for block in data.get("content", []) if block.get("type") == "text")
            finish = data.get("stop_reason", "")
            usage = data.get("usage") or {}
            input_tokens, output_tokens = int(usage.get("input_tokens", 0)), int(usage.get("output_tokens", 0))
        else:
            candidate = (data.get("candidates") or [{}])[0]
            parts = (candidate.get("content") or {}).get("parts") or []
            text = "".join(part.get("text", "") for part in parts)
            finish = candidate.get("finishReason", "")
            usage = data.get("usageMetadata") or {}
            input_tokens = int(usage.get("promptTokenCount", 0))
            output_tokens = int(usage.get("candidatesTokenCount", 0))
        return LLMResult(text, spec.name, model, input_tokens, output_tokens, latency, finish)

    async def _stream_one(self, spec: ProviderSpec, messages: list[dict[str, str]], *, temperature: float, max_tokens: int, model: str, timeout: float, on_delta: Callable[[str], Awaitable[None]]) -> LLMResult:
        headers: dict[str, str] = {"Content-Type": "application/json", "Accept": "text/event-stream"}
        body: dict[str, Any] = {"model": model, "max_tokens": max_tokens, "temperature": temperature, "stream": True, **self._extra_body(spec)}
        if spec.kind == ProviderKind.OPENAI:
            body["messages"] = messages
            body["stream_options"] = {"include_usage": True}
            if spec.api_key:
                headers["Authorization"] = f"Bearer {spec.api_key}"
            url = f"{spec.base_url}/chat/completions"
        elif spec.kind == ProviderKind.ANTHROPIC:
            system = "\n".join(m["content"] for m in messages if m["role"] == "system")
            turns = [m for m in messages if m["role"] != "system"]
            body.update({"messages": turns, "system": system})
            headers.update({"x-api-key": spec.api_key, "anthropic-version": "2023-06-01"})
            url = f"{spec.base_url}/v1/messages"
        else:
            system = "\n".join(m["content"] for m in messages if m["role"] == "system")
            turns = [m for m in messages if m["role"] != "system"]
            body = {
                "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in turns],
                "generationConfig": {"temperature": temperature, "maxOutputTokens": max_tokens},
            }
            if system:
                body["systemInstruction"] = {"parts": [{"text": system}]}
            url = f"{spec.base_url}/v1beta/models/{model}:streamGenerateContent?alt=sse"
            if spec.api_key:
                url += f"&key={spec.api_key}"
        started = time.perf_counter()
        chunks: list[str] = []
        input_tokens = output_tokens = 0
        finish = ""
        async with self._http().stream("POST", url, headers=headers, json=body, timeout=timeout) as response:
            if response.status_code >= 400:
                detail = (await response.aread()).decode(errors="replace")[:200]
                raise LLMError(f"HTTP {response.status_code}: {detail}", retryable=response.status_code in {408, 409, 425, 429} or response.status_code >= 500, provider=spec.name, status=response.status_code)
            async for raw_line in response.aiter_lines():
                line = raw_line.strip()
                if not line or line.startswith(":") or not line.startswith("data:"):
                    continue
                payload = line[5:].strip()
                if payload == "[DONE]":
                    break
                try:
                    data = json.loads(payload)
                except json.JSONDecodeError:
                    continue
                delta = ""
                if spec.kind == ProviderKind.OPENAI:
                    choice = (data.get("choices") or [{}])[0]
                    delta = (choice.get("delta") or {}).get("content") or ""
                    finish = choice.get("finish_reason") or finish
                    usage = data.get("usage")
                    if usage:
                        input_tokens = int(usage.get("prompt_tokens", 0))
                        output_tokens = int(usage.get("completion_tokens", 0))
                elif spec.kind == ProviderKind.ANTHROPIC:
                    event_type = data.get("type")
                    if event_type == "content_block_delta":
                        delta = (data.get("delta") or {}).get("text", "")
                    elif event_type == "message_start":
                        input_tokens = int(((data.get("message") or {}).get("usage") or {}).get("input_tokens", 0))
                    elif event_type == "message_delta":
                        output_tokens = int((data.get("usage") or {}).get("output_tokens", output_tokens))
                        finish = (data.get("delta") or {}).get("stop_reason") or finish
                else:
                    candidate = (data.get("candidates") or [{}])[0]
                    parts = (candidate.get("content") or {}).get("parts") or []
                    delta = "".join(part.get("text", "") for part in parts)
                    finish = candidate.get("finishReason") or finish
                    usage = data.get("usageMetadata")
                    if usage:
                        input_tokens = int(usage.get("promptTokenCount", 0))
                        output_tokens = int(usage.get("candidatesTokenCount", 0))
                if delta:
                    chunks.append(delta)
                    await on_delta(delta)
        return LLMResult("".join(chunks), spec.name, model, input_tokens, output_tokens, (time.perf_counter() - started) * 1000, finish, streaming=True)

    async def chat(
        self,
        *,
        scene: str,
        messages: list[dict[str, str]],
        temperature: float = 0.2,
        max_tokens: int = 1024,
        json_mode: bool = False,
        preferred_provider: str = "",
        model: str = "",
        timeout: float = 0.0,
        modality: str = "text",
    ) -> LLMResult:
        candidates = self._ordered(scene, preferred_provider)
        if not candidates:
            raise LLMUnavailable(f"没有可用的 LLM provider（scene={scene}）")
        attempts: list[str] = []
        for spec in candidates:
            effective_model = model or spec.model
            effective_timeout = timeout or spec.timeout
            acquired = False
            try:
                await self._acquire(spec)
                acquired = True
                for retry in range(settings.llm_retries + 1):
                    try:
                        result = await self._call(spec, messages, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode, model=effective_model, timeout=effective_timeout)
                        self._mark_success(spec, result.latency_ms)
                        await self._record(spec, scene, result, True, modality=modality)
                        return result
                    except Exception as exc:  # noqa: BLE001 - 统一由重试/熔断判定
                        if retry >= settings.llm_retries or not getattr(exc, "retryable", False):
                            raise
                        await asyncio.sleep(min(0.5 * (2**retry), 2.0))
            except LLMRateLimited as exc:
                inc("salebot_llm_throttled_total", {"provider": spec.name, "reason": exc.reason, "modality": modality})
                attempts.append(str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 - 切换下一个 provider
                self._mark_failure(spec, exc)
                inc("salebot_llm_failures_total", {"provider": spec.name, "scene": scene, "modality": modality})
                attempts.append(f"{spec.name}: {exc}")
                continue
            finally:
                if acquired:
                    await self._release(spec)
        inc("salebot_llm_unavailable_total", {"scene": scene, "modality": modality}, help_text="All LLM providers unavailable")
        raise LLMUnavailable("; ".join(attempts) or f"scene {scene} 无可用 provider")

    async def stream_chat(
        self,
        *,
        scene: str,
        messages: list[dict[str, str]],
        on_delta: Callable[[str], Awaitable[None]],
        temperature: float = 0.2,
        max_tokens: int = 1024,
        preferred_provider: str = "",
        model: str = "",
        timeout: float = 0.0,
        modality: str = "text",
    ) -> LLMResult:
        candidates = self._ordered(scene, preferred_provider)
        if not candidates:
            raise LLMUnavailable(f"没有可用的 LLM provider（scene={scene}）")
        attempts: list[str] = []
        for spec in candidates:
            acquired = False
            produced = False
            try:
                await self._acquire(spec)
                acquired = True
                async def _wrapped(delta: str) -> None:
                    nonlocal produced
                    produced = True
                    await on_delta(delta)
                result = await self._stream_one(spec, messages, temperature=temperature, max_tokens=max_tokens, model=model or spec.model, timeout=timeout or spec.timeout, on_delta=_wrapped)
                self._mark_success(spec, result.latency_ms)
                await self._record(spec, scene, result, True, modality=modality)
                return result
            except LLMRateLimited as exc:
                inc("salebot_llm_throttled_total", {"provider": spec.name, "reason": exc.reason, "modality": modality})
                attempts.append(str(exc))
                continue
            except Exception as exc:  # noqa: BLE001 - 未产出 token 才可切换 provider
                self._mark_failure(spec, exc)
                attempts.append(f"{spec.name}: {exc}")
                if produced:
                    inc("salebot_llm_stream_partial_failures_total", {"provider": spec.name, "modality": modality})
                    raise LLMError(f"流式中断（已输出部分文本）: {exc}", retryable=False, provider=spec.name) from exc
                continue
            finally:
                if acquired:
                    await self._release(spec)
        raise LLMUnavailable("; ".join(attempts) or f"scene {scene} 无可用 provider")

    def _vision_candidates(self, scene: str, preferred: str = "", model_override: str = "") -> list[ProviderSpec]:
        """筛选支持视觉场景的 OpenAI 兼容 provider；未显式配置时回退到 VISION_* 环境变量。"""
        candidates = [p for p in self._ordered(scene, preferred) if p.kind == ProviderKind.OPENAI]
        if candidates:
            return candidates
        if preferred:
            return []
        base_url = (getattr(config_ns, "VISION_API_BASE", "") or "https://dashscope.aliyuncs.com/compatible-mode/v1").rstrip("/")
        api_key = getattr(config_ns, "VISION_API_KEY", "") or ""
        model = model_override or getattr(config_ns, "VISION_MODEL", "qwen3-vl-plus")
        if not api_key:
            return []
        spec = ProviderSpec(
            name="vision-env-fallback",
            kind=ProviderKind.OPENAI,
            base_url=base_url,
            model=model,
            api_key=api_key,
            priority=100,
            timeout=float(getattr(config_ns, "VISION_TIMEOUT_SECONDS", 60.0) or 60.0),
            scenes=(scene,),
        )
        if all(p.name != spec.name for p in self.providers):
            self.providers.append(spec)
            self._health[spec.name] = _Health()
        return [p for p in self._ordered(scene) if p.name == spec.name]

    async def chat_vision(
        self,
        *,
        messages: list[dict[str, Any]],
        scene: str = "vision_ocr",
        temperature: float = 0.1,
        max_tokens: int = 2048,
        json_mode: bool = False,
        model: str = "",
        timeout: float = 0.0,
    ) -> LLMResult:
        """统一多模态视觉调用：复用熔断、重试、限流与 llm_usage 成本落库。"""
        candidates = self._vision_candidates(scene, model_override=model)
        if not candidates:
            raise LLMUnavailable(f"没有可用的视觉 LLM provider（scene={scene}）")
        attempts: list[str] = []
        for spec in candidates:
            effective_model = model or spec.model
            effective_timeout = timeout or spec.timeout
            acquired = False
            try:
                await self._acquire(spec)
                acquired = True
                for retry in range(settings.llm_retries + 1):
                    try:
                        result = await self._call(spec, messages, temperature=temperature, max_tokens=max_tokens, json_mode=json_mode, model=effective_model, timeout=effective_timeout)
                        self._mark_success(spec, result.latency_ms)
                        await self._record(spec, scene, result, True, modality="vision")
                        return result
                    except Exception as exc:  # noqa: BLE001
                        if retry >= settings.llm_retries or not getattr(exc, "retryable", False):
                            raise
                        await asyncio.sleep(min(0.5 * (2**retry), 2.0))
            except LLMRateLimited as exc:
                inc("salebot_llm_throttled_total", {"provider": spec.name, "reason": exc.reason, "modality": "vision"})
                attempts.append(str(exc))
                continue
            except Exception as exc:  # noqa: BLE001
                self._mark_failure(spec, exc)
                inc("salebot_llm_failures_total", {"provider": spec.name, "scene": scene, "modality": "vision"})
                attempts.append(f"{spec.name}: {exc}")
                continue
            finally:
                if acquired:
                    await self._release(spec)
        inc("salebot_llm_unavailable_total", {"scene": scene, "modality": "vision"}, help_text="All LLM providers unavailable")
        raise LLMUnavailable("; ".join(attempts) or f"scene {scene} 无可用视觉 provider")

    async def chat_json(self, *, scene: str, messages: list[dict[str, str]], temperature: float = 0.1, max_tokens: int = 1024, preferred_provider: str = "", model: str = "") -> tuple[dict[str, Any], LLMResult]:
        result = await self.chat(scene=scene, messages=messages, temperature=temperature, max_tokens=max_tokens, json_mode=True, preferred_provider=preferred_provider, model=model)
        try:
            return parse_json(result.text), result
        except LLMFormatError:
            repaired = await self.chat(
                scene=scene,
                messages=[*messages, {"role": "assistant", "content": result.text}, {"role": "user", "content": "上一个输出不是合法 JSON。请只输出一个合法 JSON 对象，不要解释或 Markdown。"}],
                temperature=0.0,
                max_tokens=max_tokens,
                json_mode=True,
                preferred_provider=result.provider,
                model=result.model,
            )
            return parse_json(repaired.text), repaired

    async def embed(self, texts: list[str], *, model: str = "", scene: str = "embedding") -> list[list[float]]:
        if not texts:
            return []
        target_model = model or settings.llm_embedding_model
        if not target_model:
            raise LLMUnavailable("未配置 embedding model")
        candidates = [p for p in self._ordered(scene) if p.kind == ProviderKind.OPENAI]
        if not candidates:
            raise LLMUnavailable("没有支持 OpenAI 协议 /embeddings 的 provider")
        attempts: list[str] = []
        for spec in candidates:
            try:
                headers = {"Authorization": f"Bearer {spec.api_key}"} if spec.api_key else {}
                response = await self._http().post(f"{spec.base_url}/embeddings", headers=headers, json={"model": target_model, "input": texts}, timeout=spec.timeout)
                if response.status_code >= 400:
                    raise LLMError(f"HTTP {response.status_code}: {response.text[:200]}", provider=spec.name)
                data = response.json()
                vectors = [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
                await self._record(spec, scene, LLMResult("", spec.name, target_model, int((data.get("usage") or {}).get("prompt_tokens", 0)), 0, 0.0), True)
                return vectors
            except Exception as exc:  # noqa: BLE001
                self._mark_failure(spec, exc)
                attempts.append(f"{spec.name}: {exc}")
        raise LLMUnavailable("; ".join(attempts))

    async def _record(self, spec: ProviderSpec, scene: str, result: LLMResult, ok: bool, modality: str = "text") -> None:
        inc("salebot_llm_requests_total", {"provider": spec.name, "scene": scene, "status": "ok" if ok else "error", "modality": modality})
        observe("salebot_llm_latency_seconds", result.latency_ms / 1000, {"provider": spec.name, "scene": scene, "modality": modality})
        if result.input_tokens:
            inc("salebot_llm_tokens_total", {"provider": spec.name, "direction": "input", "modality": modality}, result.input_tokens)
        if result.output_tokens:
            inc("salebot_llm_tokens_total", {"provider": spec.name, "direction": "output", "modality": modality}, result.output_tokens)
        doc = {
            "trace_id": trace_id_var.get(""),
            "account_id": account_id_var.get(""),
            "provider": spec.name,
            "kind": spec.kind.value,
            "model": result.model,
            "scene": scene,
            "modality": modality,
            "prompt_version": prompt_ref_var.get(""),
            "input_tokens": result.input_tokens,
            "output_tokens": result.output_tokens,
            "cost_per_1k_input": spec.cost_per_1k_input,
            "cost_per_1k_output": spec.cost_per_1k_output,
            "estimated_cost": result.input_tokens / 1000 * spec.cost_per_1k_input + result.output_tokens / 1000 * spec.cost_per_1k_output,
            "latency_ms": result.latency_ms,
            "streaming": result.streaming,
            "ok": ok,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        }
        try:
            await collection("llm_usage").insert_one(doc)
        except Exception as _err:
                import logging
                logging.getLogger("salebot").debug("suppressed %s: %s", type(_err).__name__, _err)


def parse_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        cleaned = "\n".join(lines[1:-1] if lines[-1].strip() == "```" else lines[1:])
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start < 0 or end <= start:
        raise LLMFormatError("LLM 输出不包含 JSON 对象", retryable=False)
    try:
        parsed = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as exc:
        raise LLMFormatError(f"JSON 解析失败: {exc}", retryable=False) from exc
    if not isinstance(parsed, dict):
        raise LLMFormatError("LLM 输出不是 JSON 对象", retryable=False)
    return parsed


def set_gauge_state(spec: ProviderSpec, health: _Health, open_circuit: bool) -> None:
    inc("salebot_llm_circuit_transitions_total", {"provider": spec.name, "state": "open" if open_circuit else "closed"})
    from app.shared.metrics import set_gauge


    set_gauge("salebot_llm_circuit_open", 1.0 if open_circuit else 0.0, {"provider": spec.name})


_gateway: LLMGateway | None = None


def get_gateway() -> LLMGateway:
    global _gateway
    if _gateway is None:
        _gateway = LLMGateway()
    return _gateway


async def close_gateway() -> None:
    global _gateway
    if _gateway is not None:
        await _gateway.aclose()
    _gateway = None
