"""图像识别域单元测试（不连真实数据库/Redis/LLM）。"""

from __future__ import annotations

import asyncio
import time

import pytest

from app.modules.vision.pipeline.agents.common import (
    normalize_brief_result,
    strip_reasoning,
    try_parse_json,
)
from app.modules.vision.pipeline.content_key import build_image_id, is_multi_image_id, parse_image_count
from app.modules.vision.pipeline.gate import should_persist_request_result
from app.modules.vision.pipeline.preprocess import detect_mime
from app.modules.vision.pipeline.singleflight import run_singleflight
from app.modules.vision.pipeline.validators import validate_output_payload
from app.modules.vision.service import _check_persist_gate
from app.schemas.image import (
    OUTPUT_FIELDS,
    ImageAnalysisUpdateRequest,
    ImageUrlRequest,
    PerImageResult,
)
from app.shared.deadline import wait_budget

# ---------- 内容键 ----------


def test_single_image_id_is_md5():
    key, md5s, multi = build_image_id(["a" * 32])
    assert key == "a" * 32 and not multi and parse_image_count(key) == 1


def test_multi_image_id_is_order_independent():
    k1, _, m1 = build_image_id(["1" * 32, "2" * 32])
    k2, _, _ = build_image_id(["2" * 32, "1" * 32])
    assert k1 == k2 and m1 and is_multi_image_id(k1) and parse_image_count(k1) == 2


def test_multi_image_id_matches_source_formula():
    k, _, _ = build_image_id(["0" * 31 + "1", "0" * 31 + "3"])
    assert k == "m_2_" + "0" * 31 + "2"


def test_degraded_key_when_any_md5_missing():
    key, clean, _ = build_image_id(["a" * 32, ""], request_id=42)
    assert key == "req-42" and clean == ["a" * 32]
    ok, reason = _check_persist_gate([], None, key)
    assert not ok and reason == "degraded_key"


def test_parse_image_count_unrecognized():
    assert parse_image_count("not-a-key") is None


# ---------- 购物场景输出校验 ----------


def test_r1_none_passes():
    assert validate_output_payload(None) is None


def test_validate_empty_payload_rejected():
    assert validate_output_payload({"description": "  "}) is None


def test_validate_shopping_payload_normalized():
    out = validate_output_payload({
        "scene_type": "order",
        "order_no": "SO20261219001",
        "amount": "699.00",
        "description": "订单截图，含 SaleBot 标准版",
    })
    assert out["scene_type"] == "order"
    assert out["order_no"] == "SO20261219001"
    assert out["amount"] == 699.0
    assert out["currency"] == "人民币"
    assert out["urgency"] == "normal"


def test_normalize_brief_result_aliases():
    out = normalize_brief_result({"type": "logistics", "target": "机械键盘", "logistics_no": "SF123456", "total_amount": 399})
    assert out["scene_type"] == "logistics"
    assert out["product_name"] == "机械键盘"
    assert out["tracking_no"] == "SF123456"
    assert out["amount"] == 399
    assert set(out.keys()) == set(OUTPUT_FIELDS)


def test_strip_reasoning_closed():
    assert strip_reasoning('<think>{"a":1}</think>\n{"ok":true}') == '{"ok":true}'


def test_strip_reasoning_unclosed_drops_tail():
    assert strip_reasoning("{\"ok\":true}<think>思考中未闭合") == '{"ok":true}'


def test_try_parse_json_truncated_repair():
    raw = '{"scene_type":"order","order_no":"SO20261219001"'
    parsed = try_parse_json(raw)
    assert parsed["scene_type"] == "order" and parsed["order_no"] == "SO20261219001"


# ---------- 落库闸门（无分类） ----------


def test_gate_no_valid_result():
    ok, reason = should_persist_request_result([PerImageResult(index=0, image_id="k", error="timeout")], None)
    assert not ok and reason == "no_valid_result"


def test_gate_extract_failed():
    r = PerImageResult(index=0, image_id="k")
    ok, reason = _check_persist_gate([r], None, "a" * 32)
    assert not ok and reason == "extract_failed"


def test_gate_passes_valid_analysis():
    r = PerImageResult(index=0, image_id="k")
    ok, _ = _check_persist_gate([r], {"scene_type": "order", "order_no": "SO1"}, "a" * 32)
    assert ok


# ---------- 工具注册与图结构（无分类/无审核） ----------


def test_analyze_image_tool_registered():
    from app.platform.operations.tools import REGISTRY

    spec = REGISTRY["analyze_image"]
    assert "user" in spec.roles and "agent" in spec.roles
    assert "file_path" in spec.optional


def test_workflow_graph_has_no_classify_node():
    from app.modules.vision.pipeline.graph import build_graph

    nodes = set(build_graph().compile().get_graph().nodes.keys()) - {"__start__", "__end__"}
    assert nodes == {"preprocess", "content_key", "aggregate"}


def test_image_review_model_removed():
    from app.shared.db import Base

    assert "image_reviewed" not in Base.metadata.tables
    assert "is_business" not in Base.metadata.tables["image_analysis"].columns


# ---------- 单飞 ----------


@pytest.mark.asyncio
async def test_singleflight_merges_concurrent_calls():
    calls = 0

    async def work():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0.05)
        return {"ok": 1}

    r1, r2 = await asyncio.gather(run_singleflight("k-merge", work), run_singleflight("k-merge", work))
    assert calls == 1 and r1 == ({"ok": 1}, False) and r2 == ({"ok": 1}, True)


@pytest.mark.asyncio
async def test_singleflight_follower_retries_when_leader_fails():
    calls = 0

    async def work():
        nonlocal calls
        calls += 1
        if calls == 1:
            await asyncio.sleep(0.03)
            raise RuntimeError("boom")
        return {"ok": 2}

    results = await asyncio.gather(run_singleflight("k-retry", work), run_singleflight("k-retry", work), return_exceptions=True)
    assert isinstance(results[0], RuntimeError) and results[1] == ({"ok": 2}, False) and calls == 2


@pytest.mark.asyncio
async def test_singleflight_bypass():
    _, reused = await run_singleflight("k-bypass", lambda: asyncio.sleep(0, result=1), bypass=True)
    assert reused is False


# ---------- deadline / 预处理 / Schema ----------


def test_wait_budget_caps_and_floor():
    now = time.monotonic()
    assert wait_budget(now + 5, 30) == pytest.approx(5, abs=0.1)
    assert wait_budget(now - 1, 30) == 0.5
    assert wait_budget(None, 30) == 30


def test_detect_mime():
    png = b"\x89PNG\r\n\x1a\nxxxx"
    assert detect_mime(png) == "image/png"


def test_schema_url_requires_source():
    with pytest.raises(ValueError):
        ImageUrlRequest()


def test_schema_update_forbids_is_business():
    with pytest.raises(ValueError):
        ImageAnalysisUpdateRequest.model_validate({"is_business": True, "description": "hack"})
