"""Web Widget 访客会话与邮件渠道适配器（单租户，不引入独立队列）。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import secrets
import smtplib
import time
from email.message import EmailMessage
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import Account, CustomerProfile, ServiceSession
from app.platform.audit.service import audit
from app.platform.identity.auth import hash_password
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.mongo import collection

_VISITOR_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")


def issue_widget_token(visitor_id: str, *, ttl_seconds: int = 7 * 86400) -> str:
    payload = base64.urlsafe_b64encode(json.dumps({"v": visitor_id, "exp": int(time.time()) + ttl_seconds}).encode()).decode().rstrip("=")
    sig = hmac.new(settings.field_crypto_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
    return f"{payload}.{sig}"


def verify_widget_token(token: str, visitor_id: str) -> bool:
    try:
        payload, sig = token.split(".", 1)
        expected = hmac.new(settings.field_crypto_key.encode(), payload.encode(), hashlib.sha256).hexdigest()[:32]
        if not hmac.compare_digest(expected, sig):
            return False
        data = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return data.get("v") == visitor_id and int(data.get("exp", 0)) > int(time.time())
    except (ValueError, TypeError, json.JSONDecodeError):
        return False


def validate_visitor_id(visitor_id: str) -> str:
    vid = (visitor_id or "").strip()
    if not _VISITOR_RE.fullmatch(vid):
        raise DomainError("VALIDATION_ERROR", "visitor_id 需为 6~64 位字母数字或 -_", 422)
    return vid


async def get_or_create_guest(visitor_id: str, display_name: str = "", *, prefix: str = "widget") -> Account:
    username = f"{prefix}_{visitor_id}"
    async with SessionLocal() as db:
        account = await db.scalar(select(Account).where(Account.username == username))
        if account:
            return account
        account = Account(
            id=gen_id("acc"),
            username=username,
            display_name=(display_name or "访客")[:64],
            password_hash=hash_password(secrets.token_urlsafe(24)),
            roles=["user"],
            primary_role="user",
            status=1,
        )
        db.add(account)
        db.add(CustomerProfile(account_id=account.id, nickname=account.display_name))
        await db.commit()
        await db.refresh(account)
        return account


async def get_or_create_channel_session(account: Account, *, channel: str) -> ServiceSession:
    async with SessionLocal() as db:
        existing = await db.scalar(
            select(ServiceSession)
            .where(ServiceSession.account_id == account.id, ServiceSession.channel == channel, ServiceSession.status == "active")
            .order_by(ServiceSession.created_at.desc())
        )
        if existing:
            return existing
        session = ServiceSession(account_id=account.id, channel=channel)
        db.add(session)
        await db.commit()
        await db.refresh(session)
        return session


def verify_channel_token(token: str) -> None:
    if not hmac.compare_digest(token or "", settings.channel_webhook_token):
        raise DomainError("FORBIDDEN", "渠道回调令牌无效", 403)


async def send_email_outbound(to_email: str, subject: str, text: str) -> dict[str, Any]:
    """配置 SMTP 时真实发信；未配置时落 channel_outbox 记录便于演示与联调。"""
    if not settings.smtp_host:
        doc = {"channel": "email", "to": to_email, "subject": subject, "text": text[:2000], "status": "logged_only", "created_at": utcnow()}
        await collection("channel_outbox").insert_one(dict(doc))
        return {"sent": False, "logged_only": True}

    def _send() -> None:
        msg = EmailMessage()
        msg["From"] = settings.smtp_from
        msg["To"] = to_email
        msg["Subject"] = subject
        msg.set_content(text)
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            if settings.smtp_user:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)

    await asyncio.to_thread(_send)
    return {"sent": True, "logged_only": False}


async def handle_inbound_email(payload: dict[str, Any], token: str) -> dict[str, Any]:
    from app.modules.service import service


    verify_channel_token(token)
    sender = str(payload.get("from_email") or payload.get("from") or "").strip().lower()
    if "@" not in sender or len(sender) > 255:
        raise DomainError("VALIDATION_ERROR", "发件人邮箱非法", 422)
    subject = str(payload.get("subject") or "邮件咨询")[:120]
    text = str(payload.get("text") or "").strip()[:4000]
    if not text:
        raise DomainError("VALIDATION_ERROR", "邮件正文为空", 422)
    digest = hashlib.sha256(sender.encode()).hexdigest()[:16]
    account = await get_or_create_guest(digest, sender.split("@", 1)[0], prefix="email")
    session = await get_or_create_channel_session(account, channel="email")
    await audit("system", "system", "channel.email.inbound", "service_session", session.id, after={"from": sender})
    result = await service.request_service_message(account, session.id, text)
    reply = (result.get("message") or {}).get("content", "")
    delivery = await send_email_outbound(sender, f"Re: {subject}", reply) if reply else {"sent": False}
    return {"session_id": session.id, "status": result.get("status"), "reply": reply, "delivery": delivery}
