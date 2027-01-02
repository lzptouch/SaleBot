"""用户隐私擦除：匿名化账号、撤销会话，并按域清理用户私有数据。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, or_, select

from app.modules.mall.models import MallSmsLog
from app.modules.service.models import (
    CsatResponse,
    CsatSummary,
    ServiceSession,
    Ticket,
    TicketComment,
)
from app.platform.audit.service import audit
from app.platform.identity.auth import revoke_account_sessions
from app.platform.identity.models import (
    Account,
    AccountDeletionRequest,
    CustomerProfile,
    MobileRefreshToken,
    PrivacyConsentReceipt,
)
from app.platform.operations.models import Note
from app.platform.privacy.registry import RETAINED_FINANCIAL_DATA
from app.shared import privacy
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.mongo import collection
from app.shared.redis_client import redis_client


async def erase_account_data(account_id: str, confirm_token: str, actor: Any) -> dict[str, Any]:
    if confirm_token != f"ERASE:{account_id}":
        raise DomainError("PRIVACY_CONFIRM_REQUIRED", "确认令牌不正确", 409)
    if not privacy._HANDLERS:
        from app.bootstrap.purge import register_default_purge_handlers

        register_default_purge_handlers()

    thread_id = f"customer:{account_id}"
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if account is None:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        old_phone = account.phone or ""
        profile = await db.get(CustomerProfile, account_id)
        session_ids = list(
            (await db.execute(select(ServiceSession.id).where(ServiceSession.account_id == account_id))).scalars().all()
        )
        csat_ids = list(
            (await db.execute(select(CsatResponse.id).where(CsatResponse.account_id == account_id))).scalars().all()
        )
        ticket_ids = list(
            (await db.execute(select(Ticket.id).where(Ticket.account_id == account_id))).scalars().all()
        )

        if ticket_ids:
            await db.execute(delete(TicketComment).where(TicketComment.ticket_id.in_(ticket_ids)))
        tickets_deleted = (await db.execute(delete(Ticket).where(Ticket.account_id == account_id))).rowcount or 0
        if csat_ids:
            await db.execute(delete(CsatSummary).where(CsatSummary.response_id.in_(csat_ids)))
        csat_deleted = (await db.execute(delete(CsatResponse).where(CsatResponse.account_id == account_id))).rowcount or 0

        note_filters = [Note.account_id == account_id, Note.author_id == account_id, Note.ref_id == thread_id]
        if session_ids:
            note_filters.append(Note.ref_id.in_(session_ids))
        notes_deleted = (await db.execute(delete(Note).where(or_(*note_filters)))).rowcount or 0

        sms_deleted = 0
        if old_phone:
            sms_deleted = (await db.execute(delete(MallSmsLog).where(MallSmsLog.mobile == old_phone))).rowcount or 0
        consents_deleted = (await db.execute(delete(PrivacyConsentReceipt).where(PrivacyConsentReceipt.account_id == account_id))).rowcount or 0

        deletion = await db.get(AccountDeletionRequest, account_id)
        if deletion is not None:
            deletion.reason = ""
            deletion.blocked_reason = ""
            deletion.last_error = ""
            deletion.cancelled_at = None
            deletion.status = "completed"
            deletion.completed_at = deletion.completed_at or utcnow()

        account.email = None
        account.phone = None
        account.display_name = "已擦除用户"
        account.username = f"erased_{account.id[-8:]}"
        account.avatar = ""
        account.status = 0
        account.failed_count = 0
        account.locked_until = None
        account.must_change_password = False
        account.mfa_secret = ""
        account.mfa_enabled = False
        account.password_hash = "!erased!"
        account.password_algo = "erased"
        account.work_no = None
        account.dept_id = ""
        account.last_login_at = None
        account.last_login_ip = ""

        if profile is not None:
            profile.nickname = "已擦除"
            profile.vip_level = 0
            profile.vip_expire_at = None
            profile.tags = []
            profile.blacklist_until = None
            profile.blacklist_reason = ""
            profile.remark = ""
            profile.last_channel_code = ""
            profile.last_active_at = None
        await db.commit()

    # 先撤销 Web 会话与移动会话，确保擦除过程中旧令牌不再可用。
    await revoke_account_sessions(account_id)
    async with SessionLocal() as db:
        refresh_deleted = (
            await db.execute(delete(MobileRefreshToken).where(MobileRefreshToken.account_id == account_id))
        ).rowcount or 0
        await db.commit()

    domain_report = await privacy.run_purge_handlers(account_id)
    usage_res = await collection("llm_usage").delete_many({"account_id": account_id})
    mfa_deleted = int(await redis_client.delete(f"mfa:recovery:{account_id}") or 0)

    domain_report["llm_usage"] = usage_res.deleted_count + sum(
        item.get("llm_usage", 0) for item in domain_report.values() if isinstance(item, dict)
    )
    domain_report["redis_keys"] = mfa_deleted + sum(
        item.get("redis_keys", 0) for item in domain_report.values() if isinstance(item, dict)
    )
    domain_report["upload_files"] = {
        "deleted": sum(
            (item.get("upload_files") or item.get("image_files") or {}).get("deleted", 0)
            for item in domain_report.values()
            if isinstance(item, dict)
        ),
        "failed": sum(
            (item.get("upload_files") or item.get("image_files") or {}).get("failed", 0)
            for item in domain_report.values()
            if isinstance(item, dict)
        ),
    }
    domain_report["platform"] = {
        "tickets": tickets_deleted,
        "csat_responses": csat_deleted,
        "internal_notes": notes_deleted,
        "mall_sms_logs": sms_deleted,
        "privacy_consents": consents_deleted,
        "mobile_refresh_tokens": refresh_deleted,
    }

    await audit(
        actor.id,
        getattr(actor, "primary_role", "") or "admin",
        "privacy.erase",
        "account",
        account_id,
        after=domain_report,
    )
    return {
        "account_id": account_id,
        "erased": True,
        "erased_memory": domain_report,
        "retained_financial_data": RETAINED_FINANCIAL_DATA,
    }
