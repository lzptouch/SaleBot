from __future__ import annotations

from dataclasses import replace

from app.shared import uploads
from app.shared.config import settings


def test_public_base_url_follows_app_port(monkeypatch):
    monkeypatch.delenv("APP_PUBLIC_BASE_URL", raising=False)
    monkeypatch.setattr(uploads, "settings", replace(settings, app_port=8124))
    assert uploads.public_base_url() == "http://127.0.0.1:8124"


def test_public_base_url_explicit_override(monkeypatch):
    monkeypatch.setenv("APP_PUBLIC_BASE_URL", "https://media.salebot.example")
    monkeypatch.setattr(uploads, "settings", replace(settings, app_port=8124))
    assert uploads.public_base_url() == "https://media.salebot.example"
