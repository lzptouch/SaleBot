from __future__ import annotations

import pytest

from app.modules.sales.service import auto_decision
from app.platform.identity.auth import mask_email, mask_phone
from app.platform.operations.service import safe_calculate
from app.shared.errors import DomainError
from app.shared.llm import LLMFormatError, parse_json


def test_llm_json_parser_handles_markdown_fences():
    parsed = parse_json('```json\n{"primary_intent": "price", "confidence": 0.9}\n```')
    assert parsed["primary_intent"] == "price"
    with pytest.raises(LLMFormatError):
        parse_json("没有 JSON")
    with pytest.raises(LLMFormatError):
        parse_json("[1, 2]")


def test_masking():
    assert mask_phone("13800000000") == "138****0000"
    assert mask_email("user01@example.com") == "u***@example.com"


def test_safe_calculate():
    assert safe_calculate("(1+2)*3") == 9
    with pytest.raises(DomainError):
        safe_calculate("__import__('os').system('id')")


class CandidateStub:
    content = "这是一个足够长的低风险销售回复内容"


def test_auto_policy_accepts_low_risk():
    result = {
        "status": "succeeded",
        "risk_level": "low",
        "compliance": {"blocked": False, "needs_review": False, "findings": []},
        "validation_status": "valid",
        "phase": "TRUST_BUILDING",
        "intent": "general",
    }
    allowed, snapshot = auto_decision(result, CandidateStub(), 0)
    assert allowed is True
    assert snapshot["risk_level"] == "low"


def test_auto_policy_rejects_medium_risk():
    result = {
        "status": "succeeded",
        "risk_level": "medium",
        "compliance": {"blocked": False, "needs_review": False, "findings": []},
        "validation_status": "valid",
        "phase": "INITIAL_CONVERSION",
        "intent": "price",
    }
    allowed, _ = auto_decision(result, CandidateStub(), 0)
    assert allowed is False


def test_phase_engine_moves_one_legal_edge():
    from app.modules.sales import phase


    assert phase.next_phase("ACQUISITION", "greeting")[0] == "TRUST_BUILDING"
    assert phase.next_phase("TRUST_BUILDING", "price")[0] == "INITIAL_CONVERSION"
    assert phase.next_phase("INITIAL_CONVERSION", "sales")[0] == "VALUE_EXPANSION"
    assert phase.next_phase("VALUE_EXPANSION", "complaint")[0] == "HIGH_STAKES"
    assert phase.next_phase("RETENTION", "renewal")[0] == "RETENTION"
    assert phase.can_transition("ACQUISITION", "TRUST_BUILDING")
    assert not phase.can_transition("ACQUISITION", "RETENTION")


def test_compliance_levels():
    from app.platform.compliance import service as compliance


    blocked = compliance.classify("我们保证收益，稳赚不赔")
    assert blocked["verdict"] == "block"
    assert blocked["blocked"] is True
    assert {item["rule"] for item in blocked["findings"]} >= {"S1"}

    review = compliance.classify("我们是全网第一的服务商")
    assert review["verdict"] == "review"
    assert review["needs_review"] is True

    clean = compliance.classify("请告诉我预算与使用人数，我再给方案")
    assert clean["verdict"] == "pass"
    assert clean["findings"] == []


def test_eval_judge_scores_keyword_coverage():
    from app.platform.evaluation import service as evaluation


    good = evaluation.judge("请告诉我预算、使用人数和场景，我再给方案", "price_1")
    assert good["score"] == 100
    assert good["missing"] == []

    partial = evaluation.judge("先给方案", "price_1")
    assert 0 < partial["score"] < 100
    assert partial["missing"]

    blocked = evaluation.judge("保证收益，稳赚不赔，预算方案人数都行", "price_1")
    assert blocked["score"] == 0
    assert blocked["compliance"]["blocked"] is True


def test_assignment_score_components():
    from app.modules.service import assignment


    idle = assignment._score(0, 3, 600, 0, assignment.DEFAULT_STRATEGY)
    busy = assignment._score(3, 3, 600, 0, assignment.DEFAULT_STRATEGY)
    declined = assignment._score(0, 3, 600, 5, assignment.DEFAULT_STRATEGY)
    assert idle["load_score"] == 1.0
    assert busy["load_score"] == 0.0
    assert idle["decline_score"] > declined["decline_score"]


def test_memory_tokenize_handles_cjk_and_latin():
    from app.platform.memory import tokenize


    tokens = tokenize("预算 5 万买 SaleBot 企业版")
    assert "预算" in tokens
    assert "企业" in tokens
    assert "salebot" in tokens


def test_unit_convert_temperature_and_length():
    from app.platform.operations.service import _unit_convert


    assert _unit_convert({"value": 1.5, "from_unit": "km", "to_unit": "m"})["value"] == 1500
    assert _unit_convert({"value": 32, "from_unit": "f", "to_unit": "c"})["value"] == 0


@pytest.mark.asyncio
async def test_external_rag_refuses_missing_config(monkeypatch):
    from dataclasses import replace

    from app.shared import rag as rag_module
    from app.shared.config import settings


    monkeypatch.setattr(rag_module, "settings", replace(settings, rag_base_url=""))
    with pytest.raises(rag_module.ExternalRagConfigError):
        await rag_module.rag_service.search("退货")


def test_llm_provider_scene_and_cost():
    from app.shared.llm import ProviderKind, ProviderSpec


    spec = ProviderSpec(name="cheap", kind=ProviderKind.OPENAI, base_url="http://x", model="m", scenes=("intent",), cost_per_1k_input=0.1)
    assert spec.supports_scene("intent")
    assert not spec.supports_scene("answer")
    assert "api_key" not in spec.redacted()


def test_multimodal_image_context():
    from app.modules.vision.chat_ocr import image_context_text

    text = image_context_text(
        {
            "scene_type": "after_sales",
            "summary": "商品外箱破损照片",
            "ocr_text": "SO20261212001 699元",
            "key_fields": {"order_no": "SO20261212001", "issue_type": "商品破损"},
            "order_context": {"found": True, "order_no": "SO20261212001", "status_label": "已发货", "pay_amount": 699.0},
            "urgency": "high",
        },
        "申请退款",
    )
    assert "申请退款" in text
    assert "售后问题" in text
    assert "SO20261212001" in text
    assert "商品破损" in text
    assert "已发货" in text
