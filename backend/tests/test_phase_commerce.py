from __future__ import annotations

from app.modules.sales.guards.phase_profiles import ADVISORY_PROFILE, COMMERCE_PROFILE
from app.modules.sales.guards.phase_transition_guard import (
    TransitionContext,
    detect_phase_milestones,
    transition_phase,
)
from app.schemas.enums import SalesPhase


def test_commerce_greeting_and_price_progress_without_us_market():
    greeting = transition_phase(
        SalesPhase.ACQUISITION,
        SalesPhase.TRUST_BUILDING,
        TransitionContext(completed_actions={}, primary_intent="greeting", role_type="PRIMARY_ADVISOR"),
        profile=COMMERCE_PROFILE,
    )
    assert greeting.allowed and greeting.phase == SalesPhase.TRUST_BUILDING

    price = transition_phase(
        SalesPhase.TRUST_BUILDING,
        SalesPhase.INITIAL_CONVERSION,
        TransitionContext(completed_actions={"trial_or_quote_requested": True}, primary_intent="price", role_type="PRIMARY_ADVISOR"),
        profile=COMMERCE_PROFILE,
    )
    assert price.allowed and price.phase == SalesPhase.INITIAL_CONVERSION


def test_commerce_high_stakes_and_retention():
    high = transition_phase(
        SalesPhase.VALUE_EXPANSION,
        SalesPhase.HIGH_STAKES,
        TransitionContext(completed_actions={}, primary_intent="complaint", role_type="PRIMARY_ADVISOR"),
        profile=COMMERCE_PROFILE,
    )
    assert high.allowed and high.phase == SalesPhase.HIGH_STAKES

    retention = transition_phase(
        SalesPhase.TRUST_BUILDING,
        SalesPhase.RETENTION,
        TransitionContext(completed_actions={}, primary_intent="renewal", role_type="PRIMARY_ADVISOR"),
        profile=COMMERCE_PROFILE,
    )
    assert retention.allowed and retention.phase == SalesPhase.RETENTION


def test_advisory_profile_still_enforces_us_market_gate():
    blocked = transition_phase(
        SalesPhase.ACQUISITION,
        SalesPhase.INITIAL_CONVERSION,
        TransitionContext(completed_actions={}, primary_intent="price", role_type="PRIMARY_ADVISOR"),
        profile=ADVISORY_PROFILE,
    )
    assert not blocked.allowed and blocked.kind == "acquisition_exit"

    allowed = transition_phase(
        SalesPhase.ACQUISITION,
        SalesPhase.INITIAL_CONVERSION,
        TransitionContext(
            completed_actions={"us_market_positioned": True, "investment_experience_asked": True},
            primary_intent="purchase",
            role_type="PRIMARY_ADVISOR",
        ),
        profile=ADVISORY_PROFILE,
    )
    assert allowed.allowed and allowed.phase == SalesPhase.INITIAL_CONVERSION


def test_detect_commerce_milestones_and_persisted_image():
    milestones = detect_phase_milestones([
        {"type": "user_message", "content": "我们 20 人团队预算 2000 元，想试用并要报价"},
        {"type": "image_message", "content": "订单截图", "attachments": [{"url": "http://x/y.png"}]},
    ], SalesPhase.INITIAL_CONVERSION)
    assert milestones["budget_confirmed"] is True
    assert milestones["use_case_confirmed"] is True
    assert milestones["trial_or_quote_requested"] is True
    assert milestones["first_trade_confirmed"] is True


def test_default_allowed_edges_include_retention_except_acquisition():
    from app.modules.sales import phase


    assert "RETENTION" in phase.allowed_next("TRUST_BUILDING")
    assert "RETENTION" not in phase.allowed_next("ACQUISITION")
