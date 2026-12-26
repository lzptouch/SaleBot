"""A→P→E→V 阶段事件契约（§八 T32-3 / `07` 篇 F23）。

## 为什么不是三个新 ``type``

`02` 篇 §4.3 原本列了三个未实现事件：``requirement_analysis`` /
``plan_generated`` / ``step_progress``。照字面实现会得到三个 WS ``type``，
前端三个 ``case``，将来加 V 阶段又要加一个 —— 每加一个阶段都改一次协议。

这里收敛成**一个** ``type="phase_event"`` + ``phase`` 枚举。理由与 T32-1
把 22 个 router 的版本号收到 `VERSION_POLICIES` 是同一个：**枚举值是可扩展的，
消息类型不是**。三个 payload 的语义全部保留（见下 ``data`` 约定），
只是不再各占一个分支。

## 为什么 E 阶段不新增事件

``step_progress`` 的语义是"第 N 步在跑/完成"，而本项目一轮 run 的「步」
就是图节点 —— `trace_step`（`schemas/agent/trace.py`）已经在逐节点推送
``running`` / ``done`` / ``error`` 并带耗时，前端 `TraceVisualizer` 已在渲染。
再发一套 ``step_progress`` 就是同一件事的第二条通道，只会让"哪个才是真的"
变成新的排查问题。所以：

============================  ==========================================
阶段                          承载事件
============================  ==========================================
A ``requirement_analysis``    ``phase_event``（本模块）
P ``plan_generated``          ``phase_event``（本模块）
E ``step_progress``           ``trace_step``（既有，**不重复造**）
V ``verification``            ``phase_event``（本模块）
============================  ==========================================

## data 的纪律

``data`` 只放**标量摘要**（意图名、路由目标、校验结论、计数），
绝不放消息正文、候选文本、客户画像内容。原因有两条：

1. 这条通道会投递到浏览器，正文一旦进来就成了数据出口，需要重新审一遍隐私边界；
2. 阶段事件的价值是"让它看起来在做什么"，不是"把结果提前泄一遍"。

所有字段都是**可缺省**的 —— 取不到就不放这个键，前端按"未知"渲染。
宁可少显示一格，也不要为了填满 UI 去编一个值。
"""

from __future__ import annotations

from enum import Enum
from typing import Dict

__all__ = [
    "AgentPhase",
    "PHASE_LABELS",
]


class AgentPhase(str, Enum):
    """四个阶段。取值即对外协议字段 ``phase``，不可随意改。"""

    #: A —— 需求分析：这段消息到底要什么、是不是触发事件
    ANALYSIS = "requirement_analysis"
    #: P —— 规划完成：本轮走哪条路径（是否检索、是否人工指导介入）
    PLAN = "plan_generated"
    #: E —— 执行：**由 ``trace_step`` 承载**，此处仅用于类型完整与前端归一
    EXECUTE = "step_progress"
    #: V —— 校验：护栏结论（通过 / 需纠正 / 失败）
    VERIFY = "verification"


#: 阶段中文名（前端直接渲染，避免前后端各写一份翻译）
PHASE_LABELS: Dict[str, str] = {
    AgentPhase.ANALYSIS.value: "需求分析",
    AgentPhase.PLAN.value: "计划生成",
    AgentPhase.EXECUTE.value: "执行",
    AgentPhase.VERIFY.value: "校验",
}


