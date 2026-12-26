"""LLM-as-Judge 的评分结果契约。

改造前 judge 的输出**没有任何 Schema** —— 分数直接取平均，
非法输出会被当成 0 分或被悄悄跳过，"平均分"因此可能来自少数几条。

本模块定义：

* :class:`DimensionScore` —— 单维度打分（1~5 + 理由）；
* :class:`JudgeOutput` —— Judge 的**原始输出结构**（供结构化输出约束）；
* :class:`JudgeResult` —— 最终评分结果（**带 invalid 标记与原因**）。

关键约定：**非法结构判为无效**（``invalid=True`` + ``invalid_reason``），
而不是静默取平均 —— 否则一个坏样本会把整批评分拉偏却没人知道。
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


class DimensionScore(BaseModel):
    """单维度打分。"""

    model_config = ConfigDict(extra="allow")

    name: str = Field(..., description="维度名（必须与 rubric 一致）")
    score: int = Field(..., ge=1, le=5, description="分数（1~5）")
    reason: str = Field(default="", description="打分理由")


class JudgeOutput(BaseModel):
    """Judge 的原始结构化输出。"""

    model_config = ConfigDict(extra="allow")

    dimensions: List[DimensionScore] = Field(
        default_factory=list, description="各维度打分"
    )
    summary: str = Field(default="", description="总体结论（可选）")

    @field_validator("dimensions")
    @classmethod
    def _not_empty(cls, value: List[DimensionScore]) -> List[DimensionScore]:
        if not value:
            raise ValueError("dimensions 不能为空")
        return value


class GenerationScore(BaseModel):
    """生成质量指标的单项得分（**0~1 小数**）。

    与 :class:`DimensionScore`（rubric 的 1~5 分档）**不是**同一套刻度，
    因此单独定义 —— 混用会导致结构化输出把 0.8 当成越界值。
    """

    model_config = ConfigDict(extra="allow")

    name: str = Field(..., description="指标名")
    score: float = Field(..., ge=0.0, le=1.0, description="分数（0~1）")
    reason: str = Field(default="", description="打分理由")


class JudgeResult(BaseModel):
    """一次评分的最终结果。"""

    model_config = ConfigDict(extra="allow")

    #: 被评用例 ID
    case_id: str = Field(default="", description="被评用例 ID")
    #: rubric 版本（历史结果可追溯）
    rubric_version: str = Field(default="", description="rubric 版本")
    #: 判分模型（与被测模型分开记录）
    judge_model: str = Field(default="", description="判分模型")
    #: 被测模型
    subject_model: str = Field(default="", description="被测模型")
    #: 各维度得分
    dimensions: List[DimensionScore] = Field(default_factory=list)
    #: 加权总分（1~5）
    overall: float = Field(default=0.0, description="加权总分")
    #: 是否为无效结果（**无效结果不参与平均**）
    invalid: bool = Field(default=False, description="是否无效")
    #: 无效原因
    invalid_reason: str = Field(default="", description="无效原因")
    #: 原始输出（便于排查）
    raw: Optional[str] = Field(default=None, description="Judge 原始输出")

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")


__all__ = [
    "DimensionScore",
    "GenerationScore",
    "JudgeOutput",
    "JudgeResult",
]
