from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

# --- Jason 定义的业务枚举 ---


# --- Main 分支已有的枚举 ---

def _coerce_list_to_str(v: Any) -> Any:
    """LLM 结构化输出容错：模型偶尔把字符串字段返回成数组（实测 MiniMax-M3.1
    会把 ``fact_value`` 输出为 ``["Identify rising stocks...", "Fund travel"]``），
    归一为顿号拼接的字符串，而不是让整条提取结果校验失败被丢弃。"""
    if isinstance(v, list):
        return "、".join(str(item) for item in v)
    return v


class ExtractedFact(BaseModel):
    """从用户消息中提取的事实"""
    fact_key: str = Field(..., description="Entity key: 'age'/'occupation'/'family'/'capital'")
    fact_value: str = Field(..., description="Entity value")

    _coerce_text = field_validator("fact_key", "fact_value", mode="before")(
        _coerce_list_to_str
    )
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    # 事实操作语义（03 篇 F8）：
    # ADD（首次提及）/ UPDATE（用户改口修正）/ DELETE（用户明确撤回或要求遗忘）/
    # NONE（重提无变化）。缺省 None = 由持久层按现有事实自动推断（向后兼容）。
    operation: Optional[str] = Field(
        default=None,
        description="Fact operation: ADD / UPDATE / DELETE / NONE (default: inferred at persist time)",
    )


class ExtractedCommitment(BaseModel):
    """从对话中提取的承诺"""
    content: str = Field(..., description="Commitment content")
    made_by: str = Field(..., description="'user' or 'advisor'")
    deadline: Optional[str] = Field(None, description="ISO8601 deadline if mentioned")

    _coerce_text = field_validator("content", mode="before")(_coerce_list_to_str)


class ExtractedPreference(BaseModel):
    """从对话中提取的沟通偏好"""
    preference_key: str = Field(..., description="'response_length'/'emoji_usage'/'tone'")
    preference_value: str = Field(..., description="Preference value")
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)

    _coerce_text = field_validator("preference_key", "preference_value", mode="before")(
        _coerce_list_to_str
    )


