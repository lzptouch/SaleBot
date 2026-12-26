from __future__ import annotations

from datetime import timedelta

import pytest

from app.modules.service import help_center, widget
from app.shared.db import utcnow
from app.shared.errors import DomainError


def test_widget_token_roundtrip_and_tamper():
    token = widget.issue_widget_token("visitor_123456")
    assert widget.verify_widget_token(token, "visitor_123456") is True
    assert widget.verify_widget_token(token + "x", "visitor_123456") is False
    assert widget.verify_widget_token(token, "other_visitor") is False


def test_visitor_id_validation():
    assert widget.validate_visitor_id("v_abc12345") == "v_abc12345"
    for bad in ("short", "bad id!", "x" * 70):
        with pytest.raises(DomainError):
            widget.validate_visitor_id(bad)


def test_help_slugify_and_sla_deadline():
    slug = help_center._slugify("如何查询订单物流？")
    assert slug.startswith("如何查询订单物流")
    policy = {"first_response_minutes": 10, "handoff_resolve_minutes": 60}
    deadline = help_center.first_response_deadline(policy)
    delta = (deadline - utcnow()).total_seconds()
    assert 8 * 60 < delta <= 10 * 60


@pytest.mark.asyncio
async def test_scan_sla_marks_handoff_and_ticket(monkeypatch):
    class FakeTask:
        id = "ho_1"
        domain = "service"
        ref_id = "sess_1"
        first_response_due_at = utcnow() - timedelta(minutes=1)
        sla_breached_at = None

    class FakeTicket:
        id = "tk_1"
        title = "超时工单"
        sla_breached_at = None

    class FakeResult:
        def __init__(self, rows):
            self._rows = rows

        def scalars(self):
            return self

        def all(self):
            return self._rows

    class FakeDB:
        def __init__(self):
            self.calls = 0

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def execute(self, _stmt):
            self.calls += 1
            return FakeResult([FakeTask()] if self.calls == 1 else [FakeTicket()])

        def add(self, _obj):
            return None

        async def commit(self):
            return None

    sent: list[str] = []

    async def fake_send_role(role, payload):
        sent.append((role, payload["type"]))
        return 1

    monkeypatch.setattr(help_center, "SessionLocal", FakeDB)
    monkeypatch.setattr(help_center.manager, "send_role", fake_send_role)
    result = await help_center.scan_sla()
    assert result == {"handoff_breaches": 1, "ticket_breaches": 1}
    assert ("agent", "sla.alert") in sent and ("admin", "sla.alert") in sent


@pytest.mark.asyncio
async def test_email_outbound_logged_only(monkeypatch):
    inserted: list[dict] = []

    class FakeCollection:
        async def insert_one(self, doc):
            inserted.append(doc)

    monkeypatch.setattr(widget, "collection", lambda _name: FakeCollection())
    result = await widget.send_email_outbound("a@example.com", "Re: 咨询", "您好")
    assert result == {"sent": False, "logged_only": True}
    assert inserted[0]["status"] == "logged_only"
