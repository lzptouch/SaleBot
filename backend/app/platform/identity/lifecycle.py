"""账号生命周期：登录密码找回、注销申请、冷静期撤销与到期执行。"""

from __future__ import annotations

import hashlib
import logging
import secrets
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Account, AccountDeletionRequest, Order, Ticket
from app.modules.mall.models import MallRefundRequest, MallWithdrawRequest
from app.platform.identity.auth import hash_password, mfa_verify, revoke_account_sessions, verify_password
from app.platform.identity.service import find_account, validate_password_strength
from app.shared.config import settings
from app.shared.db import SessionLocal, iso_utc, utcnow
from app.shared.errors import DomainError

logger = logging.getLogger("salebot.identity.lifecycle")

DELETION_COOLING_DAYS = 7

_RESET_CODE_ERROR = "AUTH_PASSWORD_RESET_INVALID"
_RESET_CODE_MESSAGE = "验证码不正确或已过期"

_EMAIL_RESET_PURPOSE = "reset_password_email"
_EMAIL_RESET_TTL = 300
_EMAIL_RESET_COOLDOWN_SECONDS = 60
_EMAIL_RESET_DAILY_LIMIT = 10
_EMAIL_RESET_MAX_TRIES = 5
_EMAIL_RESET_CODE_KEY = "salebot:email-reset:code:{account_id}"
_EMAIL_RESET_COOLDOWN_KEY = "salebot:email-reset:cooldown:{account_id}"
_EMAIL_RESET_DAILY_KEY = "salebot:email-reset:daily:{account_id}:{date}"
_EMAIL_RESET_TRY_KEY = "salebot:email-reset:try:{account_id}"


def _reset_email(account: Account) -> str:
    return str(account.email or "").strip().lower()


def _reset_uses_email(account: Account, identifier: str) -> bool:
    """标识符是账号邮箱，或账号只绑定了邮箱时，走邮箱验证码通道。"""
    email = _reset_email(account)
    if not email:
        return False
    if not account.phone:
        return True
    return identifier.strip().lower() == email


def _email_code_digest(account_id: str, code: str) -> str:
    return hashlib.sha256(f"{_EMAIL_RESET_PURPOSE}:{account_id}:{code}".encode()).hexdigest()


async def _send_email_reset_code(account: Account, response: dict[str, Any]) -> dict[str, Any]:
    """发送邮箱验证码。未配置 SMTP 时只记录联调信息，不在生产环境暴露验证码。"""
    from app.modules.service.widget import send_email_outbound
    from app.shared.redis_client import redis_client

    email = _reset_email(account)
    code = f"{secrets.randbelow(1_000_000):06d}"
    cooldown_key = _EMAIL_RESET_COOLDOWN_KEY.format(account_id=account.id)
    daily_key = _EMAIL_RESET_DAILY_KEY.format(
        account_id=account.id, date=utcnow().strftime("%Y%m%d")
    )
    try:
        acquired = await redis_client.set(cooldown_key, "1", ex=_EMAIL_RESET_COOLDOWN_SECONDS, nx=True)
        if not acquired:
            return response
        used = await redis_client.incr(daily_key)
        if int(used) == 1:
            await redis_client.expire(daily_key, 86400)
        if int(used) > _EMAIL_RESET_DAILY_LIMIT:
            return response
    except Exception as exc:  # noqa: BLE001
        logger.warning("password reset email limiter unavailable account=%s: %s", account.id, str(exc)[:120])
        return response

    try:
        sent = await send_email_outbound(
            email,
            "SaleBot 找回密码验证码",
            (
                f"你正在找回 SaleBot 账号密码，验证码：{code}，"
                f"{_EMAIL_RESET_TTL // 60} 分钟内有效。如非本人操作，请忽略本邮件。"
            ),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("password reset email not sent account=%s: %s", account.id, str(exc)[:120])
        try:
            await redis_client.delete(cooldown_key)
        except Exception:  # noqa: BLE001
            pass
        return response

    delivered = bool(sent.get("sent"))
    if not delivered:
        # 复用现有邮件通道：未配置 SMTP 时只落 channel_outbox，不伪装真实发信成功。
        logger.warning("password reset email channel not configured account=%s", account.id)
    try:
        await redis_client.set(
            _EMAIL_RESET_CODE_KEY.format(account_id=account.id),
            _email_code_digest(account.id, code),
            ex=_EMAIL_RESET_TTL,
        )
        await redis_client.delete(_EMAIL_RESET_TRY_KEY.format(account_id=account.id))
    except Exception as exc:  # noqa: BLE001
        logger.warning("password reset email code not cached account=%s: %s", account.id, str(exc)[:120])
        return response

    response["provider"] = "smtp" if delivered else "mock"
    if not delivered and getattr(settings, "env", "dev") != "prod":
        response["debug_code"] = code
    return response


async def _verify_email_reset_code(account: Account, code: str) -> None:
    from app.shared.redis_client import redis_client

    key = _EMAIL_RESET_CODE_KEY.format(account_id=account.id)
    try_key = _EMAIL_RESET_TRY_KEY.format(account_id=account.id)
    try:
        stored = await redis_client.get(key)
        if not stored:
            raise DomainError(_RESET_CODE_ERROR, _RESET_CODE_MESSAGE, 409)
        tries = await redis_client.incr(try_key)
        if int(tries) == 1:
            await redis_client.expire(try_key, _EMAIL_RESET_TTL)
        if int(tries) > _EMAIL_RESET_MAX_TRIES:
            await redis_client.delete(key)
            raise DomainError(_RESET_CODE_ERROR, "验证码尝试次数过多，请重新获取", 429)
        if not secrets.compare_digest(str(stored), _email_code_digest(account.id, code)):
            raise DomainError(_RESET_CODE_ERROR, _RESET_CODE_MESSAGE, 409)
        await redis_client.delete(key, try_key)
    except DomainError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise DomainError("AUTH_EMAIL_CODE_UNAVAILABLE", f"验证码服务不可用: {str(exc)[:80]}", 503) from None


def _blocker(code: str, label: str, count: int, message: str) -> dict[str, Any]:
    return {"code": code, "label": label, "count": int(count), "message": message}


async def deletion_blockers(account_id: str) -> list[dict[str, Any]]:
    """返回阻止注销执行的事项；未完成事项必须先处理完。"""
    async with SessionLocal() as db:
        active_orders = await db.scalar(
            select(func.count()).select_from(Order).where(
                Order.account_id == account_id,
                Order.status.in_(["created", "paid", "shipped"]),
            )
        )
        active_refunds = await db.scalar(
            select(func.count()).select_from(MallRefundRequest).where(
                MallRefundRequest.account_id == account_id,
                MallRefundRequest.status.in_(["applied", "approved", "received"]),
            )
        )
        active_withdrawals = await db.scalar(
            select(func.count()).select_from(MallWithdrawRequest).where(
                MallWithdrawRequest.account_id == account_id,
                MallWithdrawRequest.status.in_(["pending", "approved", "processing"]),
            )
        )
        open_tickets = await db.scalar(
            select(func.count()).select_from(Ticket).where(
                Ticket.account_id == account_id,
                Ticket.status.notin_(["resolved", "closed", "cancelled"]),
            )
        )
    blockers: list[dict[str, Any]] = []
    if int(active_orders or 0):
        blockers.append(_blocker("active_orders", "未完成订单", int(active_orders or 0), "请先完成收货、支付或取消订单"))
    if int(active_refunds or 0):
        blockers.append(_blocker("active_refunds", "进行中的退款/售后", int(active_refunds or 0), "请等待售后结束或撤销申请"))
    if int(active_withdrawals or 0):
        blockers.append(_blocker("active_withdrawals", "处理中的提现", int(active_withdrawals or 0), "请等待提现完成或撤销申请"))
    if int(open_tickets or 0):
        blockers.append(_blocker("open_tickets", "未关闭的工单", int(open_tickets or 0), "请先等待工单处理完成"))
    return blockers


async def deletion_status(account_id: str) -> dict[str, Any]:
    blockers = await deletion_blockers(account_id)
    async with SessionLocal() as db:
        row = await db.get(AccountDeletionRequest, account_id)
    return {
        "status": row.status if row else "none",
        "can_request": (row is None or row.status != "pending") and not blockers,
        "blockers": blockers,
        "requested_at": iso_utc(row.requested_at) if row else None,
        "scheduled_for": iso_utc(row.scheduled_for) if row else None,
        "cancelled_at": iso_utc(row.cancelled_at) if row else None,
        "completed_at": iso_utc(row.completed_at) if row else None,
        "reason": row.reason if row else "",
        "blocked_reason": row.blocked_reason if row else "",
        "last_error": row.last_error if row else "",
    }


async def request_account_deletion(
    account: Account,
    password: str,
    reason: str = "",
    mfa_code: str = "",
) -> dict[str, Any]:
    """再次验证身份后进入 7 天冷静期；同一账号重复提交保持幂等。"""
    if not password or not verify_password(password, account.password_hash):
        raise DomainError("AUTH_INVALID_CREDENTIALS", "当前密码错误", 401)
    if account.mfa_enabled:
        if not mfa_code:
            raise DomainError("AUTH_MFA_REQUIRED", "请输入 MFA 动态验证码", 401)
        if not mfa_verify(account, mfa_code):
            raise DomainError("AUTH_MFA_INVALID", "MFA 验证码错误", 401)

    blockers = await deletion_blockers(account.id)
    async with SessionLocal() as db:
        row = await db.get(AccountDeletionRequest, account.id)
        already_pending = row is not None and row.status == "pending"
    if already_pending:
        # 相同申请重复提交不延长冷静期，也不因之后出现新事项而重复报错。
        return await deletion_status(account.id)
    if blockers:
        raise DomainError(
            "ACCOUNT_DELETION_BLOCKED",
            "存在未完成事项，暂不能注销账号",
            409,
            {"blockers": blockers},
        )

    now = utcnow()
    scheduled_for = now + timedelta(days=DELETION_COOLING_DAYS)
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(AccountDeletionRequest, account.id)
            if row is None:
                row = AccountDeletionRequest(account_id=account.id)
                db.add(row)
            row.status = "pending"
            row.reason = str(reason or "").strip()[:255]
            row.requested_at = now
            row.scheduled_for = scheduled_for
            row.cancelled_at = None
            row.completed_at = None
            row.blocked_reason = ""
            row.last_error = ""
    from app.platform.audit.service import audit

    await audit(
        account.id,
        account.primary_role,
        "account.deletion_requested",
        "account",
        account.id,
        after={"scheduled_for": iso_utc(scheduled_for), "cooling_days": DELETION_COOLING_DAYS},
    )
    return await deletion_status(account.id)


async def cancel_account_deletion(account: Account) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(AccountDeletionRequest, account.id)
            if row is None or row.status != "pending":
                raise DomainError("ACCOUNT_DELETION_NOT_PENDING", "当前没有可撤销的注销申请", 409)
            row.status = "cancelled"
            row.cancelled_at = utcnow()
            row.blocked_reason = ""
            row.last_error = ""
    from app.platform.audit.service import audit

    await audit(account.id, account.primary_role, "account.deletion_cancelled", "account", account.id)
    return await deletion_status(account.id)


async def request_password_reset(identifier: str, ip: str = "") -> dict[str, Any]:
    """发送绑定手机号或邮箱验证码；账号不存在/未绑定联系方式也返回相同成功响应。

    非生产环境且 mock 通道成功时返回 debug_code 供联调；生产环境不返回。
    """
    identifier = str(identifier or "").strip()
    if not identifier:
        raise DomainError("VALIDATION_ERROR", "请输入账号、手机号或邮箱", 422)
    response: dict[str, Any] = {"sent": True, "expires_in": 300, "provider": "sms"}
    account = await find_account(identifier)
    if not account or account.primary_role != "user" or account.status != 1:
        return response
    if _reset_uses_email(account, identifier):
        return await _send_email_reset_code(account, response)
    if not account.phone:
        return response
    from app.modules.mall import sms

    try:
        sent = await sms.send_code(account.id, "reset_password", account.phone, ip=ip)
    except DomainError as exc:
        # 不回传「账号存在但短信关闭/限频」等差异，避免账号枚举；详情只写服务端日志。
        logger.warning("password reset sms not sent account=%s code=%s", account.id, exc.code)
        return response
    response["provider"] = sent.get("provider") or "sms"
    response["expires_in"] = sent.get("expires_in") or 300
    if sent.get("debug_code") and getattr(settings, "env", "dev") != "prod":
        response["debug_code"] = sent["debug_code"]
    return response


async def confirm_password_reset(identifier: str, code: str, new_password: str) -> dict[str, Any]:
    identifier = str(identifier or "").strip()
    code = str(code or "").strip()
    if not identifier:
        raise DomainError("VALIDATION_ERROR", "请输入账号、手机号或邮箱", 422)
    if not code:
        raise DomainError("VALIDATION_ERROR", "请输入验证码", 422)
    validate_password_strength(new_password)

    account = await find_account(identifier)
    if not account or account.primary_role != "user" or account.status != 1:
        raise DomainError(_RESET_CODE_ERROR, _RESET_CODE_MESSAGE, 409)
    use_email = _reset_uses_email(account, identifier)
    if not use_email and not account.phone:
        raise DomainError(_RESET_CODE_ERROR, _RESET_CODE_MESSAGE, 409)
    try:
        if use_email:
            await _verify_email_reset_code(account, code)
        else:
            from app.modules.mall import sms

            await sms.verify_code("reset_password", account.phone, code, consume=True)
    except DomainError as exc:
        logger.warning("password reset code rejected account=%s code=%s", account.id, exc.code)
        raise DomainError(_RESET_CODE_ERROR, _RESET_CODE_MESSAGE, 409) from None
    account.password_hash = hash_password(new_password)
    account.must_change_password = False
    account.failed_count = 0
    account.locked_until = None
    async with SessionLocal() as db:
        db.add(account)
        await db.commit()
    await revoke_account_sessions(account.id)
    from app.platform.audit.service import audit

    await audit(account.id, "user", "account.password_reset", "account", account.id)
    return {"reset": True, "relogin_required": True}


async def execute_due_deletions(limit: int = 20, account_id: str = "") -> dict[str, Any]:
    """调度任务：执行已到冷却期的注销，执行前再次检查阻断项。"""
    now = utcnow()
    async with SessionLocal() as db:
        stmt = select(AccountDeletionRequest.account_id).where(
            AccountDeletionRequest.status == "pending",
            AccountDeletionRequest.scheduled_for <= now,
        )
        if account_id:
            stmt = stmt.where(AccountDeletionRequest.account_id == account_id)
        ids = list((await db.execute(stmt.limit(max(1, min(limit, 100))))).scalars().all())

    result = {"due": len(ids), "deleted": 0, "blocked": 0, "failed": 0}
    for request_account_id in ids:
        blockers = await deletion_blockers(request_account_id)
        if blockers:
            async with SessionLocal() as db:
                async with db.begin():
                    row = await db.get(AccountDeletionRequest, request_account_id)
                    if row is not None:
                        row.blocked_reason = "、".join(
                            f"{item['label']} {item['count']} 项" for item in blockers
                        )[:255]
            result["blocked"] += 1
            continue
        try:
            from app.platform.operations.service import privacy_erase

            await privacy_erase(
                request_account_id,
                f"ERASE:{request_account_id}",
                SimpleNamespace(id="system:account-deletion"),
            )
            await revoke_account_sessions(request_account_id)
        except Exception as exc:  # noqa: BLE001 - 单账号失败不能阻塞其余注销请求
            logger.exception("account deletion failed account=%s", request_account_id)
            async with SessionLocal() as db:
                async with db.begin():
                    row = await db.get(AccountDeletionRequest, request_account_id)
                    if row is not None:
                        row.last_error = str(exc)[:255]
            result["failed"] += 1
            continue
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(AccountDeletionRequest, request_account_id)
                if row is not None:
                    row.status = "completed"
                    row.completed_at = utcnow()
                    row.blocked_reason = ""
                    row.last_error = ""
        result["deleted"] += 1
    return result
