"""LLM-as-Judge 服务。

改造前全仓只有 ``scripts/replay_actor_real_business_baseline.py`` 里**一处**
LLM 打分：手工触发、样本 24 条、产物落 gitignore 目录、**不进 CI**，
也没有任何接口让外部系统触发。

本模块提供统一 Judge 服务：

* :class:`Rubric` —— 加载并校验 rubric（``backend/prompts/eval/*.yaml``）；
* :class:`JudgeService` —— 单条 / 批量评分，**复用** ``guarded_llm_call``
  （因此自动获得舱壁、超时、重试与降级，**不新造一套并发控制**）；
* 判分模型与被测模型**解耦**（``EVAL_JUDGE_MODEL`` / ``EVAL_JUDGE_ENABLED``，T-304）。

非法输出（不是合法 JSON / 维度缺失 / 分值越界）→ ``invalid=True``，
**不参与平均**，而不是静默取平均或当 0 分。
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from app.platform.evaluation import catalog
from app.schemas.eval.judge_result import DimensionScore, JudgeOutput, JudgeResult
from app.shared.config import config
from app.shared.logger import get_logger

logger = get_logger(__name__)

#: rubric 目录（与 ``catalog.RUBRIC_DIR`` 同源，避免两处各拼一次路径）
_EVAL_PROMPT_DIR = catalog.RUBRIC_DIR


def _load_yaml(path: Path) -> Dict[str, Any]:
    import yaml

    with path.open("r", encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


@dataclass
class Rubric:
    """评分标准（rubric）。"""

    version: str
    scene: str
    dimensions: List[Dict[str, Any]] = field(default_factory=list)
    examples: List[Dict[str, Any]] = field(default_factory=list)
    invalid_conditions: List[Dict[str, Any]] = field(default_factory=list)
    description: str = ""
    path: Optional[Path] = None

    @property
    def dimension_names(self) -> List[str]:
        return [str(item.get("name")) for item in self.dimensions]

    def weights(self) -> Dict[str, float]:
        return {
            str(item.get("name")): float(item.get("weight") or 0)
            for item in self.dimensions
        }

    @classmethod
    def load(cls, path: Path | str) -> "Rubric":
        resolved = Path(path)
        data = _load_yaml(resolved)
        dimensions = list(data.get("dimensions") or [])
        for item in dimensions:
            if not isinstance(item, dict):
                continue
            # YAML 里 `5:` 会被解析成 int key —— 统一成字符串，渲染与校验才稳定
            scale = item.get("scale")
            if isinstance(scale, dict):
                item["scale"] = {str(k): v for k, v in scale.items()}
        return cls(
            version=str(data.get("version") or "unknown"),
            scene=str(data.get("scene") or "unknown"),
            dimensions=dimensions,
            examples=data.get("examples") or {},
            invalid_conditions=list(data.get("invalid_conditions") or []),
            description=str(data.get("description") or ""),
            path=resolved,
        )

    @classmethod
    def load_default(cls, scene: str = "private_chat") -> "Rubric":
        """加载默认 rubric（``rubric_{scene}_v1.yaml``）。"""
        return cls.load(_EVAL_PROMPT_DIR / f"rubric_{scene}_v1.yaml")

    def to_prompt(self) -> str:
        """渲染成 Judge prompt 里的评分标准段落。"""
        blocks: List[str] = []
        for item in self.dimensions:
            scale = item.get("scale") or {}
            scale_text = "\n".join(
                f"  - {score} 分：{desc}" for score, desc in scale.items()
            )
            deductions = item.get("deductions") or []
            deduction_text = ""
            if deductions:
                deduction_text = "\n  扣分规则：\n" + "\n".join(
                    f"  - 命中「{rule.get('condition')}」扣 {rule.get('penalty')} 分"
                    for rule in deductions
                )
            blocks.append(
                f"### {item.get('name')}（{item.get('title')}，权重 {item.get('weight')}）\n"
                f"{item.get('description')}\n{scale_text}{deduction_text}"
            )
        examples = self.examples or []
        example_text = ""
        if examples:
            # examples 既支持 {"positive": [...], "negative": [...]}，
            # 也支持直接给一个列表 —— rubric 是人工维护的 YAML，格式宽松些更友好
            items: List[Any] = []
            if isinstance(examples, dict):
                for group, cases in examples.items():
                    for case in cases or []:
                        items.append((group, case))
            else:
                for case in examples:
                    items.append((None, case))

            lines: List[str] = []
            for group, case in items:
                if not isinstance(case, dict):
                    continue
                label = {"positive": "好", "negative": "差"}.get(str(group), "")
                head = f"- 输入：{case.get('input', '')}"
                if label:
                    head += f"（{label}）"
                body = [head]
                if case.get("good"):
                    body.append(f"  好：{case.get('good')}")
                if case.get("bad"):
                    body.append(f"  差：{case.get('bad')}")
                if case.get("why"):
                    body.append(f"  原因：{case.get('why')}")
                lines.append("\n".join(body))
            if lines:
                example_text = "\n\n### 正反例\n" + "\n".join(lines)
        return "\n\n".join(blocks) + example_text


class JudgeService:
    """统一的 LLM-as-Judge 服务。"""

    def __init__(
        self,
        rubric: Optional[Rubric] = None,
        llm: Any = None,
        judge_model: Optional[str] = None,
        subject_model: Optional[str] = None,
        enabled: Optional[bool] = None,
    ) -> None:
        self.rubric = rubric or Rubric.load_default()
        self._llm = llm
        self._judge_model = judge_model
        self._subject_model = subject_model
        self._enabled = enabled

    # ------------------------------------------------------------------ 配置

    @property
    def enabled(self) -> bool:
        if self._enabled is not None:
            return bool(self._enabled)
        return bool(getattr(config, "EVAL_JUDGE_ENABLED", True))

    @property
    def judge_model(self) -> str:
        """判分模型（T-304：与被测模型解耦）。"""
        if self._judge_model:
            return self._judge_model
        return str(getattr(config, "EVAL_JUDGE_MODEL", "") or "") or str(
            getattr(config, "SALEHELPER_ACTOR_MODEL", "") or "unknown"
        )

    @property
    def subject_model(self) -> str:
        """被测模型（默认取 Actor 模型）。"""
        if self._subject_model:
            return self._subject_model
        return str(getattr(config, "SALEHELPER_ACTOR_MODEL", "") or "unknown")

    # ------------------------------------------------------------------ 内部

    def _get_llm(self) -> Any:
        if self._llm is not None:
            return self._llm
        from app.components.agent.base_llm import DefaultLLM


        self._llm = DefaultLLM(
            openai_api_key=getattr(config, "SALEHELPER_OPENAI_API_KEY", None),
            model=self.judge_model,
            base_url=getattr(config, "SALEHELPER_OPENAI_BASE_URL", None),
        )
        return self._llm

    def build_prompt(self, case: Dict[str, Any]) -> str:
        """构造 Judge 的提示词（rubric + 用例 + 待评回复）。"""
        instruction = (
            "你是私聊回复质量评审员。请严格按照下面的评分标准给这条回复打分，"
            "只输出 JSON，格式为 {\"dimensions\": [{\"name\": 维度名, "
            "\"score\": 1-5 的整数, \"reason\": 理由}], \"summary\": 总体结论}。\n"
            "维度名必须与评分标准里的维度名完全一致。"
        )
        rubric_text = self.rubric.to_prompt()
        case_text = json.dumps(case, ensure_ascii=False, indent=2, default=str)
        return f"{instruction}\n\n# 评分标准（版本 {self.rubric.version}）\n{rubric_text}\n\n# 待评用例\n{case_text}"

    def _validate(self, output: Any) -> tuple[List[DimensionScore], float, str]:
        """校验 Judge 输出。

        Returns:
            (维度列表, 加权总分, 无效原因)；无效原因非空即视为无效。
        """
        if output is None:
            return [], 0.0, "judge_output_empty"
        if isinstance(output, str):
            try:
                output = json.loads(output)
            except (TypeError, ValueError):
                return [], 0.0, "judge_output_not_json"
        if isinstance(output, dict) and "parsed" in output and "raw" in output:
            # include_raw 形态
            if output.get("parsing_error"):
                return [], 0.0, "judge_output_not_json"
            output = output.get("parsed")
        raw_dimensions: List[Dict[str, Any]]
        if isinstance(output, JudgeOutput):
            raw_dimensions = [
                {"name": item.name, "score": item.score, "reason": item.reason}
                for item in output.dimensions
            ]
        elif isinstance(output, dict):
            raw_dimensions = list(output.get("dimensions") or [])
        else:
            return [], 0.0, "judge_output_invalid_type"

        if not raw_dimensions:
            return [], 0.0, "judge_dimension_mismatch"

        # 先查分值范围 —— 越界要给出**精确**原因，而不是笼统的"结构非法"
        for item in raw_dimensions:
            try:
                score = int(item.get("score"))
            except (TypeError, ValueError):
                return [], 0.0, "judge_score_out_of_range"
            if score < 1 or score > 5:
                return [], 0.0, "judge_score_out_of_range"

        try:
            dimensions = [
                DimensionScore(
                    name=str(item.get("name") or ""),
                    score=int(item.get("score")),
                    reason=str(item.get("reason") or ""),
                )
                for item in raw_dimensions
            ]
        except Exception as exc:  # noqa: BLE001 - 非法结构判为无效
            return [], 0.0, f"judge_output_invalid:{exc}"

        expected = set(self.rubric.dimension_names)
        actual = {item.name for item in dimensions}
        if expected and actual != expected:
            return [], 0.0, "judge_dimension_mismatch"

        weights = self.rubric.weights()
        total_weight = sum(weights.get(item.name, 0.0) for item in dimensions)
        if total_weight <= 0:
            overall = sum(item.score for item in dimensions) / max(1, len(dimensions))
        else:
            overall = sum(
                item.score * weights.get(item.name, 0.0) for item in dimensions
            ) / total_weight
        return dimensions, round(float(overall), 3), ""

    # ------------------------------------------------------------------ 评分

    async def judge(self, case: Dict[str, Any]) -> JudgeResult:
        """对单条用例评分。

        失败 / 非法输出 → 返回 ``invalid=True`` 的结果（**不抛异常**，
        让批量评分能继续跑完并统计无效比例）。
        """
        case_id = str(case.get("id") or case.get("case_id") or "")
        if not self.enabled:
            return JudgeResult(
                case_id=case_id,
                rubric_version=self.rubric.version,
                judge_model=self.judge_model,
                subject_model=self.subject_model,
                invalid=True,
                invalid_reason="judge_disabled",
            )

        from app.shared.llm import get_gateway


        prompt = self.build_prompt(case)
        try:
            response, _ = await get_gateway().chat_json(
                scene="eval",
                messages=[{"role": "system", "content": "你是严格的回复质量评审员，只输出合法 JSON。"}, {"role": "user", "content": prompt}],
                temperature=0.0,
                max_tokens=900,
            )
        except Exception as exc:  # noqa: BLE001 - 评分失败判为无效，不中断批量
            logger.warning("[Judge] 评分调用失败（判为无效）: case_id=%s, err=%s", case_id, exc)
            return JudgeResult(
                case_id=case_id,
                rubric_version=self.rubric.version,
                judge_model=self.judge_model,
                subject_model=self.subject_model,
                invalid=True,
                invalid_reason=f"judge_call_failed:{exc}"[:200],
            )

        dimensions, overall, invalid_reason = self._validate(response)

        # Langfuse score 上报（P1-8）：评测分数同步进 Langfuse，
        # A/B 与回归结论可在 Langfuse 内按 trace/session 闭环。
        # 失败静默（分数仍以 Prometheus / Mongo 为准）。
        if not invalid_reason:
            try:
                from app.shared.langfuse_client import report_score


                report_score(
                    f"eval_judge.{self.rubric.version}",
                    overall,
                    trace_id=case.get("trace_id") or case.get("ai_trace_id"),
                    comment=f"case={case_id} subject={self.subject_model}",
                )
            except Exception:  # noqa: BLE001
                logger.debug("吞异常改为留痕（best-effort 语义不变）", exc_info=True)

        return JudgeResult(
            case_id=case_id,
            rubric_version=self.rubric.version,
            judge_model=self.judge_model,
            subject_model=self.subject_model,
            dimensions=dimensions,
            overall=0.0 if invalid_reason else overall,
            invalid=bool(invalid_reason),
            invalid_reason=invalid_reason,
        )

    async def judge_batch(
        self, cases: Sequence[Dict[str, Any]], concurrency: int = 4
    ) -> List[JudgeResult]:
        """批量评分。

        并发受 ``guarded_llm_call`` 的舱壁约束（**不新造一套并发控制**）；
        这里再用信号量限制**同时在跑的用例数**，避免一次性占满舱壁。
        """
        if not cases:
            return []
        semaphore = asyncio.Semaphore(max(1, int(concurrency)))

        async def _one(case: Dict[str, Any]) -> JudgeResult:
            async with semaphore:
                return await self.judge(case)

        return list(await asyncio.gather(*[_one(case) for case in cases]))

    @staticmethod
    def summarize(results: Sequence[JudgeResult]) -> Dict[str, Any]:
        """汇总：只对**有效**结果取平均，并报告无效比例。"""
        valid = [item for item in results if not item.invalid]
        invalid = [item for item in results if item.invalid]
        overall = (
            round(sum(item.overall for item in valid) / len(valid), 3) if valid else 0.0
        )
        by_dimension: Dict[str, float] = {}
        for name in {item.name for item in valid for item in item.dimensions}:
            scores = [
                dim.score
                for item in valid
                for dim in item.dimensions
                if dim.name == name
            ]
            if scores:
                by_dimension[name] = round(sum(scores) / len(scores), 3)
        return {
            "total": len(results),
            "valid": len(valid),
            "invalid": len(invalid),
            "invalid_rate": round(len(invalid) / len(results), 4) if results else 0.0,
            "overall": overall,
            "by_dimension": by_dimension,
            "rubric_version": results[0].rubric_version if results else "",
            "judge_model": results[0].judge_model if results else "",
            "subject_model": results[0].subject_model if results else "",
        }


__all__ = ["JudgeService", "Rubric"]
