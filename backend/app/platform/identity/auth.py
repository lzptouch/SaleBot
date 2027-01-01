from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import UTC, datetime
from typing import Any

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet
from fastapi import Request
from fastapi.responses import JSONResponse

from app.bootstrap.models import Account
from app.shared.config import settings
from app.shared.db import SessionLocal, iso_utc
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client

ph = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "user": {
        "account:self.read", "account:self.write", "sales:chat", "sales:thread.read.own",
        "service:chat", "service:session.read.own", "ticket:create", "ticket:read.own",
        "csat:submit", "notice:read", "message:read.own",
        "image:analyze", "image:record.read.own",
        "mall:product.read", "mall:cart.write", "mall:order.create", "mall:order.pay",
        "mall:order.cancel", "mall:order.confirm", "mall:order.read.own",
        "mall:balance.read", "mall:balance.recharge",
        "mall:coupon.read", "mall:coupon.claim", "mall:address.read", "mall:address.write",
        "mall:review.write", "mall:favorite.write", "mall:refund.write",
        "mall:member.read", "mall:member.write", "mall:withdraw.write",
        "mall:team.read", "mall:team.join", "mall:bargain.read", "mall:bargain.write",
        "mall:sign.read", "mall:sign.write", "mall:luckdraw.read", "mall:luckdraw.use",
        "mall:marketing.read",
        "mall:distribution.read", "mall:distribution.write", "mall:withdraw.read",
        "mall:selffetch.read", "mall:sms.send", "mall:wechat.bind",
    },
    "agent": {
        "account:self.read", "account:self.write", "service:queue.read",
        "service:session.read.assigned", "service:session.write", "service:session.accept",
        "service:session.transfer", "service:session.close", "sales:thread.read.assigned",
        "sales:handoff.read", "sales:handoff.write", "ticket:read", "ticket:update", "ticket:create",
        "csat:read", "product:read", "notice:read",
        "mall:product.read", "mall:order.read.all",
        "mall:selffetch.read", "mall:selffetch.verify",
    },
    "reviewer": {
        "account:self.read", "account:self.write", "candidate:read", "candidate:claim",
        "candidate:approve", "candidate:reject", "candidate:stats", "sales:thread.read.candidate",
        "notice:read",
    },
    "admin": {"*"},
}

ROLE_LANDING = {"user": "user", "agent": "agent", "reviewer": "reviewer", "admin": "admin"}


def hash_password(password: str) -> str:
    return ph.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return ph.verify(password_hash, password)
    except (VerifyMismatchError, ValueError):
        return False


def permissions_for(roles: list[str]) -> set[str]:
    if "admin" in roles:
        return {"*"}
    result: set[str] = set()
    for role in roles:
        result |= ROLE_PERMISSIONS.get(role, set())
    return result


def _fernet() -> Fernet:
    digest = hashlib.sha256(settings.field_crypto_key.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(digest))


def encrypt_text(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode() if value else ""


def decrypt_text(value: str) -> str:
    return _fernet().decrypt(value.encode()).decode() if value else ""


def mask_phone(value: str | None) -> str:
    if not value:
        return ""
    return value[:3] + "****" + value[-4:] if len(value) >= 7 else "***"


def mask_email(value: str | None) -> str:
    if not value or "@" not in value:
        return ""
    left, right = value.split("@", 1)
    return left[:1] + "***@" + right


async def create_session(account: Account, request: Request) -> tuple[str, str]:
    sid = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(24)
    payload = {
        "sid": sid,
        "account_id": account.id,
        "roles": account.roles,
        "primary_role": account.primary_role,
        "csrf": csrf,
        "created_at": datetime.now(UTC).isoformat(),
        "last_seen": datetime.now(UTC).isoformat(),
    }
    await redis_client.set(f"auth:sid:{sid}", json.dumps(payload), ex=settings.session_ttl)
    await redis_client.sadd(f"auth:acct:{account.id}", sid)
    await redis_client.expire(f"auth:acct:{account.id}", settings.session_ttl)
    return sid, csrf


CLIENT_APPS = {"user", "agent", "reviewer", "admin"}


def cookie_names(client_app: str | None) -> tuple[str, str]:
    if client_app in CLIENT_APPS:
        return f"salebot_sid_{client_app}", f"salebot_csrf_{client_app}"
    return settings.cookie_name, settings.csrf_cookie


async def read_session(request: Request) -> dict[str, Any]:
    authorization = request.headers.get("authorization", "")
    bearer = authorization.removeprefix("Bearer ").strip() if authorization.startswith("Bearer ") else ""
    if bearer:
        from app.platform.identity.mobile_auth import ACCESS_PREFIX, load_mobile_access_session

        if bearer.startswith(ACCESS_PREFIX):
            mobile_session = await load_mobile_access_session(bearer)
            if not mobile_session:
                raise DomainError("AUTH_REQUIRED", "会话已失效，请重新登录", 401)
            return mobile_session
    sid_name, _ = cookie_names(request.headers.get("x-client-app"))
    sid = request.cookies.get(sid_name) or request.cookies.get(settings.cookie_name)
    if not sid and bearer:
        # 兼容既有脚本的 Bearer-SID 用法；仍走 Cookie 会话的 CSRF 校验。
        sid = bearer
    if not sid:
        raise DomainError("AUTH_REQUIRED", "请先登录", 401)
    raw = await redis_client.get(f"auth:sid:{sid}")
    if not raw:
        raise DomainError("AUTH_REQUIRED", "会话已失效，请重新登录", 401)
    data = json.loads(raw)
    if data.get("kind") != "mobile_access" and request.method not in {"GET", "HEAD", "OPTIONS"} and request.url.path not in {
        "/api/v1/auth/login", "/api/v1/auth/mfa/verify", "/api/v1/auth/mfa/recovery",
        "/api/v1/mall/payments/callback",
    }:
        header_csrf = request.headers.get("x-csrf-token", "")
        if header_csrf != data.get("csrf"):
            raise DomainError("CSRF_INVALID", "CSRF 校验失败", 403)
    data["last_seen"] = datetime.now(UTC).isoformat()
    await redis_client.set(f"auth:sid:{sid}", json.dumps(data), ex=settings.session_ttl)
    return data


async def current_account(request: Request) -> Account:
    session = await read_session(request)
    if session.get("restricted") and request.url.path not in {
        "/api/v1/auth/me", "/api/v1/auth/mfa/enroll", "/api/v1/auth/mfa/verify", "/api/v1/auth/mfa/recovery",
    }:
        raise DomainError("AUTH_MFA_REQUIRED", "请先完成 MFA 验证", 401)
    async with SessionLocal() as db:
        account = await db.get(Account, session["account_id"])
        if not account or account.status != 1:
            raise DomainError("ACCOUNT_DISABLED", "账号不存在或已停用", 401)
        from app.shared.context import account_id_var


        account_id_var.set(account.id)
        request.state.account = account
        request.state.session = session
        return account


_rbac_cache: dict[str, set[str]] = {}
_rbac_cache_expires: float = 0.0


async def permissions_for_db(roles: list[str]) -> set[str]:
    """内置硬编码权限 ∪ MySQL 动态角色权限（带 TTL 缓存，管理端改权即失效）。"""
    import time

    global _rbac_cache, _rbac_cache_expires
    now = time.monotonic()
    if now >= _rbac_cache_expires:
        from sqlalchemy import select

        from app.bootstrap.models import Permission, Role, RolePermission


        merged: dict[str, set[str]] = {}
        async with SessionLocal() as db:
            rows = await db.execute(
                select(Role.code, Permission.code)
                .join(RolePermission, RolePermission.role_id == Role.id)
                .join(Permission, Permission.id == RolePermission.permission_id)
            )
            for role_code, perm_code in rows.all():
                merged.setdefault(role_code, set()).add(perm_code)
        _rbac_cache = merged
        _rbac_cache_expires = now + max(5, settings.rbac_cache_ttl)
    result = permissions_for(roles)
    for role in roles:
        result |= _rbac_cache.get(role, set())
    return result


def invalidate_rbac_cache() -> None:
    global _rbac_cache_expires
    _rbac_cache_expires = 0.0


def require_permission(permission: str):
    async def dependency(request: Request) -> Account:
        account = await current_account(request)
        perms = await permissions_for_db(account.roles)
        if "*" not in perms and permission not in perms:
            raise DomainError("FORBIDDEN", "无权限执行该操作", 403)
        return account
    return dependency


async def revoke_account_sessions(account_id: str) -> int:
    sids = await redis_client.smembers(f"auth:acct:{account_id}")
    if sids:
        await redis_client.delete(*(f"auth:sid:{sid}" for sid in sids))
    await redis_client.delete(f"auth:acct:{account_id}")
    from app.platform.identity.mobile_auth import revoke_all_mobile_sessions

    mobile_families = await revoke_all_mobile_sessions(account_id)
    return len(sids) + mobile_families


async def logout_session(request: Request) -> None:
    session = getattr(request.state, "session", None) or await read_session(request)
    if session.get("kind") == "mobile_access":
        from app.platform.identity.mobile_auth import revoke_mobile_family

        await revoke_mobile_family(str(session.get("family_id") or ""))
        return
    sid = session["sid"]
    await redis_client.delete(f"auth:sid:{sid}")
    await redis_client.srem(f"auth:acct:{session['account_id']}", sid)


def mfa_enroll(account: Account) -> dict[str, str]:
    secret = pyotp.random_base32()
    account.mfa_secret = encrypt_text(secret)
    uri = pyotp.TOTP(secret).provisioning_uri(name=account.username, issuer_name="SaleBot")
    return {"secret": secret, "otpauth_url": uri, "recovery_codes": [secrets.token_hex(4) for _ in range(10)]}


def mfa_verify(account: Account, code: str) -> bool:
    if not account.mfa_secret:
        return False
    secret = decrypt_text(account.mfa_secret)
    return pyotp.TOTP(secret).verify(code, valid_window=1)


def set_auth_cookies(response: JSONResponse, sid: str, csrf: str, client_app: str | None = None) -> None:
    sid_name, csrf_name = cookie_names(client_app)
    common = {"max_age": settings.session_ttl, "path": "/", "samesite": "lax", "secure": settings.cookie_secure}
    response.set_cookie(sid_name, sid, httponly=True, **common)
    response.set_cookie(csrf_name, csrf, httponly=False, **common)


def clear_auth_cookies(response: JSONResponse, client_app: str | None = None) -> None:
    sid_name, csrf_name = cookie_names(client_app)
    response.delete_cookie(sid_name, path="/")
    response.delete_cookie(csrf_name, path="/")
    if client_app in CLIENT_APPS:
        response.delete_cookie(settings.cookie_name, path="/")
        response.delete_cookie(settings.csrf_cookie, path="/")


def account_public(account: Account, *, reveal_contact: bool = False) -> dict[str, Any]:
    return {
        "id": account.id,
        "username": account.username,
        "display_name": account.display_name,
        "email": account.email if reveal_contact else mask_email(account.email),
        "phone": account.phone if reveal_contact else mask_phone(account.phone),
        "roles": account.roles,
        "primary_role": account.primary_role,
        "status": account.status,
        "work_no": account.work_no,
        "dept_id": account.dept_id,
        "max_concurrent": account.max_concurrent,
        "mfa_enabled": account.mfa_enabled,
        "must_change_password": account.must_change_password,
        "last_login_at": iso_utc(account.last_login_at),
        "created_at": iso_utc(account.created_at),
    }


def mfa_required(roles: list[str]) -> bool:
    """MFA 默认不强制；需要时设置 MFA_ENFORCED=true 对审核员/管理员启用。"""
    return settings.mfa_enforced and bool(set(roles).intersection({"reviewer", "admin"}))
