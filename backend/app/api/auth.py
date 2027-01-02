from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.bootstrap.models import Account, CustomerProfile
from app.platform.identity import lifecycle, mobile_auth, wechat_mini
from app.platform.identity.auth import (
    account_public,
    clear_auth_cookies,
    current_account,
    logout_session,
    mfa_enroll,
    mfa_verify,
    permissions_for,
    read_session,
    revoke_account_sessions,
    set_auth_cookies,
)
from app.platform.identity.service import authenticate_account, change_password, login
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok
from app.shared.redis_client import redis_client

router = APIRouter(prefix="/api/v1/auth", tags=["认证"])


@router.post("/wechat/mini/login")
async def wechat_mini_login(payload: dict[str, Any], response: Response):
    """微信 code 快捷登录；未绑定返回绑定票据，已启用 MFA 返回 MFA 票据。"""
    response.headers["Cache-Control"] = "no-store"
    await wechat_mini.ensure_production_safe()
    return ok(
        await wechat_mini.login(
            str(payload.get("code") or ""),
            str(payload.get("device_id") or payload.get("install_id") or ""),
        )
    )


@router.post("/wechat/mini/bind")
async def wechat_mini_bind(payload: dict[str, Any], request: Request, response: Response):
    """将当前微信绑定到已有 SaleBot 账号，成功后直接签发移动会话。"""
    response.headers["Cache-Control"] = "no-store"
    await wechat_mini.ensure_production_safe()
    return ok(
        await wechat_mini.bind(
            str(payload.get("bind_token") or ""),
            str(payload.get("identifier") or ""),
            str(payload.get("password") or ""),
            str(payload.get("mfa_code") or ""),
            str(payload.get("device_id") or payload.get("install_id") or ""),
            request,
        )
    )


@router.post("/wechat/mini/mfa")
async def wechat_mini_mfa(payload: dict[str, Any], response: Response):
    """完成微信快捷登录的 MFA 步骤。"""
    response.headers["Cache-Control"] = "no-store"
    return ok(
        await wechat_mini.verify_mfa(
            str(payload.get("mfa_token") or ""),
            str(payload.get("mfa_code") or ""),
            str(payload.get("device_id") or payload.get("install_id") or ""),
        )
    )


@router.get("/wechat/mini/binding")
async def wechat_mini_binding(account: Account = Depends(current_account)):
    """当前账号的小程序微信绑定摘要（openid 打码）。"""
    return ok({"binding": await wechat_mini.binding_info(account.id)})


@router.post("/wechat/mini/unbind")
async def wechat_mini_unbind(payload: dict[str, Any], request: Request, response: Response, account: Account = Depends(current_account)):
    """解绑当前账号的小程序微信身份，必须重新验证密码与已启用的 MFA。"""
    response.headers["Cache-Control"] = "no-store"
    return ok(
        await wechat_mini.unbind(
            account,
            str(payload.get("password") or ""),
            str(payload.get("mfa_code") or ""),
            request,
        )
    )


@router.post("/mobile/login")
async def mobile_login_endpoint(payload: dict[str, Any], request: Request, response: Response):
    response.headers["Cache-Control"] = "no-store"
    device_id = mobile_auth.normalize_device_id(payload.get("device_id"))
    account, restricted = await authenticate_account(
        str(payload.get("identifier") or ""),
        str(payload.get("password") or ""),
        request,
        str(payload.get("mfa_code") or ""),
        enforce_enrolled_mfa=True,
    )
    if account.primary_role != "user":
        raise DomainError("MOBILE_USER_ONLY", "该账号不能登录用户 App", 403)
    if restricted:
        raise DomainError("MOBILE_MFA_SETUP_REQUIRED", "请先完成 MFA 绑定后再登录", 403)
    return ok(await mobile_auth.issue_mobile_session(account, device_id))


@router.post("/mobile/refresh")
async def mobile_refresh_endpoint(payload: dict[str, Any], response: Response):
    response.headers["Cache-Control"] = "no-store"
    tokens = await mobile_auth.rotate_mobile_session(
        str(payload.get("refresh_token") or ""),
        payload.get("device_id"),
    )
    return ok(tokens)


@router.post("/mobile/logout")
async def mobile_logout_endpoint(request: Request, response: Response, account: Account = Depends(current_account)):
    response.headers["Cache-Control"] = "no-store"
    session = request.state.session
    if session.get("kind") != "mobile_access":
        raise DomainError("VALIDATION_ERROR", "当前不是移动会话", 400)
    await mobile_auth.revoke_mobile_family(str(session.get("family_id") or ""))
    return ok({"logged_out": True})


@router.post("/mobile/revoke-all")
async def mobile_revoke_all_endpoint(response: Response, account: Account = Depends(current_account)):
    response.headers["Cache-Control"] = "no-store"
    return ok({"revoked": await revoke_account_sessions(account.id)})


@router.post("/mobile/password/request")
async def mobile_password_reset_request(payload: dict[str, Any], request: Request):
    """发送找回密码验证码；响应不区分账号是否存在。"""
    ip = request.client.host if request.client else ""
    return ok(
        await lifecycle.request_password_reset(
            str(payload.get("identifier") or ""),
            ip=ip,
        )
    )


@router.post("/mobile/password/reset")
async def mobile_password_reset(payload: dict[str, Any]):
    """使用绑定手机号验证码重置密码；成功后撤销该账号全部会话。"""
    return ok(
        await lifecycle.confirm_password_reset(
            str(payload.get("identifier") or ""),
            str(payload.get("code") or ""),
            str(payload.get("new_password") or ""),
        )
    )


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


@router.get("/account/deletion")
async def account_deletion_status(account: Account = Depends(current_account)):
    return ok(await lifecycle.deletion_status(account.id))


@router.post("/account/deletion")
async def request_account_deletion(payload: dict[str, Any], account: Account = Depends(current_account)):
    return ok(
        await lifecycle.request_account_deletion(
            account,
            str(payload.get("password") or ""),
            str(payload.get("reason") or ""),
            str(payload.get("mfa_code") or ""),
        )
    )


@router.post("/account/deletion/cancel")
async def cancel_account_deletion(account: Account = Depends(current_account)):
    return ok(await lifecycle.cancel_account_deletion(account))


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
