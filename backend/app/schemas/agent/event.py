"""情景记忆的事件契约。

为什么需要契约
--------------
改造前全仓 ``event_store`` / ``EventStore`` / ``episodic`` / ``情景记忆`` **0 命中**：

* Milvus ``user_memory`` 里的 ``:session:`` / ``:segment:`` chunk 承担了
  "可语义召回的过去片段"职责 —— 但那是**向量片段**，不是**事件**：
  回答不了"上周三到底发生了什么""这条回复之前用户问过什么"；
* 没有 Event 契约 → 各处写记忆的字段各写各的，无法按时间线回放；
* 没有 TTL → 事件要么不写，要么永不过期。

本模块定义最小契约：

* :class:`EventRole` —— 事件来源方；
* :class:`Event` —— 单条事件（幂等键 / 线程 / 角色 / 类型 / 内容 / 时间线序号）。
"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, Optional

from pydantic import BaseModel, ConfigDict, Field


class EventRole(str, Enum):
    """事件来源方。"""

    #: 客户（用户）
    CUSTOMER = "customer"
    #: 坐席 / 顾问（AI 或人工）
    ADVISOR = "advisor"
    #: 编排 / 工作流
    AGENT = "agent"
    #: 工具调用
    TOOL = "tool"
    #: 系统内部（记忆抽取、阶段推进等）
    SYSTEM = "system"


class EventKind(str, Enum):
    """事件类型。"""

    MESSAGE = "message"
    DECISION = "decision"
    TOOL_CALL = "tool_call"
    PHASE_CHANGE = "phase_change"
    MEMORY = "memory"
    SYSTEM = "system"


class Event(BaseModel):
    """一条情景记忆事件。

    Attributes:
        event_id: 幂等键（同一 event_id 重复写入只留一条）
        thread_id: 所属会话线程
        role: 来源方
        kind: 事件类型
        content: 文本内容
        metadata: 附加信息（阶段、候选 ID、工具名等）
        timestamp: 发生时间（UTC）
        seq: 时间线序号（同一线程内单调递增）
    """

    model_config = ConfigDict(extra="allow")

    event_id: str = Field(default_factory=lambda: f"evt-{uuid.uuid4().hex[:16]}")
    thread_id: str = Field(..., min_length=1, description="会话线程 ID")
    role: EventRole = Field(default=EventRole.SYSTEM, description="来源方")
    kind: EventKind = Field(default=EventKind.SYSTEM, description="事件类型")
    content: str = Field(default="", description="事件内容")
    metadata: Dict[str, Any] = Field(default_factory=dict, description="附加信息")
    timestamp: datetime = Field(
        default_factory=lambda: datetime.now(timezone.utc),
        description="发生时间（UTC）",
    )
    seq: int = Field(default=0, description="时间线序号（线程内单调递增）")

    def to_dict(self) -> Dict[str, Any]:
        payload = self.model_dump(mode="json")
        return payload

    @classmethod
    def from_dict(cls, raw: Dict[str, Any]) -> "Event":
        data = dict(raw or {})
        # Redis Stream 的字段值都是字符串
        for key in ("content", "event_id", "thread_id"):
            if isinstance(data.get(key), bytes):
                data[key] = data[key].decode("utf-8", errors="ignore")
        role = data.get("role")
        if isinstance(role, str) and role not in {r.value for r in EventRole}:
            data["role"] = EventRole.SYSTEM
        kind = data.get("kind")
        if isinstance(kind, str) and kind not in {k.value for k in EventKind}:
            data["kind"] = EventKind.SYSTEM
        metadata = data.get("metadata")
        if isinstance(metadata, str):
            import json

            try:
                data["metadata"] = json.loads(metadata)
            except (TypeError, ValueError):
                data["metadata"] = {}
        if not isinstance(data.get("metadata"), dict):
            data["metadata"] = {}
        return cls(**data)


def new_event(
    thread_id: str,
    role: EventRole | str = EventRole.SYSTEM,
    kind: EventKind | str = EventKind.SYSTEM,
    content: str = "",
    *,
    metadata: Optional[Dict[str, Any]] = None,
    event_id: Optional[str] = None,
    seq: int = 0,
) -> Event:
    """构造一条事件（``role`` / ``kind`` 允许传字符串）。"""
    role_value = role if isinstance(role, EventRole) else EventRole(str(role))
    kind_value = kind if isinstance(kind, EventKind) else EventKind(str(kind))
    return Event(
        thread_id=thread_id,
        role=role_value,
        kind=kind_value,
        content=content,
        metadata=dict(metadata or {}),
        event_id=event_id or f"evt-{uuid.uuid4().hex[:16]}",
        seq=seq,
    )


__all__ = ["Event", "EventKind", "EventRole", "new_event"]
