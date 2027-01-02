"""隐私同意回执的保存与查询。"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from app.platform.identity.models import PrivacyConsentReceipt
from app.shared.db import SessionLocal, gen_id
from app.shared.errors import DomainError
from app.shared.serialization import model_dict


def _parse_accepted_at(value: Any) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise DomainError("VALIDATION_ERROR", "accepted_at 时间格式不正确", 422) from None
    else:
        parsed = datetime.now(UTC)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


async def record_consent(
    account_id: str,
    *,
    install_id: str,
    version: str,
    accepted_at: Any = None,
    source: str = "mobile",
) -> dict[str, Any]:
    clean_version = str(version or "").strip()
    if not clean_version or len(clean_version) > 64:
        raise DomainError("VALIDATION_ERROR", "隐私政策版本不能为空且不能超过 64 个字符", 422)
    clean_source = str(source or "mobile")[:16]
    parsed_at = _parse_accepted_at(accepted_at)
    async with SessionLocal() as db:
        row = await db.scalar(
            select(PrivacyConsentReceipt).where(
                PrivacyConsentReceipt.account_id == account_id,
                PrivacyConsentReceipt.version == clean_version,
                PrivacyConsentReceipt.install_id == install_id,
            )
        )
        if row is None:
            row = PrivacyConsentReceipt(
                id=gen_id("pcs"),
                account_id=account_id,
                install_id=install_id,
                version=clean_version,
                accepted_at=parsed_at,
                source=clean_source,
            )
            db.add(row)
        else:
            row.accepted_at = parsed_at
            row.source = clean_source
        await db.commit()
        await db.refresh(row)
        return model_dict(row)


async def recent_consent(account_id: str, version: str = "") -> dict[str, Any] | None:
    async with SessionLocal() as db:
        stmt = select(PrivacyConsentReceipt).where(PrivacyConsentReceipt.account_id == account_id)
        if version:
            stmt = stmt.where(PrivacyConsentReceipt.version == version)
        row = await db.scalar(stmt.order_by(PrivacyConsentReceipt.accepted_at.desc()).limit(1))
        return model_dict(row) if row else None


async def list_consents(account_id: str) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(PrivacyConsentReceipt)
                .where(PrivacyConsentReceipt.account_id == account_id)
                .order_by(PrivacyConsentReceipt.accepted_at.desc())
            )
        ).scalars().all()
        return [model_dict(row) for row in rows]
