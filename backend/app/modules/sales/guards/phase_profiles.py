"""销售阶段行业配置：默认商品销售（commerce），保留原美股投顾（advisory）可选。"""

from __future__ import annotations

from dataclasses import dataclass

from app.shared.config import settings


@dataclass(frozen=True)
class PhaseProfile:
    name: str
    yaml_subdir: str
    acquisition_exit_required: bool
    conversion_intents: frozenset[str]
    conversion_action: str
    expansion_action: str
    high_stakes_intents: frozenset[str]
    retention_intents: frozenset[str]


COMMERCE_PROFILE = PhaseProfile(
    name="commerce",
    yaml_subdir="commerce",
    acquisition_exit_required=False,
    conversion_intents=frozenset({"purchase", "price", "trial", "renewal"}),
    conversion_action="trial_or_quote_requested",
    expansion_action="order_paid",
    high_stakes_intents=frozenset({"complaint", "refund", "human", "legal"}),
    retention_intents=frozenset({"renewal"}),
)

ADVISORY_PROFILE = PhaseProfile(
    name="advisory",
    yaml_subdir="private_chat",
    acquisition_exit_required=True,
    conversion_intents=frozenset({"ready_to_activate", "purchase"}),
    conversion_action="execution_readiness",
    expansion_action="first_trade_confirmed",
    high_stakes_intents=frozenset(),
    retention_intents=frozenset({"complaint"}),
)


def get_phase_profile(name: str | None = None) -> PhaseProfile:
    profile_name = (name or settings.business_profile or "commerce").strip().lower()
    if profile_name == "advisory":
        return ADVISORY_PROFILE
    return COMMERCE_PROFILE
