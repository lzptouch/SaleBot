from __future__ import annotations

import secrets
from datetime import timedelta
from typing import Any

from fastapi import Request
from sqlalchemy import or_, select

from app.bootstrap.models import Account, CustomerProfile
from app.platform.identity.auth import (
    ROLE_LANDING,
    account_public,
    create_session,
    hash_password,
    mfa_required,
    permissions_for,
    revoke_account_sessions,
    verify_password,
)
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError


async def find_account(identifier: str) -> Account | None:
    async with SessionLocal() as db:
        result = await db.execute(
            select(Account).where(
                or_(Account.username == identifier, Account.email == identifier, Account.phone == identifier)
            )
        )
        return result.scalar_one_or_none()


async def login(identifier: str, password: str, request: Request, mfa_code: str = "") -> dict[str, Any]:
    account = await find_account(identifier)
    if not account:
        raise DomainError("AUTH_INVALID_CREDENTIALS", "账号或密码错误", 401)
    if account.status != 1:
        raise DomainError("ACCOUNT_DISABLED", "账号已停用", 401)
    if account.locked_until and account.locked_until > utcnow():
        raise DomainError("AUTH_LOCKED", "账号已锁定，请稍后再试", 429)
    if not verify_password(password, account.password_hash):
        account.failed_count += 1
        if account.failed_count >= 5:
            account.locked_until = utcnow() + timedelta(seconds=900)
            account.failed_count = 0
        async with SessionLocal() as db:
            db.add(account)
            await db.commit()
        raise DomainError("AUTH_INVALID_CREDENTIALS", "账号或密码错误", 401)
    restricted = False
    if mfa_required(account.roles):
        if not account.mfa_enabled:
            restricted = True
        else:
            if not mfa_code:
                raise DomainError("AUTH_MFA_REQUIRED", "请输入 MFA 动态验证码", 401, {"mfa_required": True})
            from app.platform.identity.auth import mfa_verify


            if not mfa_verify(account, mfa_code):
                raise DomainError("AUTH_MFA_INVALID", "MFA 验证码错误", 401)
    account.failed_count = 0
    account.locked_until = None
    account.last_login_at = utcnow()
    account.last_login_ip = request.client.host if request.client else ""
    async with SessionLocal() as db:
        db.add(account)
        await db.commit()
    sid, csrf = await create_session(account, request)
    if restricted:
        import json

        from app.platform.identity.auth import redis_client


        raw = await redis_client.get(f"auth:sid:{sid}")
        data = json.loads(raw)
        data["restricted"] = True
        await redis_client.set(f"auth:sid:{sid}", json.dumps(data), ex=43200)
    return {
        "account": account,
        "sid": sid,
        "csrf": csrf,
        "restricted": restricted,
        "landing": ROLE_LANDING.get(account.primary_role, "user"),
        "permissions": sorted(permissions_for(account.roles)),
    }


async def create_account(payload: dict[str, Any], actor: Account) -> Account:
    username = str(payload.get("username", "")).strip()
    password = str(payload.get("password") or "SaleBot@2026")
    roles = payload.get("roles") or [payload.get("primary_role", "user")]
    primary_role = payload.get("primary_role") or roles[0]
    if not username or len(username) < 3:
        raise DomainError("VALIDATION_ERROR", "username 至少 3 位", 422)
    if len(password) < 8:
        raise DomainError("VALIDATION_ERROR", "密码至少 8 位", 422)
    if not set(roles).issubset({"user", "agent", "reviewer", "admin"}):
        raise DomainError("VALIDATION_ERROR", "角色不合法", 422)
    if "user" in roles and len(roles) > 1:
        raise DomainError("VALIDATION_ERROR", "user 不能与内部角色混用", 422)
    if primary_role not in roles:
        raise DomainError("VALIDATION_ERROR", "primary_role 必须属于 roles", 422)
    if await find_account(username):
        raise DomainError("ACCOUNT_EXISTS", "账号已存在", 409)
    account = Account(
        id=gen_id("acc"),
        username=username,
        email=payload.get("email") or None,
        phone=payload.get("phone") or None,
        password_hash=hash_password(password),
        display_name=payload.get("display_name") or username,
        roles=roles,
        primary_role=primary_role,
        work_no=payload.get("work_no") or (f"W{secrets.randbelow(9000) + 1000}" if primary_role != "user" else None),
        dept_id=payload.get("dept_id", ""),
        max_concurrent=int(payload.get("max_concurrent", 3)),
        must_change_password=bool(payload.get("must_change_password", False)),
    )
    async with SessionLocal() as db:
        db.add(account)
        if primary_role == "user":
            db.add(CustomerProfile(account_id=account.id, nickname=account.display_name))
        await db.commit()
        await db.refresh(account)
    # 阶段 3 营销奖励：注册奖励与邀请绑定（失败不影响账号创建主链路）
    if primary_role == "user":
        try:
            from app.modules.mall import marketing

            await marketing.on_registered(account.id, str(payload.get("inviter_account_id") or "").strip())
        except Exception as exc:  # noqa: BLE001
            import logging

            logging.getLogger("identity.account").warning("marketing register reward failed: %s", exc)
    return account


async def update_account(account_id: str, payload: dict[str, Any]) -> Account:
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if not account:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        for key in ["display_name", "avatar", "dept_id", "work_no"]:
            if key in payload:
                setattr(account, key, payload[key])
        if "max_concurrent" in payload:
            account.max_concurrent = int(payload["max_concurrent"])
        if "email" in payload:
            if payload["email"] and "***" in str(payload["email"]):
                raise DomainError("VALIDATION_ERROR", "邮箱为掩码值，请填写完整新邮箱或留空不修改", 422)
            account.email = payload["email"] or None
        if "phone" in payload:
            if payload["phone"] and "****" in str(payload["phone"]):
                raise DomainError("VALIDATION_ERROR", "手机号为掩码值，请填写完整新手机号或留空不修改", 422)
            account.phone = payload["phone"] or None
        revoke = False
        if "roles" in payload:
            roles = payload["roles"]
            if not set(roles).issubset({"user", "agent", "reviewer", "admin"}):
                raise DomainError("VALIDATION_ERROR", "角色不合法", 422)
            if "user" in roles and len(roles) > 1:
                raise DomainError("VALIDATION_ERROR", "user 不能与内部角色混用", 422)
            account.roles = roles
            revoke = True
        if "primary_role" in payload:
            if payload["primary_role"] not in account.roles:
                raise DomainError("VALIDATION_ERROR", "primary_role 必须属于 roles", 422)
            account.primary_role = payload["primary_role"]
        if "status" in payload:
            if account.primary_role == "admin" and int(payload["status"]) == 0:
                result = await db.execute(select(Account).where(Account.primary_role == "admin", Account.status == 1))
                if len(result.scalars().all()) <= 1:
                    raise DomainError("ACCOUNT_LAST_ADMIN", "不能停用最后一个管理员", 409)
            account.status = int(payload["status"])
            if account.status == 0:
                revoke = True
        await db.commit()
        await db.refresh(account)
    if revoke:
        await revoke_account_sessions(account_id)
    return account


async def reset_password(account_id: str) -> str:
    temp = "Sb" + secrets.token_urlsafe(9) + "!"
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if not account:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        account.password_hash = hash_password(temp)
        account.must_change_password = True
        await db.commit()
    await revoke_account_sessions(account_id)
    return temp


async def change_password(account: Account, old_password: str, new_password: str) -> None:
    if not verify_password(old_password, account.password_hash):
        raise DomainError("AUTH_INVALID_CREDENTIALS", "原密码错误", 401)
    if len(new_password) < 10 or sum(c.isdigit() for c in new_password) == 0:
        raise DomainError("VALIDATION_ERROR", "新密码至少 10 位且包含数字", 422)
    account.password_hash = hash_password(new_password)
    account.must_change_password = False
    async with SessionLocal() as db:
        db.add(account)
        await db.commit()
    await revoke_account_sessions(account.id)


async def list_accounts(role: str = "", status: int | None = None, q: str = "", page: int = 1, page_size: int = 50) -> dict[str, Any]:
    async with SessionLocal() as db:
        stmt = select(Account)
        if role:
            stmt = stmt.where(Account.primary_role == role)
        if status is not None:
            stmt = stmt.where(Account.status == status)
        if q:
            stmt = stmt.where(or_(Account.username.contains(q), Account.display_name.contains(q)))
        result = await db.execute(stmt.order_by(Account.created_at.desc()).limit(page_size).offset((page - 1) * page_size))
        accounts = result.scalars().all()
        return {"items": [account_public(a) for a in accounts], "total": len(accounts), "page": page, "page_size": page_size}
