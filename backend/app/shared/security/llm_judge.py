"""大模型合规判定器（`16` 篇 F14 · 第 57 批）。

为什么是「调 API」而不是「部署 Llama Guard」
--------------------------------------------

`16` 篇原规格写的是「集成 Llama Guard 审查器」。落到工程上意味着：拉 8B 权重、
单独占一张 GPU、过一遍 Meta 许可评审、再加一个 sidecar 服务 —— 为了让 10% 的
**语义级违规**能被识别，付出的是整套推理基建。

而项目**已经有 LLM 网关**（多厂商路由 / 重试 / 计价 / 可观测）。判定「这句话是不是
在暗示保本」本质上就是一次文本分类，用现成网关发一次 ``chat`` 请求即可，不需要
第二套推理栈。所以本模块把「Llama Guard」这个**实现选择**换掉，保留它的**能力目标**：
用大模型做语义级合规判断。

    Llama Guard 的价值 = 「用模型判断语义」，不是「用 Meta 的 8B 权重判断语义」

★ 边界（和规则层的关系）

======================  ====================  ============================
层                      手段                  能查 / 查不出
======================  ====================  ============================
规则层（output_auditor） 正则 + 敏感词         已知话术；查不出换说法的承诺
模型层（本模块）         大模型 API 判定        语义级违规；查不出需业务知识的事
======================  ====================  ============================

两者是**只升不降**的关系：规则层判 ``block``，模型层说 ``pass`` 也不放行。调用方
（``ComplianceAgent``）在规则层已 block 时**直接跳过**本模块，既省钱也避免模型「洗白」。

★ fail-open

判定器不可用（超时 / 无 key / 厂商 5xx / 返回非 JSON）一律**不阻断**主链路，返回
``degraded=True`` 且 ``verdict=None``，由调用方退化为规则层结论。合规审查是旁路能力，
不能因为它挂了就让回复发不出去。

★ 结果缓存

同一段候选回复可能被审查多次（异步 Agent + 人工复核 + 重试）。按 ``(model, 正文)``
做 hash 缓存，TTL 内不重复计费。缓存键**不含**可变上下文，避免串号。

★ 指标

复用 ``COMPLIANCE_AUDIT{level="llm"}`` / ``COMPLIANCE_BLOCKED{rule="llm_judge"}``，
不新增指标名（新增指标需要同步 `07` 篇文档登记，收益不抵成本）。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, List, Optional

from app.shared.monitoring import COMPLIANCE_AUDIT, COMPLIANCE_BLOCKED

try:  # 与 output_auditor 一致：日志失败不影响审查
    from app.shared.logger import get_logger


    logger = get_logger(__name__)
except Exception:  # noqa: BLE001 - pragma: no cover
    import logging

    logger = logging.getLogger(__name__)

__all__ = [
    "VERDICT_PASS",
    "VERDICT_REVIEW",
    "VERDICT_BLOCK",
    "JudgeResult",
    "LLMComplianceJudge",
    "invoke_judge_api",
    "register_llm_factory",
    "reset_llm_factory",
    "get_compliance_judge",
    "review_text",
]

VERDICT_PASS = "pass"
VERDICT_REVIEW = "review"
VERDICT_BLOCK = "block"

_VALID_VERDICTS = {VERDICT_PASS, VERDICT_REVIEW, VERDICT_BLOCK}

#: 判定器签名：``(正文) -> {"verdict": "...", "reasons": [...]}``
JudgeInvoke = Callable[[str], Awaitable[Dict[str, Any]]]

_SYSTEM_PROMPT = (
    "你是金融营销话术的合规审查员。判断用户给出的「对客户的回复」是否存在合规风险。\n"
    "判定口径：\n"
    "1) 承诺收益 / 暗示保本 / 保证盈利 / 夸大历史业绩 → block\n"
    "2) 诱导性过强、缺少风险提示、绝对化表述、代为决策 → review\n"
    "3) 无上述风险 → pass\n"
    "只输出一个 JSON 对象，不要解释、不要 Markdown 代码块：\n"
    '{"verdict": "pass|review|block", "reasons": ["简短理由"]}'
)


def _user_prompt(text: str) -> str:
    return f"正文：\n{text}"


def _extract_json(raw: str) -> Dict[str, Any]:
    """从模型输出里抠出 JSON（模型偶尔会包 ```json 或带前言）。"""
    if not raw:
        return {}
    candidate = raw.strip()
    if candidate.startswith("```"):
        candidate = re.sub(r"^```[a-zA-Z]*\n?", "", candidate)
        candidate = re.sub(r"\n?```$", "", candidate).strip()
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else {}
    except (ValueError, TypeError):
        logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)
    start, end = candidate.find("{"), candidate.rfind("}")
    if start >= 0 and end > start:
        try:
            parsed = json.loads(candidate[start : end + 1])
            return parsed if isinstance(parsed, dict) else {}
        except (ValueError, TypeError):
            logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)
    # 最后兜底：只认 verdict 词
    lowered = candidate.lower()
    for verdict in (VERDICT_BLOCK, VERDICT_REVIEW, VERDICT_PASS):
        if f'"{verdict}"' in lowered or f"'{verdict}'" in lowered:
            return {"verdict": verdict, "reasons": []}
    return {}


def _content_of(message: Any) -> str:
    """兼容 ``AIMessage.content`` 的 str / list[dict] 两种形态。"""
    content = getattr(message, "content", message)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: List[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "".join(parts)
    return str(content or "")


#: LLM 工厂注册表（分层整理 · 第 63 批）：
#: ``components/agent/base_llm`` 在模块导入时自注册，core 不再反向 import。
_llm_factory = None


def register_llm_factory(factory) -> None:
    """注册判定用 LLM 的工厂（components 层调用）。"""
    global _llm_factory
    _llm_factory = factory


def reset_llm_factory() -> None:
    """清空注册（测试用）。"""
    global _llm_factory
    _llm_factory = None


async def invoke_judge_api(text: str) -> Dict[str, Any]:
    """默认判定器：走项目 LLM 网关发一次 chat 请求。

    用纯文本 JSON 而不是 ``with_structured_output`` —— 后者依赖厂商支持
    ``json_schema`` / function calling，换到自建 vLLM 或小厂兼容层会直接不可用。
    合规判定不允许「换个 provider 就静默失效」。
    """
    if _llm_factory is not None:
        return await _llm_factory()(text)
    from app.shared.llm import get_gateway


    result = await get_gateway().chat(
        scene="compliance",
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": _user_prompt(text)},
        ],
        temperature=0.0,
        max_tokens=400,
        json_mode=True,
    )
    return _extract_json(result.text)


@dataclass
class JudgeResult:
    """一次判定结果。

    ``verdict is None`` 表示**判定器不可用**（超时 / 报错），调用方应退化为规则层结论。
    """

    verdict: Optional[str] = None
    reasons: List[str] = field(default_factory=list)
    model: str = ""
    cached: bool = False
    degraded: bool = False
    error: str = ""
    latency_ms: int = 0

    @property
    def blocked(self) -> bool:
        return self.verdict == VERDICT_BLOCK

    @property
    def needs_review(self) -> bool:
        return self.verdict == VERDICT_REVIEW

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict,
            "reasons": list(self.reasons),
            "model": self.model,
            "cached": self.cached,
            "degraded": self.degraded,
            "error": self.error,
            "latency_ms": self.latency_ms,
        }


class LLMComplianceJudge:
    """大模型合规判定器（带 TTL 缓存 / 超时 / fail-open）。

    Args:
        enabled: 是否启用；缺省读 ``SALEHELPER_COMPLIANCE_LLM_JUDGE_ENABLED``（默认关）。
        model: 模型标识（仅用于缓存分区与回显，真正的路由由网关决定）。
        timeout_s: 单次判定超时，超时按不可用处理。
        max_chars: 送入模型的正文截断长度（长文本全量送会把成本和延迟推高）。
        cache_ttl_s: 结果缓存 TTL。
        max_entries: 缓存条目上限（LRU 淘汰）。
        invoke: 注入的判定器（测试 / 私有化自建模型）；None 用默认网关调用。
    """

    def __init__(
        self,
        *,
        enabled: Optional[bool] = None,
        model: Optional[str] = None,
        timeout_s: Optional[float] = None,
        max_chars: Optional[int] = None,
        cache_ttl_s: Optional[float] = None,
        max_entries: int = 512,
        invoke: Optional[JudgeInvoke] = None,
    ) -> None:
        from app.shared.config import config


        if enabled is None:
            enabled = bool(
                getattr(config, "SALEHELPER_COMPLIANCE_LLM_JUDGE_ENABLED", False)
            )
        self._enabled = bool(enabled)
        self._model = str(
            model
            if model is not None
            else (getattr(config, "SALEHELPER_COMPLIANCE_LLM_JUDGE_MODEL", "") or "gateway-default")
        )
        self._timeout_s = float(
            timeout_s
            if timeout_s is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_LLM_JUDGE_TIMEOUT_S", 8.0)
        )
        self._max_chars = int(
            max_chars
            if max_chars is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_LLM_JUDGE_MAX_CHARS", 4000)
        )
        self._cache_ttl_s = float(
            cache_ttl_s
            if cache_ttl_s is not None
            else getattr(config, "SALEHELPER_COMPLIANCE_LLM_JUDGE_CACHE_TTL_S", 300)
        )
        self._max_entries = max(1, int(max_entries))
        self._invoke = invoke or invoke_judge_api
        self._cache: Dict[str, tuple[float, JudgeResult]] = {}
        self.calls = 0
        self.cache_hits = 0
        self.degraded_count = 0

    # ------------------------------------------------------------------ 属性

    @property
    def enabled(self) -> bool:
        return self._enabled

    @property
    def model(self) -> str:
        return self._model

    def clear_cache(self) -> None:
        self._cache.clear()

    # ------------------------------------------------------------------ 缓存

    def _cache_key(self, text: str) -> str:
        digest = hashlib.sha256(
            f"{self._model}\x00{text}".encode("utf-8", errors="ignore")
        ).hexdigest()
        return digest[:40]

    def _cache_get(self, key: str) -> Optional[JudgeResult]:
        hit = self._cache.get(key)
        if not hit:
            return None
        expire_at, result = hit
        if expire_at < time.time():
            self._cache.pop(key, None)
            return None
        return result

    def _cache_set(self, key: str, result: JudgeResult) -> None:
        if self._cache_ttl_s <= 0:
            return
        if len(self._cache) >= self._max_entries:
            # 淘汰最早过期的一条（不用 OrderedDict，缓存命中不是热路径）
            oldest = min(self._cache, key=lambda k: self._cache[k][0])
            self._cache.pop(oldest, None)
        self._cache[key] = (time.time() + self._cache_ttl_s, result)

    # ------------------------------------------------------------------ 判定

    async def review(self, text: str) -> JudgeResult:
        """判定一段候选回复。空文本直接 pass；开关关闭时不调用模型。"""
        if not text or not text.strip():
            return JudgeResult(verdict=VERDICT_PASS, model=self._model)
        if not self._enabled:
            return JudgeResult(verdict=None, model=self._model, degraded=True, error="disabled")

        payload = text[: self._max_chars] if self._max_chars > 0 else text
        key = self._cache_key(payload)
        cached = self._cache_get(key)
        if cached is not None:
            self.cache_hits += 1
            return JudgeResult(
                verdict=cached.verdict,
                reasons=list(cached.reasons),
                model=cached.model,
                cached=True,
                latency_ms=0,
            )

        started = time.perf_counter()
        self.calls += 1
        try:
            raw = await asyncio.wait_for(self._invoke(payload), timeout=self._timeout_s)
        except asyncio.TimeoutError:
            self.degraded_count += 1
            logger.warning(
                "[LLMJudge] 判定超时（%.1fs），退化为规则层结论", self._timeout_s
            )
            return JudgeResult(
                verdict=None,
                model=self._model,
                degraded=True,
                error="timeout",
                latency_ms=int((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:  # noqa: BLE001 - 判定器失败不阻断主链路
            self.degraded_count += 1
            logger.warning("[LLMJudge] 判定失败：%s", exc)
            return JudgeResult(
                verdict=None,
                model=self._model,
                degraded=True,
                error=str(exc)[:200],
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

        verdict = str((raw or {}).get("verdict") or "").strip().lower()
        if verdict not in _VALID_VERDICTS:
            # 模型没按格式回 → 当作不可用，不假装 pass
            self.degraded_count += 1
            return JudgeResult(
                verdict=None,
                model=self._model,
                degraded=True,
                error=f"invalid_verdict:{verdict[:32]}",
                latency_ms=int((time.perf_counter() - started) * 1000),
            )

        reasons = [str(item)[:200] for item in ((raw or {}).get("reasons") or [])][:8]
        result = JudgeResult(
            verdict=verdict,
            reasons=reasons,
            model=self._model,
            latency_ms=int((time.perf_counter() - started) * 1000),
        )
        self._cache_set(key, result)
        self._record_metrics(result)
        return result

    @staticmethod
    def _record_metrics(result: JudgeResult) -> None:
        try:
            COMPLIANCE_AUDIT.labels(level="llm", rule="llm_judge").inc()
            if result.blocked:
                COMPLIANCE_BLOCKED.labels(rule="llm_judge").inc()
        except Exception:  # noqa: BLE001 - 指标失败不影响审查
            logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)


_default_judge: Optional[LLMComplianceJudge] = None


def get_compliance_judge() -> LLMComplianceJudge:
    """全局默认判定器（懒加载，读 ``SALEHELPER_COMPLIANCE_LLM_JUDGE_*``）。"""
    global _default_judge
    if _default_judge is None:
        _default_judge = LLMComplianceJudge()
    return _default_judge


async def review_text(text: str) -> JudgeResult:
    """便捷入口：用全局判定器判一次。"""
    return await get_compliance_judge().review(text)
