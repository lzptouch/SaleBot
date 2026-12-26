"""阶段 2b 视觉通道统一测试：VisionClient 经 LLMGateway 完成调用与用量落库。"""

from __future__ import annotations

import base64

import pytest

from app.modules.vision.multimodal.vision_client import VisionClient
from app.shared import llm as llm_core
from app.shared.config import config


class _FakeResponse:
    status_code = 200
    text = ""

    def json(self):
        return {
            "choices": [{"message": {"content": '{"ocr_text": "订单金额 1999 元"}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 18},
        }


class _FakeHttp:
    is_closed = False

    def __init__(self):
        self.requests: list[dict] = []

    async def post(self, url, headers=None, json=None, timeout=None):
        self.requests.append({"url": url, "json": json})
        return _FakeResponse()

    async def aclose(self):
        self.is_closed = True


@pytest.mark.asyncio
async def test_vision_client_routes_through_gateway_and_records_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = llm_core.ProviderSpec(
        name="qwen-vl-test",
        kind=llm_core.ProviderKind.OPENAI,
        base_url="https://vl.example.com/v1",
        model="qwen3-vl-plus",
        api_key="sk-test",
        scenes=("vision_ocr",),
    )
    gateway = llm_core.LLMGateway(providers=[spec])
    fake_http = _FakeHttp()
    gateway._client = fake_http
    recorded: list[dict] = []

    async def _fake_insert(doc):
        recorded.append(doc)

    monkeypatch.setattr(llm_core, "collection", lambda name: type("C", (), {"insert_one": staticmethod(_fake_insert)})())
    monkeypatch.setattr(llm_core, "get_gateway", lambda: gateway)
    monkeypatch.setattr(config, "VISION_USE_GATEWAY", True)

    client = VisionClient()
    result = await client.describe("data:image/png;base64," + base64.b64encode(b"png").decode(), prompt="提取文字", schema={"type": "object"})

    assert result.error == ""
    assert result.parsed == {"ocr_text": "订单金额 1999 元"}
    assert fake_http.requests[0]["url"] == "https://vl.example.com/v1/chat/completions"
    assert fake_http.requests[0]["json"]["response_format"] == {"type": "json_object"}
    assert fake_http.requests[0]["json"]["messages"][0]["content"][0]["type"] == "image_url"
    assert len(recorded) == 1 and recorded[0]["scene"] == "vision_ocr" and recorded[0]["input_tokens"] == 120
