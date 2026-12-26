"""统一事实模型（`06` 篇 F2）。

改造前：事实 / 承诺 / 偏好是 **3 张独立表**（`user_facts` / `user_commitments`
/ `user_preferences`），`fact_key` 是自由字符串 ——

* **无 FactType 枚举**：类型靠表名隐式区分，跨类型查询要扫三张表；
* **无 scope**：事实没有作用域（线程级 / 用户级 / 部门级混在一起）；
* **无 superseded_by**：`upsert_fact` 原地覆盖旧值，**改口历史被抹掉** ——
  客户先说「预算 10 万」后说「预算 5 万」，库里只剩 5 万，冲突无从审计；
* **无 decay_score 落库**：衰减只在查询时临时计算，无法按衰减过滤 / 过期。

本模块是统一事实模型的**契约层**（与 `01` 篇 §十三 命名规范一致：
枚举不带 Entity 后缀，实体带 Entity 后缀，状态用 str 不用 bool）。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field

__all__ = [
    "FactType",
    "FactScope",
    "FactStatus",
    "FactOperation",
    "FactEntity",
    "DECAY_EXPIRE_THRESHOLD",
]

#: 衰减过期阈值（`01` 篇 §十二：decay_score < 0.1 → status=expired，**不删**）
DECAY_EXPIRE_THRESHOLD = 0.1


class FactType(str, Enum):
    """事实类型（7 类）。"""

    #: 客观事实（age / occupation / capital …）
    FACT = "fact"
    #: 承诺（用户或顾问作出的承诺）
    COMMITMENT = "commitment"
    #: 沟通偏好（称呼 / 渠道 / 时段 …）
    PREFERENCE = "preference"
    #: 约束（风险承受边界 / 合规限制 …）
    CONSTRAINT = "constraint"
    #: 目标（投资目标 / 收益预期 …）
    GOAL = "goal"
    #: 关系（家庭成员 / 关联账户 …）
    RELATIONSHIP = "relationship"
    #: 状态（生命周期阶段 / 信任度等易变状态）
    STATE = "state"


class FactScope(str, Enum):
    """事实作用域。"""

    #: 仅当前会话线程有效
    THREAD = "thread"
    #: 用户级（persona_id + fans_id，默认）
    USER = "user"
    #: 账号级（同一运营账号下的全部粉丝）
    ACCOUNT = "account"
    #: 部门级（部门偏好学习产出）
    DEPARTMENT = "department"
    #: 全局（产品 / 合规口径等全租户共享）
    GLOBAL = "global"


class FactStatus(str, Enum):
    """事实生命周期状态（str 枚举，遵循 `01` 篇 §十三 状态用 str 的约定）。"""

    ACTIVE = "active"
    #: 已被新版本取代（superseded_by 指向新版本）
    SUPERSEDED = "superseded"
    #: 被显式撤回（DELETE 操作 —— 软删除，留痕）
    RETRACTED = "retracted"
    #: 衰减过期（decay_score < 0.1，不删 —— `01` 篇 §十二）
    EXPIRED = "expired"


class FactOperation(str, Enum):
    """事实操作语义。"""

    ADD = "add"
    UPDATE = "update"
    DELETE = "delete"


class FactEntity(BaseModel):
    """统一事实实体。

    Attributes:
        fact_id: 主键（``fact-<hex>``）
        persona_id / fans_id: 主体（与用户身份模型一致）
        fact_type: 类型（7 类枚举，取代「表名即类型」）
        fact_key: 谓词键（在原 user_facts 中是自由字符串，保留兼容）
        fact_value: 值（DELETE 操作时可为空）
        scope: 作用域
        status: 生命周期状态
        version: 版本号（同一 fact_key 每次取代 +1）
        superseded_by: 取代本版本的新版本 fact_id（审计链）
        confidence: 置信度
        mention_count: 累计提及次数（同值重复提及才累积）
        decay_score: 最近一次计算出的衰减分（查询时刷新落库，可过滤）
    """

    model_config = ConfigDict(extra="ignore")

    fact_id: str = Field(default_factory=lambda: f"fact-{uuid.uuid4().hex[:16]}")
    persona_id: str = Field(..., description="逻辑人设 ID")
    fans_id: str = Field(..., description="粉丝 ID")
    fact_type: FactType = Field(default=FactType.FACT)
    fact_key: str = Field(..., description="谓词键（兼容原 user_facts 自由字符串）")
    fact_value: str = Field(default="", description="事实值")
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    scope: FactScope = Field(default=FactScope.USER)
    status: FactStatus = Field(default=FactStatus.ACTIVE)
    version: int = Field(default=1, ge=1)
    superseded_by: Optional[str] = Field(default=None)
    mention_count: int = Field(default=1, ge=0)
    decay_score: float = Field(default=0.0, ge=0.0)
    source: Optional[str] = Field(default=None, description="来源（session/操作者）")
    last_mentioned_at: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc)
    )
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> Dict[str, Any]:
        return self.model_dump(mode="json")
