"""图像分析工具化与对话嵌入测试（模拟视觉模型，不依赖外部视觉配额）。"""

from __future__ import annotations

import base64
import io
import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import UploadFile
from PIL import Image
from sqlalchemy import delete

from app.api.user import _analyze_chat_upload
from app.bootstrap.models import Account, Order
from app.modules.sales import service as sales_svc
from app.modules.vision.pipeline.agents.extractor import _build_messages
from app.platform.operations.tools import execute_tool
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _png_bytes(unique: str = "") -> bytes:
    from PIL import ImageDraw

    img = Image.new("RGB", (320, 100), "white")
    ImageDraw.Draw(img).text((10, 40), unique or uuid.uuid4().hex, fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


async def _async_val(value):
    return value


def test_shopping_prompt_loaded():
    messages = _build_messages(["data:image/png;base64,AAAA"], {"user_text": "帮我看下订单"})
    text = messages[0]["content"][-1]["text"]
    assert "电商购物场景" in text
    assert "scene_type" in text and "after_sales" in text
    assert "帮我看下订单" in text


@pytest.mark.asyncio
async def test_analyze_image_tool_returns_fields_and_order_context(monkeypatch):
    username = f"vtool_{uuid.uuid4().hex[:8]}"
    order_no = f"SO{uuid.uuid4().hex[:12].upper()}"
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(username=username, password_hash="x", roles=["user"], primary_role="user", display_name="工具测试")
            db.add(account)
            await db.flush()
            account_id = account.id
            order = Order(order_no=order_no, account_id=account_id, status="shipped", total_amount=Decimal("399.00"), pay_amount=Decimal("399.00"), logistics_no="SF999")
            db.add(order)
    caller = SimpleNamespace(id=account_id, primary_role="user")

    async def fake_chat(self, *, scene, messages, **kwargs):
        assert scene == "image_extract"
        return SimpleNamespace(
            text='{"scene_type":"logistics","order_no":"' + order_no + '","tracking_no":"SF999","amount":399,"description":"机械键盘已发货，快递单号 SF999","reply_points":["告知物流单号"]}',
            model="fake-vl",
        )

    from app.shared.llm import LLMGateway

    monkeypatch.setattr(LLMGateway, "chat", fake_chat)
    try:
        res = await execute_tool(
            "analyze_image",
            {"data_base64": base64.b64encode(_png_bytes(order_no)).decode(), "user_text": "我的键盘到哪了"},
            caller,
        )
        analysis = res["analysis"]
        assert analysis["scene_type"] == "logistics"
        assert analysis["tracking_no"] == "SF999"
        assert res["order_context"]["found"] is True
        assert res["order_context"]["status_label"] == "已发货"
        assert "tradeInfo" not in res and "isBusiness" not in res
    finally:
        from app.modules.vision.pipeline import repository

        if res.get("messageId"):
            await repository.delete_everywhere(res["messageId"])
        async with SessionLocal() as db:
            await db.execute(delete(Order).where(Order.order_no == order_no))
            await db.execute(delete(Account).where(Account.username == username))
            await db.commit()


@pytest.mark.asyncio
async def test_chat_upload_invokes_tool_and_injects_graph_state(monkeypatch):
    from app.modules.vision import service as vision_svc

    account = Account(id=f"acc_{uuid.uuid4().hex[:8]}", username="u", primary_role="user", roles=["user"])
    captured: dict = {}

    async def fake_tool(name, args, acct):
        assert name == "analyze_image" and args["file_path"]
        return {
            "analysis": {
                "scene_type": "after_sales",
                "description": "机械键盘键帽破损",
                "order_no": "SO20261219001",
                "amount": 399.0,
                "currency": "人民币",
                "issue_type": "商品破损",
                "urgency": "high",
                "ocr_text": "订单号 SO20261219001",
                "reply_points": ["安抚用户并协助退款"],
            },
            "order_context": {"found": True, "order_no": "SO20261219001", "status_label": "已发货", "pay_amount": 399.0},
            "extraction": {"elapsed_ms": 120},
        }

    async def fake_graph(state):
        captured["state"] = state
        return {"generated_answer": "已收到您的破损照片，订单已发货，马上为您办理退款", "intent": "refund", "risk_level": "high", "status": "pending_review"}

    monkeypatch.setattr("app.platform.operations.tools.execute_tool", fake_tool)
    monkeypatch.setattr(vision_svc, "analyze_common", lambda **kw: (_ for _ in ()).throw(AssertionError("不应直接调用")))
    async def _empty_ctx(*a, **kw):
        return ""

    async def _noop(*a, **kw):
        return None

    async def _phase(*a, **kw):
        return "INITIAL_CONVERSION"

    async def _transition(*a, **kw):
        return {"phase": "INITIAL_CONVERSION", "changed": False}

    async def _append_msg(thread_id, msg_type, content, **kw):
        return {"msg_id": "m1", "thread_id": thread_id, "type": msg_type, "content": content}

    thread = {"thread_id": f"customer:{account.id}", "account_id": account.id}
    monkeypatch.setattr(sales_svc, "sales_graph", SimpleNamespace(ainvoke=fake_graph))
    monkeypatch.setattr(sales_svc, "ensure_thread", lambda acct: _async_val(thread))
    monkeypatch.setattr(sales_svc, "append_sales_message", _append_msg)
    monkeypatch.setattr(sales_svc.phase_engine, "phase_of", _phase)
    monkeypatch.setattr(sales_svc.phase_engine, "record_transition", _transition)
    monkeypatch.setattr(sales_svc.memory, "context_for", _empty_ctx)
    monkeypatch.setattr(sales_svc.memory, "record_event", _noop)
    monkeypatch.setattr(sales_svc.memory, "apply_llm_facts", _noop)
    monkeypatch.setattr(sales_svc.memory, "refresh_summary", _noop)

    upload = UploadFile(filename="broken.png", file=io.BytesIO(_png_bytes()), headers={"content-type": "image/png"})
    analysis = await _analyze_chat_upload(account, upload, "键盘破了", ref_id=f"customer:{account.id}")
    assert analysis["scene_type"] == "after_sales"
    assert analysis["key_fields"]["order_status"] == "已发货"

    try:
        await sales_svc.send_sales_message(account, "键盘破了", image=analysis)
        state = captured["state"]
        assert state["image_analysis"]["scene_type"] == "after_sales"
        assert "商品破损" in state["text"]
        assert "已发货" in state["text"]
    finally:
        async with SessionLocal() as db:
            from app.bootstrap.models import SalesCandidate

            await db.execute(delete(SalesCandidate).where(SalesCandidate.account_id == account.id))
            await db.commit()


@pytest.mark.asyncio
async def test_chat_upload_degrades_when_vision_unavailable(monkeypatch):
    async def fail_tool(name, args, acct):
        raise DomainError("IMAGE_MODEL_UNAVAILABLE", "视觉模型暂不可用", 503)

    monkeypatch.setattr("app.platform.operations.tools.execute_tool", fail_tool)
    account = Account(id="u1", username="u", primary_role="user", roles=["user"])
    upload = UploadFile(filename="order.png", file=io.BytesIO(_png_bytes()), headers={"content-type": "image/png"})
    result = await _analyze_chat_upload(account, upload, "查订单", ref_id="customer:u1")
    assert result["analysis_error"] == "视觉模型暂不可用"
    assert result["url"].startswith("http")
