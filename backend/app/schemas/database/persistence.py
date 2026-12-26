from __future__ import annotations

import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common.time_utils import now_dt


class SessionSummaryEntity(BaseModel):
    """会话总结持久化实体 - 每次 WebSocket 会话结束时生成一条"""
    model_config = ConfigDict(extra="ignore")

    summary_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:16])
    persona_id: str = Field(..., description="逻辑人设 ID（与 fans_id 组合形成唯一用户身份）")
    fans_id: str = Field(..., description="粉丝 ID (主索引)")
    thread_id: str = Field(..., description="会话 thread_id")
    started_at: datetime = Field(..., description="会话开始时间")
    ended_at: datetime = Field(default_factory=now_dt, description="会话结束时间")
    turn_count: int = Field(..., description="本轮会话消息轮数")
    phase_progression: List[str] = Field(default_factory=list, description="本次经过的阶段序列")
    trust_level_start: Optional[int] = Field(None, ge=0, le=10)
    trust_level_end: Optional[int] = Field(None, ge=0, le=10)
    summary_text: str = Field(..., description="LLM 生成的会话总结 (200-400 字)")
    key_topics: List[str] = Field(default_factory=list, description="本次讨论的主要话题")
    created_at: datetime = Field(default_factory=now_dt)


class UserFactEntity(BaseModel):
    """用户事实/实体 - 增量提取的客观信息"""
    model_config = ConfigDict(extra="ignore")

    persona_id: str = Field(..., description="逻辑人设 ID（与 fans_id 组合形成唯一用户身份）")
    fans_id: str = Field(..., description="粉丝 ID (主索引)")
    fact_key: str = Field(..., description="事实键: 'age'/'occupation'/'family'/'capital' 等")
    fact_value: str = Field(..., description="事实值")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0, description="置信度")
    last_mentioned_at: datetime = Field(default_factory=now_dt)
    mention_count: int = Field(default=1, description="累计提及次数")
    source_summary_id: Optional[str] = Field(None, description="最近来源 session")
    created_at: datetime = Field(default_factory=now_dt)
    updated_at: datetime = Field(default_factory=now_dt)


class UserCommitmentEntity(BaseModel):
    """用户/顾问承诺 - 生命周期追踪"""
    model_config = ConfigDict(extra="ignore")

    commitment_id: str = Field(default_factory=lambda: uuid.uuid4().hex[:16])
    persona_id: str = Field(..., description="逻辑人设 ID（与 fans_id 组合形成唯一用户身份）")
    fans_id: str = Field(..., description="粉丝 ID (主索引)")
    content: str = Field(..., description="承诺内容")
    made_by: str = Field(..., description="承诺方: 'user' / 'advisor'")
    status: str = Field(default="pending", description="pending / fulfilled / expired")
    deadline: Optional[datetime] = Field(None, description="承诺截止时间")
    last_mentioned_at: Optional[datetime] = Field(None, description="最近一次提及/表述更新时间（latest-wins 合并用）")
    created_at: datetime = Field(default_factory=now_dt)
    fulfilled_at: Optional[datetime] = None


class UserPreferenceEntity(BaseModel):
    """沟通偏好 - 软性偏好，从对话中学习"""
    model_config = ConfigDict(extra="ignore")

    persona_id: str = Field(..., description="逻辑人设 ID（与 fans_id 组合形成唯一用户身份）")
    fans_id: str = Field(..., description="粉丝 ID (主索引)")
    preference_key: str = Field(..., description="偏好键: 'response_length'/'emoji_usage'/'tone' 等")
    preference_value: str = Field(..., description="偏好值")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0)
    last_reinforced_at: datetime = Field(default_factory=now_dt)
    created_at: datetime = Field(default_factory=now_dt)
    updated_at: datetime = Field(default_factory=now_dt)



# ---------------------------------------------------------------------------
# 文件实体（01 篇 F14 · 第 62 批收口）
#
# 设计原文要的是「uploaded_files / file_chunks 实体入 persistence」。
# 本项目持久层是 **Mongo（Pydantic 实体）** 而不是 SQL ORM ——
# 「SQL ORM 实体」本身不成立（全仓无 SQLAlchemy / 无关系库连接），
# 等价路径就是**把实体登记进本模块**（全仓 Mongo 实体的总册）。
# 实体定义留在 `file_entity.py`（避免循环依赖与模块膨胀），
# 此处做**显式再导出**：凡是要找"系统里有哪些持久化实体"的人，
# 查这一个文件就够。
# ---------------------------------------------------------------------------

