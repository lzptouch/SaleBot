"""Phase 2-6 注册表：Plan 模型与 YAML Pattern 顶键。"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import BaseModel

from app.schemas.enums import SalesPhase
from app.schemas.trust_building import (
    ConversionActionPlan,
    ExpansionPlan,
    HighStakesPlan,
    RetentionPlan,
    ValueProposition,
)

# 当前阶段之外最多再暴露两个可能推进到的阶段。窗口策略与阶段顺序同属注册表，
# 避免 Strategist 自己按枚举切片形成第二份阶段知识。
_PHASE_LOOKAHEAD = 2


def _phase_to_number(phase: SalesPhase) -> int:
    """SalesPhase 枚举 → Phase 数字（用于占位符正则）"""
    mapping = {
        SalesPhase.ACQUISITION: 1,
        SalesPhase.TRUST_BUILDING: 2,
        SalesPhase.INITIAL_CONVERSION: 3,
        SalesPhase.VALUE_EXPANSION: 4,
        SalesPhase.HIGH_STAKES: 5,
        SalesPhase.RETENTION: 6,
    }
    return mapping.get(phase, 0)


def _to_sales_phase(value) -> SalesPhase | None:
    """字符串/枚举 → SalesPhase 枚举"""
    if isinstance(value, SalesPhase):
        return value
    if isinstance(value, str):
        try:
            return SalesPhase(value)
        except ValueError:
            return None
    return None


@dataclass(frozen=True)
class PhaseConfig:
    """单个 Phase 的统一配置（不可变）"""

    phase: SalesPhase
    plan_model: type[BaseModel]
    patterns_block: str  # 阶段 YAML 顶键；空则用 advisor_action_patterns


@dataclass
class PhaseData:
    """单个 Phase 的运行时数据（写入/读取统一格式）"""

    strategy: str = ""
    plan_json: str = ""
    evidence_text: str = ""


_REGISTRY: dict[SalesPhase, PhaseConfig] = {
    # Phase 1（初步接触，建立基础信任）：与 phase_1_acquisition.yaml 的顶键
    # ``advisor_action_patterns`` 对齐；Plan 模型复用价值主张（Phase 1/2 同源）。
    # 改造前 ACQUISITION **未注册**，导致三处消费点行为不一致：
    #   ① phase_data_from_snapshot() 取到 None → 该阶段拿不到 PhaseData；
    #   ② strategy_analysis 的 `if target_phase in _REGISTRY` 整段跳过 Plan 填充；
    #   ③ phase_flow_engine 靠默认值兜底才没出错（默认值恰好对，掩盖了漏配）。
    SalesPhase.ACQUISITION: PhaseConfig(
        phase=SalesPhase.ACQUISITION,
        plan_model=ValueProposition,
        patterns_block="advisor_action_patterns",
    ),
    SalesPhase.TRUST_BUILDING: PhaseConfig(
        phase=SalesPhase.TRUST_BUILDING,
        plan_model=ValueProposition,
        patterns_block="advisor_trust_patterns",
    ),
    SalesPhase.INITIAL_CONVERSION: PhaseConfig(
        phase=SalesPhase.INITIAL_CONVERSION,
        plan_model=ConversionActionPlan,
        patterns_block="advisor_action_patterns",
    ),
    SalesPhase.VALUE_EXPANSION: PhaseConfig(
        phase=SalesPhase.VALUE_EXPANSION,
        plan_model=ExpansionPlan,
        patterns_block="advisor_expansion_patterns",
    ),
    SalesPhase.HIGH_STAKES: PhaseConfig(
        phase=SalesPhase.HIGH_STAKES,
        plan_model=HighStakesPlan,
        patterns_block="advisor_high_stakes_patterns",
    ),
    SalesPhase.RETENTION: PhaseConfig(
        phase=SalesPhase.RETENTION,
        plan_model=RetentionPlan,
        patterns_block="advisor_retention_patterns",
    ),
}


