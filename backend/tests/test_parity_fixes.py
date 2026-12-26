"""整合前后比对差异修复的回归测试。"""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace

import pytest
from fastapi import WebSocketDisconnect

from app.api import ws as ws_module
from app.modules.sales import service as sales
from app.modules.service import llm_tasks as service_llm_tasks
from app.shared import llm_tasks
from app.shared.errors import DomainError


@dataclass
class _Usage:
    provider: str = "stub"
    model: str = "stub-model"
    input_tokens: int = 10
    output_tokens: int = 5
    latency_ms: float = 1.0


def test_mask_contact_text_masks_phone_and_email_without_touching_ids():
    text = "客户手机号 13812345678 / +86 139-0000-1234，邮箱 customer@example.com，订单 SO20261212001"
    masked = sales.mask_contact_text(text)
    assert "13812345678" not in masked
    assert "138****5678" in masked
    assert "139****1234" in masked
    assert "c***@example.com" in masked
    assert "customer@example.com" not in masked
    assert "SO20261212001" in masked


def test_mask_candidate_and_message_views_are_copy_on_write():
    candidate = {"content": "请拨打 13812345678 或联系 a@b.com", "edited_content": None}
    masked_c = sales.mask_candidate_view(candidate)
    assert masked_c["content"] == "请拨打 138****5678 或联系 a***@b.com"
    assert candidate["content"] == "请拨打 13812345678 或联系 a@b.com"

    message = {"type": "user_message", "content": "我的邮箱是 liming@test.org"}
    masked_m = sales.mask_message_view(message)
    assert masked_m["content"] == "我的邮箱是 l***@test.org"
    assert message["content"] == "我的邮箱是 liming@test.org"


def test_service_requires_human_rules():
    assert service_llm_tasks.service_requires_human("请问支持7天无理由退货吗？", "refund", True) is False
    assert service_llm_tasks.service_requires_human("退货流程是什么？", "refund", False) is False
    assert service_llm_tasks.service_requires_human("怎么投诉？", "general", False) is False
    assert service_llm_tasks.service_requires_human("我要投诉你们，转人工！", "complaint", False) is True
    assert service_llm_tasks.service_requires_human("退款一直不到账", "refund", False) is True
    assert service_llm_tasks.service_requires_human("找真人客服", "general", False) is True


@pytest.mark.asyncio
async def test_analyze_intent_separates_sales_and_service_domains(monkeypatch):
    captured = {}

    async def _fake_chat_json(scene: str, messages: list[dict[str, str]], max_tokens: int):
        captured["system"] = messages[0]["content"]
        return {
            "primary_intent": "refund",
            "confidence": 0.92,
            "requires_human": True,
            "risk_level": "high",
            "extracted_facts": [],
        }, _Usage()

    monkeypatch.setattr(
        llm_tasks.llm_core,
        "get_gateway",
        lambda: SimpleNamespace(chat_json=_fake_chat_json),
    )

    query = "请问支持7天无理由退货吗？退货流程是什么？"
    sales_result = await llm_tasks.analyze_intent(text=query, account_id="u1", history="", memory_context="")
    assert sales_result["need_human"] is True
    assert "销售意图分析师" in captured["system"]

    service_result = await llm_tasks.analyze_intent(
        text=query, account_id="u1", history="", memory_context="", domain="service"
    )
    assert service_result["need_human"] is False
    assert "客服意图分析师" in captured["system"]

    escalation = await llm_tasks.analyze_intent(
        text="我要投诉，马上转人工", account_id="u1", history="", memory_context="", domain="service"
    )
    assert escalation["need_human"] is True


@pytest.mark.asyncio
async def test_set_presence_accepts_four_states_and_bool(monkeypatch):
    from app.modules.service import service


    seen = []

    async def _fake_pool_presence(agent_id: str, status: str):
        if status not in {"online", "busy", "away", "offline"}:
            raise DomainError("VALIDATION_ERROR", "非法的在线状态", 422)
        seen.append(status)
        return {"agent_id": agent_id, "presence": status}

    monkeypatch.setattr(service.pool_service, "set_presence", _fake_pool_presence)
    account = SimpleNamespace(id="acc_agent")

    await service.set_presence(account, status="away")
    await service.set_presence(account, online=False)
    await service.set_presence(account)
    assert seen == ["away", "offline", "online"]

    with pytest.raises(DomainError):
        await service.set_presence(account, status="invalid")


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_type", [WebSocketDisconnect, ws_module.WebSocketDisconnected])
async def test_ws_safe_call_propagates_disconnect_without_sending(exc_type):
    async def _disconnected(*args):
        raise exc_type("closed")

    sent = []

    async def _send(*args):
        sent.append(args)

    monkeypatch_send = ws_module.manager.send
    ws_module.manager.send = _send
    try:
        with pytest.raises(exc_type):
            await ws_module.safe_call(SimpleNamespace(), _disconnected)
        assert sent == []
    finally:
        ws_module.manager.send = monkeypatch_send


def test_ahocorasick_dependency_installed():
    import ahocorasick

    automaton = ahocorasick.Automaton()
    automaton.add_word("敏感词", ("敏感词",))
    automaton.make_automaton()
    assert list(automaton.iter("包含敏感词的文本"))
