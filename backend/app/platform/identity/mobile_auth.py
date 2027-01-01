"""用户 App 令牌认证。

与浏览器 Cookie 会话隔离：
- 短期不透明 access token 存 Redis，只通过 ``Authorization: Bearer`` 使用；
- 高熵 refresh token 只把带服务端 pepper 的摘要写入 MySQL；
- refresh 每次轮换，旧 token 重放会撤销整个 family；
- 移动端只允许 ``primary_role=user`` 的账号登录。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update

from app.bootstrap.models import Account, MobileRefreshToken
from app.platform.identity.auth import account_public, permissions_for
from app.shared.config import settings
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client

ACCESS_PREFIX = "mba_"
REFRESH_PREFIX = "mbr_"
_DEVICE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{7,127}$")


def normalize_device_id(raw: Any) -> str:
    value = str(raw or "").strip()
    if not _DEVICE_ID_RE.fullmatch(value):
        raise DomainError("VALIDATION_ERROR", "device_id 必须是 8–128 位安装标识", 422)
    return value


def _access_key(token: str) -> str:
    return f"auth:mobile:access:{token}"


def _family_index_key(family_id: str) -> str:
    return f"auth:mobile:family:{family_id}"


def _refresh_digest(token: str) -> str:
    return hmac.new(settings.mobile_token_pepper.encode(), token.encode(), hashlib.sha256).hexdigest()


def _new_refresh_token(now: datetime, family_expires_at: datetime) -> tuple[str, str, datetime]:
    raw = REFRESH_PREFIX + secrets.token_urlsafe(48)
    expires_at = min(now + timedelta(seconds=max(60, settings.mobile_refresh_ttl)), family_expires_at)
    return raw, _refresh_digest(raw), expires_at


async def _replace_family_access(account: Account, device_id: str, family_id: str) -> tuple[str, int]:
    """每个设备会话只保留一个当前 access token，刷新后旧 access 立即失效。"""
    index_key = _family_index_key(family_id)
    previous = await redis_client.smembers(index_key)
    if previous:
        await redis_client.delete(*(_access_key(item) for item in previous))
    token = ACCESS_PREFIX + secrets.token_urlsafe(32)
    access_ttl = max(30, settings.mobile_access_ttl)
    payload = {
        "kind": "mobile_access",
        "account_id": account.id,
        "device_id": device_id,
        "family_id": family_id,
        "roles": account.roles,
        "primary_role": account.primary_role,
        "restricted": False,
        "created_at": datetime.now(UTC).isoformat(),
    }
    await redis_client.set(_access_key(token), json.dumps(payload), ex=access_ttl)
    await redis_client.delete(index_key)
    await redis_client.sadd(index_key, token)
    await redis_client.expire(index_key, max(settings.mobile_refresh_max_ttl, access_ttl))
    return token, access_ttl


async def _revoke_family_access(family_id: str) -> None:
    index_key = _family_index_key(family_id)
    tokens = await redis_client.smembers(index_key)
    if tokens:
        await redis_client.delete(*(_access_key(item) for item in tokens))
    await redis_client.delete(index_key)


def _session_payload(account: Account, access_token: str, refresh_token: str, access_ttl: int, refresh_ttl: int) -> dict[str, Any]:
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "Bearer",
        "expires_in": access_ttl,
        "refresh_expires_in": refresh_ttl,
        "account": account_public(account, reveal_contact=True),
        "permissions": sorted(permissions_for(account.roles)),
        "restricted": False,
    }


async def issue_mobile_session(account: Account, device_id: str) -> dict[str, Any]:
    device_id = normalize_device_id(device_id)
    now = utcnow()
    family_id = gen_id("mrf")
    family_expires_at = now + timedelta(seconds=max(3600, settings.mobile_refresh_max_ttl))
    raw_refresh, digest, expires_at = _new_refresh_token(now, family_expires_at)
    row = MobileRefreshToken(
        id=gen_id("mrt"),
        account_id=account.id,
        device_id=device_id,
        family_id=family_id,
        token_hash=digest,
        expires_at=expires_at,
        family_expires_at=family_expires_at,
    )
    async with SessionLocal() as db:
        db.add(row)
        await db.commit()
    access_token, access_ttl = await _replace_family_access(account, device_id, family_id)
    refresh_ttl = max(0, int((expires_at - now).total_seconds()))
    return _session_payload(account, access_token, raw_refresh, access_ttl, refresh_ttl)


async def _revoke_family_in_db(db: Any, family_id: str, now: datetime) -> None:
    await db.execute(
        update(MobileRefreshToken)
        .where(MobileRefreshToken.family_id == family_id, MobileRefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )


async def rotate_mobile_session(refresh_token: str, device_id: str | None = None) -> dict[str, Any]:
    """轮换 refresh token。

    已轮换或已撤销的 token 被再次使用时撤销整个 family；并发刷新与 token 重放
    通过 ``SELECT ... FOR UPDATE`` 串行化。
    """
    submitted = str(refresh_token or "").strip()
    if not submitted.startswith(REFRESH_PREFIX):
        raise DomainError("AUTH_REFRESH_INVALID", "登录状态已过期，请重新登录", 401)
    expected_device = normalize_device_id(device_id) if device_id else ""
    now = utcnow()
    digest = _refresh_digest(submitted)
    reuse_family = ""
    stale_access_family = ""
    expired = False
    disabled = False
    forbidden_role = False
    access_token = ""
    access_ttl = 0
    raw_refresh = ""
    expires_at = now
    account_obj: Account | None = None

    async with SessionLocal() as db:
        row = await db.scalar(
            select(MobileRefreshToken).where(MobileRefreshToken.token_hash == digest).with_for_update()
        )
        if row is None:
            raise DomainError("AUTH_REFRESH_INVALID", "登录状态已过期，请重新登录", 401)
        if row.revoked_at is not None or row.rotated_at is not None:
            await _revoke_family_in_db(db, row.family_id, now)
            await db.commit()
            reuse_family = row.family_id
        elif row.expires_at <= now or row.family_expires_at <= now:
            row.revoked_at = now
            await db.commit()
            expired = True
        elif expected_device and row.device_id != expected_device:
            await _revoke_family_in_db(db, row.family_id, now)
            await db.commit()
            reuse_family = row.family_id
        else:
            account_obj = await db.get(Account, row.account_id)
            if account_obj is None or account_obj.status != 1:
                await _revoke_family_in_db(db, row.family_id, now)
                await db.commit()
                disabled = True
                stale_access_family = row.family_id
            elif account_obj.primary_role != "user":
                await _revoke_family_in_db(db, row.family_id, now)
                await db.commit()
                forbidden_role = True
                stale_access_family = row.family_id
            else:
                new_id = gen_id("mrt")
                raw_refresh, new_digest, expires_at = _new_refresh_token(now, row.family_expires_at)
                new_row = MobileRefreshToken(
                    id=new_id,
                    account_id=row.account_id,
                    device_id=row.device_id,
                    family_id=row.family_id,
                    token_hash=new_digest,
                    expires_at=expires_at,
                    family_expires_at=row.family_expires_at,
                )
                row.rotated_at = now
                row.replaced_by_id = new_id
                db.add(new_row)
                await db.commit()
                access_token, access_ttl = await _replace_family_access(account_obj, row.device_id, row.family_id)

    if reuse_family:
        await _revoke_family_access(reuse_family)
        raise DomainError("AUTH_REFRESH_REUSED", "登录状态异常，请重新登录", 401)
    if stale_access_family:
        await _revoke_family_access(stale_access_family)
    if expired:
        raise DomainError("AUTH_REFRESH_INVALID", "登录状态已过期，请重新登录", 401)
    if disabled:
        raise DomainError("ACCOUNT_DISABLED", "账号已停用", 401)
    if forbidden_role:
        raise DomainError("MOBILE_USER_ONLY", "该账号不能登录用户 App", 403)
    if account_obj is None:
        raise DomainError("AUTH_REFRESH_INVALID", "登录状态已过期，请重新登录", 401)
    refresh_ttl = max(0, int((expires_at - now).total_seconds()))
    return _session_payload(account_obj, access_token, raw_refresh, access_ttl, refresh_ttl)


async def load_mobile_access_session(access_token: str) -> dict[str, Any] | None:
    if not access_token.startswith(ACCESS_PREFIX):
        return None
    raw = await redis_client.get(_access_key(access_token))
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return data if data.get("kind") == "mobile_access" else None


async def revoke_mobile_family(family_id: str) -> int:
    """撤销一个设备会话的 refresh 与当前 access，幂等。"""
    if not family_id:
        return 0
    now = utcnow()
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MobileRefreshToken).where(
                    MobileRefreshToken.family_id == family_id,
                    MobileRefreshToken.revoked_at.is_(None),
                )
            )
        ).scalars().all()
        for row in rows:
            row.revoked_at = now
        await db.commit()
        count = len(rows)
    await _revoke_family_access(family_id)
    return count


async def revoke_all_mobile_sessions(account_id: str) -> int:
    """撤销账号全部移动会话，返回涉及的设备会话 family 数。"""
    if not account_id:
        return 0
    now = utcnow()
    async with SessionLocal() as db:
        families = (
            await db.execute(
                select(MobileRefreshToken.family_id)
                .where(
                    MobileRefreshToken.account_id == account_id,
                    MobileRefreshToken.revoked_at.is_(None),
                )
                .distinct()
            )
        ).scalars().all()
        await db.execute(
            update(MobileRefreshToken)
            .where(
                MobileRefreshToken.account_id == account_id,
                MobileRefreshToken.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        await db.commit()
    for family_id in families:
        await _revoke_family_access(str(family_id))
    return len(families)
