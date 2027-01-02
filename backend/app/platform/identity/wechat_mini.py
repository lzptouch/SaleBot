"""微信小程序快捷登录、账号绑定与解绑。

安全边界：

- 微信 ``code`` 只在服务端换取 openid，客户端不接触 ``session_key``；
- 未绑定微信不能自动创建账号，必须重新验证已有 SaleBot 账号凭证；
- 已启用 MFA 的账号在绑定和快捷登录时都必须完成动态码校验；
- 绑定票据和 MFA 票据都是一次性短时凭证，消费后立即删除；
- 登录成功后复用现有移动 access/refresh 轮换、设备绑定与撤销机制。
"""

from __future__ import annotations

import json
import secrets
from typing import Any

from fastapi import Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import Account
from app.platform.identity import mobile_auth
from app.platform.identity.auth import mfa_verify
from app.platform.identity.models import AccountIdentity
from app.platform.identity.service import authenticate_account
from app.shared.config import settings
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client

PROVIDER = "wechat_mini"
BIND_PREFIX = "auth:wechat:mini:bind:"
MFA_PREFIX = "auth:wechat:mini:mfa:"
TICKET_TTL_SECONDS = 300


def _mask_openid(openid: str) -> str:
    value = str(openid or "")
    if len(value) <= 10:
        return value
    return value[:6] + "****" + value[-4:]


async def _exchange_code(code: str) -> dict[str, Any]:
    from app.modules.mall.wechat import miniapp_code_to_session

    return await miniapp_code_to_session(code)


async def _binding_for_openid(openid: str) -> AccountIdentity | None:
    async with SessionLocal() as db:
        return await db.scalar(
            select(AccountIdentity).where(
                AccountIdentity.provider == PROVIDER,
                AccountIdentity.openid == openid,
            )
        )


async def _binding_for_account(account_id: str) -> AccountIdentity | None:
    async with SessionLocal() as db:
        return await db.scalar(
            select(AccountIdentity).where(
                AccountIdentity.account_id == account_id,
                AccountIdentity.provider == PROVIDER,
            )
        )


async def _require_user_account(account_id: str) -> Account:
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
    if account is None or account.status != 1:
        raise DomainError("ACCOUNT_DISABLED", "账号不存在或已停用", 401)
    if account.primary_role != "user":
        raise DomainError("MOBILE_USER_ONLY", "该账号不能登录用户小程序", 403)
    return account


async def _issue_ticket(prefix: str, payload: dict[str, Any]) -> str:
    token = secrets.token_urlsafe(32)
    await redis_client.set(
        prefix + token,
        json.dumps(payload, ensure_ascii=False),
        ex=TICKET_TTL_SECONDS,
    )
    return token


async def _consume_ticket(prefix: str, token: str, code: str) -> dict[str, Any]:
    value = str(token or "").strip()
    if not value:
        raise DomainError(code, "微信授权已过期，请重新授权", 401)
    raw = await redis_client.getdel(prefix + value)
    if not raw:
        raise DomainError(code, "微信授权已过期，请重新授权", 401)
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        raise DomainError(code, "微信授权无效，请重新授权", 401) from None
    if not isinstance(data, dict):
        raise DomainError(code, "微信授权无效，请重新授权", 401)
    return data


async def _issue_session(account: Account, device_id: str) -> dict[str, Any]:
    tokens = await mobile_auth.issue_mobile_session(account, device_id)
    tokens["status"] = "ok"
    return tokens


async def login(code: str, device_id: str) -> dict[str, Any]:
    """用微信 code 登录；未绑定返回短时绑定票据，启用 MFA 返回 MFA 票据。"""
    normalized_device = mobile_auth.normalize_device_id(device_id)
    wechat_session = await _exchange_code(code)
    openid = str(wechat_session.get("openid") or "")
    binding = await _binding_for_openid(openid)
    if binding is None:
        bind_token = await _issue_ticket(
            BIND_PREFIX,
            {
                "openid": openid,
                "unionid": str(wechat_session.get("unionid") or ""),
                "device_id": normalized_device,
            },
        )
        return {
            "status": "needs_binding",
            "binding_required": True,
            "bind_token": bind_token,
            "expires_in": TICKET_TTL_SECONDS,
        }
    if binding.status != "on":
        raise DomainError("WECHAT_MINI_BINDING_DISABLED", "该微信绑定已停用，请联系客服", 403)
    account = await _require_user_account(binding.account_id)
    if account.mfa_enabled:
        mfa_token = await _issue_ticket(
            MFA_PREFIX,
            {"account_id": account.id, "device_id": normalized_device},
        )
        return {
            "status": "mfa_required",
            "mfa_required": True,
            "mfa_token": mfa_token,
            "expires_in": TICKET_TTL_SECONDS,
        }
    return await _issue_session(account, normalized_device)


async def verify_mfa(mfa_token: str, mfa_code: str, device_id: str) -> dict[str, Any]:
    """完成快捷登录的 MFA 步骤；票据一次性消费。"""
    normalized_device = mobile_auth.normalize_device_id(device_id)
    ticket = await _consume_ticket(MFA_PREFIX, mfa_token, "WECHAT_MINI_MFA_EXPIRED")
    if str(ticket.get("device_id") or "") != normalized_device:
        raise DomainError("WECHAT_MINI_MFA_DEVICE_MISMATCH", "登录设备不一致，请重新授权", 401)
    account = await _require_user_account(str(ticket.get("account_id") or ""))
    binding = await _binding_for_account(account.id)
    if binding is None or binding.status != "on":
        raise DomainError("WECHAT_MINI_BINDING_DISABLED", "该微信绑定已停用，请重新登录", 403)
    if not mfa_verify(account, mfa_code):
        raise DomainError("AUTH_MFA_INVALID", "MFA 验证码错误", 401)
    return await _issue_session(account, normalized_device)


async def bind(
    bind_token: str,
    identifier: str,
    password: str,
    mfa_code: str,
    device_id: str,
    request: Request,
) -> dict[str, Any]:
    """将未绑定的微信身份绑定到已有账号，绑定前必须重新验证账号凭证。"""
    normalized_device = mobile_auth.normalize_device_id(device_id)
    ticket = await _consume_ticket(BIND_PREFIX, bind_token, "WECHAT_MINI_BIND_EXPIRED")
    if str(ticket.get("device_id") or "") != normalized_device:
        raise DomainError("WECHAT_MINI_BIND_DEVICE_MISMATCH", "绑定设备不一致，请重新授权", 401)
    openid = str(ticket.get("openid") or "")
    if not openid:
        raise DomainError("WECHAT_MINI_BIND_EXPIRED", "微信授权已过期，请重新授权", 401)

    account, restricted = await authenticate_account(
        identifier,
        password,
        request,
        mfa_code,
        enforce_enrolled_mfa=True,
    )
    if account.primary_role != "user":
        raise DomainError("MOBILE_USER_ONLY", "该账号不能登录用户小程序", 403)
    if restricted:
        raise DomainError("MOBILE_MFA_SETUP_REQUIRED", "请先完成 MFA 绑定后再登录", 403)

    async with SessionLocal() as db:
        async with db.begin():
            occupied = await db.scalar(
                select(AccountIdentity).where(
                    AccountIdentity.provider == PROVIDER,
                    AccountIdentity.openid == openid,
                )
            )
            if occupied is not None and occupied.account_id != account.id:
                raise DomainError("WECHAT_MINI_ALREADY_BOUND", "该微信已绑定其他账号", 409)
            current = await db.scalar(
                select(AccountIdentity).where(
                    AccountIdentity.account_id == account.id,
                    AccountIdentity.provider == PROVIDER,
                )
            )
            if current is not None and current.openid != openid:
                raise DomainError("WECHAT_MINI_ACCOUNT_ALREADY_BOUND", "该账号已绑定其他微信，请先解绑", 409)
            if current is None:
                current = AccountIdentity(
                    account_id=account.id,
                    provider=PROVIDER,
                    openid=openid,
                    unionid=str(ticket.get("unionid") or ""),
                )
                db.add(current)
            else:
                current.status = "on"
                if ticket.get("unionid"):
                    current.unionid = str(ticket.get("unionid") or "")
            try:
                await db.flush()
            except IntegrityError:
                raise DomainError("WECHAT_MINI_ALREADY_BOUND", "该微信或账号已绑定其他身份", 409) from None
    return await _issue_session(account, normalized_device)


async def unbind(
    account: Account,
    password: str,
    mfa_code: str,
    request: Request,
) -> dict[str, Any]:
    """解绑当前账号的小程序微信身份，解绑前重新验证凭证。"""
    await authenticate_account(
        account.username,
        password,
        request,
        mfa_code,
        enforce_enrolled_mfa=True,
    )
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(
                select(AccountIdentity).where(
                    AccountIdentity.account_id == account.id,
                    AccountIdentity.provider == PROVIDER,
                )
            )
            if row is not None:
                await db.delete(row)
    return {"unbound": True}


async def binding_info(account_id: str) -> dict[str, Any] | None:
    row = await _binding_for_account(account_id)
    if row is None:
        return None
    return {
        "provider": row.provider,
        "openid": _mask_openid(row.openid),
        "unionid": _mask_openid(row.unionid) if row.unionid else "",
        "status": row.status,
    }


async def active_openid(account_id: str) -> str:
    row = await _binding_for_account(account_id)
    if row is None or row.status != "on" or not row.openid:
        raise DomainError("WECHAT_MINI_NOT_BOUND", "当前账号未绑定微信小程序", 409)
    return row.openid


async def ensure_production_safe() -> None:
    """生产环境禁止 mock 微信身份；由入口显式调用，避免静默绕过真实微信登录。"""
    if settings.env == "prod":
        from app.modules.mall import settings as mall_settings

        cfg = (await mall_settings.get_group_settings("wechat"))["values"]
        if cfg.get("mnp.mock"):
            raise DomainError("WECHAT_MINI_MOCK_FORBIDDEN", "生产环境禁止使用 mock 微信登录", 503)


__all__ = [
    "BIND_PREFIX",
    "MFA_PREFIX",
    "PROVIDER",
    "active_openid",
    "bind",
    "binding_info",
    "ensure_production_safe",
    "login",
    "unbind",
    "verify_mfa",
]
