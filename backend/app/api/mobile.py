"""用户 App 设备注册、通知偏好与推送令牌管理。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request

from app.platform.identity import consent
from app.platform.identity.auth import current_account
from app.platform.push import service as push
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/mobile", tags=["移动设备与推送"])


def _require_current_mobile_install(request: Request) -> str:
    session = getattr(request.state, "session", None) or {}
    if session.get("kind") != "mobile_access":
        raise DomainError("AUTH_REQUIRED", "请使用移动端登录会话", 401)
    install_id = str(session.get("device_id") or "")
    if not install_id:
        raise DomainError("AUTH_REQUIRED", "移动会话缺少设备标识", 401)
    return install_id


@router.post("/devices")
async def register_device(payload: dict[str, Any], request: Request, account=Depends(current_account)):
    """注册/刷新当前安装设备；只能登记与当前移动会话一致的 install_id。"""
    current_install = _require_current_mobile_install(request)
    if str(payload.get("install_id") or "") != current_install:
        raise DomainError("MOBILE_DEVICE_MISMATCH", "只能注册当前登录设备", 403)
    return ok(await push.register_device(account.id, payload))


@router.delete("/devices/{device_ref}")
async def unregister_device(device_ref: str, request: Request, account=Depends(current_account)):
    current_install = _require_current_mobile_install(request)
    return ok(await push.unregister_device(account.id, device_ref, current_install))


@router.get("/notification-preferences")
async def get_notification_preferences(account=Depends(current_account)):
    return ok(await push.get_preferences(account.id))


@router.patch("/notification-preferences")
async def update_notification_preferences(payload: dict[str, Any], account=Depends(current_account)):
    return ok(
        await push.update_preferences(
            account.id,
            payload,
            actor_role=account.primary_role,
        )
    )


@router.post("/privacy-consent")
async def record_privacy_consent(payload: dict[str, Any], request: Request, account=Depends(current_account)):
    """记录当前移动安装的隐私政策同意回执；安装标识必须与当前移动会话一致。"""
    current_install = _require_current_mobile_install(request)
    if str(payload.get("install_id") or "") != current_install:
        raise DomainError("MOBILE_DEVICE_MISMATCH", "只能登记当前登录设备的隐私同意", 403)
    result = await consent.record_consent(
        account.id,
        install_id=current_install,
        version=str(payload.get("version") or ""),
        accepted_at=payload.get("accepted_at"),
        source=str(payload.get("source") or "mobile"),
    )
    return ok(result)
