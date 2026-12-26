from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.bootstrap.models import Account, CustomerProfile
from app.platform.identity.auth import (
    account_public,
    clear_auth_cookies,
    current_account,
    logout_session,
    mfa_enroll,
    mfa_verify,
    permissions_for,
    read_session,
    set_auth_cookies,
)
from app.platform.identity.service import change_password, login
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok
from app.shared.redis_client import redis_client

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])


@router.post("/login")
async def login_endpoint(payload: dict[str, Any], request: Request):
    result = await login(payload.get("identifier", ""), payload.get("password", ""), request, payload.get("mfa_code", ""))
    account = result.pop("account")
    body = ok({
        "account": account_public(account, reveal_contact=True),
        "landing": result["landing"],
        "permissions": result["permissions"],
        "restricted": result["restricted"],
        "mfa_required": result["restricted"],
    })
    response = JSONResponse(body)
    set_auth_cookies(response, result["sid"], result["csrf"], request.headers.get("x-client-app"))
    return response


@router.get("/me")
async def me(request: Request, account: Account = Depends(current_account)):
    session = await read_session(request)
    return ok({
        "account": account_public(account, reveal_contact=True),
        "permissions": sorted(permissions_for(account.roles)),
        "restricted": bool(session.get("restricted")),
        "csrf_token": session.get("csrf"),
    })


@router.post("/logout")
async def logout(request: Request, account: Account = Depends(current_account)):
    await logout_session(request)
    response = JSONResponse(ok({"logged_out": True}))
    clear_auth_cookies(response, request.headers.get("x-client-app"))
    return response


@router.patch("/profile")
async def profile(payload: dict[str, Any], request: Request, account: Account = Depends(current_account)):
    for key in ["display_name", "avatar"]:
        if key in payload:
            setattr(account, key, str(payload[key]))
    if "email" in payload:
        account.email = payload["email"] or None
    if "phone" in payload:
        account.phone = payload["phone"] or None
    async with SessionLocal() as db:
        db.add(account)
        if account.primary_role == "user":
            customer = await db.get(CustomerProfile, account.id)
            if customer:
                customer.nickname = account.display_name
        await db.commit()
        await db.refresh(account)
    return ok(account_public(account, reveal_contact=True))


@router.post("/password")
async def password(payload: dict[str, Any], account: Account = Depends(current_account)):
    await change_password(account, payload.get("old_password", ""), payload.get("new_password", ""))
    return ok({"changed": True, "relogin_required": True})


@router.post("/ws-ticket")
async def ws_ticket(account: Account = Depends(current_account)):
    ticket = secrets.token_urlsafe(24)
    await redis_client.set(f"auth:ws-ticket:{ticket}", account.id, ex=60)
    return ok({"ticket": ticket, "expires_in": 60})


@router.post("/mfa/enroll")
async def enroll(account: Account = Depends(current_account)):
    from app.shared.config import settings


    if settings.mfa_enrollment_policy == "admin_approval":
        approved = await redis_client.get(f"mfa:enroll_approved:{account.id}")
        if not approved:
            raise DomainError("MFA_ENROLLMENT_NOT_APPROVED", "MFA 绑定需先由管理员审批", 403)
        await redis_client.delete(f"mfa:enroll_approved:{account.id}")
    result = mfa_enroll(account)
    async with SessionLocal() as db:
        db.add(account)
        await db.commit()
    await redis_client.delete(f"mfa:recovery:{account.id}")
    if result["recovery_codes"]:
        await redis_client.sadd(f"mfa:recovery:{account.id}", *result["recovery_codes"])
    return ok(result)


@router.post("/mfa/verify")
async def verify(payload: dict[str, Any], request: Request, account: Account = Depends(current_account)):
    if not mfa_verify(account, payload.get("code", "")):
        raise DomainError("AUTH_MFA_INVALID", "MFA 验证码错误", 401)
    account.mfa_enabled = True
    async with SessionLocal() as db:
        db.add(account)
        await db.commit()
    session = await read_session(request)
    session["restricted"] = False
    import json

    await redis_client.set(f"auth:sid:{session['sid']}", json.dumps(session), ex=43200)
    return ok({"mfa_enabled": True, "restricted": False})


@router.post("/mfa/recovery")
async def recovery(payload: dict[str, Any], request: Request, account: Account = Depends(current_account)):
    code = payload.get("code", "")
    if not await redis_client.sismember(f"mfa:recovery:{account.id}", code):
        raise DomainError("AUTH_MFA_INVALID", "恢复码无效", 401)
    await redis_client.srem(f"mfa:recovery:{account.id}", code)
    account.mfa_enabled = True
    async with SessionLocal() as db:
        db.add(account)
        await db.commit()
    session = await read_session(request)
    session["restricted"] = False
    import json

    await redis_client.set(f"auth:sid:{session['sid']}", json.dumps(session), ex=43200)
    return ok({"recovered": True, "restricted": False})
