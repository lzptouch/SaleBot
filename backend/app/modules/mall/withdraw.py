"""余额提现：申请、审核、出款与驳回回滚。

资金路径：
`pending` 时冻结余额（balance 不变，frozen 增加）→ `approved` → `paid` 时同时扣减 balance/frozen；
`rejected`/`cancelled` 时解冻。每步写资产流水并以 ref_id 幂等，避免重复出款。
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import SystemConfig
from app.modules.mall import member
from app.modules.mall.models import MallWithdrawRequest
from app.modules.mall.money import money
from app.modules.mall.wallet import (
    freeze_balance,
    settle_frozen,
    unfreeze_balance,
)
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.serialization import model_dict

CONFIG_KEY = "mall_withdraw"
DEFAULT_CONFIG: dict[str, Any] = {
    "enabled": True,
    "min_amount": 1.0,
    "max_amount": 100000.0,
    "fee_rate": 0.0,
    "channels": ["manual", "wechat", "alipay"],
}
CHANNELS = {"manual", "wechat", "alipay"}


def _gen_withdraw_no() -> str:
    return f"WD{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}"


async def get_config() -> dict[str, Any]:
    config = dict(DEFAULT_CONFIG)
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
    if row and row.config_value:
        try:
            stored = json.loads(row.config_value)
            if isinstance(stored, dict):
                for key in config:
                    if key in stored:
                        config[key] = stored[key]
        except (TypeError, ValueError) as exc:
            get_logger("mall.config").warning("config parse failed key=%s: %s", CONFIG_KEY, exc)
    return config


async def save_config(payload: dict[str, Any]) -> dict[str, Any]:
    config = await get_config()
    if "enabled" in payload:
        config["enabled"] = bool(payload["enabled"])
    if "min_amount" in payload:
        config["min_amount"] = float(max(0, float(payload["min_amount"])))
    if "max_amount" in payload:
        config["max_amount"] = float(max(config["min_amount"], float(payload["max_amount"])))
    if "fee_rate" in payload:
        rate = float(payload["fee_rate"])
        if rate < 0 or rate > 1:
            raise DomainError("VALIDATION_ERROR", "手续费率必须在 0~1 之间", 422)
        config["fee_rate"] = rate
    if "channels" in payload:
        channels = payload.get("channels")
        if not isinstance(channels, list) or not channels:
            raise DomainError("VALIDATION_ERROR", "提现渠道不能为空", 422)
        invalid = [str(c) for c in channels if c not in CHANNELS]
        if invalid:
            raise DomainError("VALIDATION_ERROR", f"不支持的提现渠道：{','.join(invalid)}", 422)
        config["channels"] = list(dict.fromkeys(str(c) for c in channels))
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            value = json.dumps(config, ensure_ascii=False)
            if row is None:
                row = SystemConfig(
                    config_key=CONFIG_KEY,
                    config_value=value,
                    value_type="json",
                    category="mall",
                    description="商城提现配置",
                )
                db.add(row)
            else:
                row.config_value = value
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
    return config


def _request_dict(row: MallWithdrawRequest) -> dict[str, Any]:
    data = model_dict(row)
    for key in ("amount", "fee_amount", "actual_amount"):
        data[key] = float(getattr(row, key) or 0)
    return data


async def apply(
    account_id: str,
    amount: Any,
    *,
    pay_password: str,
    channel: str = "manual",
    account_info: str = "",
    request_id: str = "",
) -> dict[str, Any]:
    config = await get_config()
    if not config.get("enabled", True):
        raise DomainError("MALL_WITHDRAW_DISABLED", "提现功能暂未开启", 403)
    value = money(amount)
    if value < money(config.get("min_amount", 1)):
        raise DomainError("MALL_WITHDRAW_AMOUNT_INVALID", "提现金额低于最低限额", 422)
    if value > money(config.get("max_amount", 100000)):
        raise DomainError("MALL_WITHDRAW_AMOUNT_INVALID", "提现金额超过单笔限额", 422)
    if channel not in CHANNELS or channel not in config.get("channels", []):
        raise DomainError("VALIDATION_ERROR", "不支持的提现渠道", 422)
    if not str(account_info or "").strip():
        raise DomainError("VALIDATION_ERROR", "请填写收款账户信息", 422)
    await member.verify_pay_password(account_id, pay_password)
    idempotency_key = f"{account_id}:{request_id}" if request_id else None
    fee = money(value * Decimal(str(config.get("fee_rate", 0))))
    async with SessionLocal() as db:
        async with db.begin():
            if idempotency_key:
                existing = await db.scalar(
                    select(MallWithdrawRequest).where(
                        MallWithdrawRequest.idempotency_key == idempotency_key
                    )
                )
                if existing:
                    return {**_request_dict(existing), "idempotent": True}
            request = MallWithdrawRequest(
                withdraw_no=_gen_withdraw_no(),
                account_id=account_id,
                amount=value,
                fee_amount=fee,
                actual_amount=money(value - fee),
                channel=channel,
                account_info=str(account_info).strip()[:255],
                status="pending",
                idempotency_key=idempotency_key,
            )
            db.add(request)
            await db.flush()
            await freeze_balance(
                db, account_id, value, ref_id=f"withdraw:{request.id}:freeze"
            )
            return {**_request_dict(request), "idempotent": False}


async def list_requests(
    account_id: str,
    *,
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    admin_view: bool = False,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallWithdrawRequest)
        if not admin_view:
            stmt = stmt.where(MallWithdrawRequest.account_id == account_id)
        if status:
            stmt = stmt.where(MallWithdrawRequest.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallWithdrawRequest.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return {
            "items": [_request_dict(row) for row in rows],
            "total": int(total or 0),
            "page": page,
            "page_size": page_size,
        }


async def cancel(account_id: str, request_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.scalar(
                select(MallWithdrawRequest)
                .where(MallWithdrawRequest.id == request_id)
                .with_for_update()
            )
            if request is None or request.account_id != account_id:
                raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
            if request.status == "cancelled":
                return {**_request_dict(request), "idempotent": True}
            if request.status != "pending":
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    f"提现申请状态为 {request.status}，不可取消",
                    409,
                )
            request.status = "cancelled"
            await unfreeze_balance(
                db,
                account_id,
                money(request.amount),
                ref_id=f"withdraw:{request.id}:unfreeze",
            )
            return {**_request_dict(request), "idempotent": False}


async def review(
    request_id: str,
    action: str,
    *,
    reviewer_id: str,
    note: str = "",
) -> dict[str, Any]:
    if action not in {"approve", "reject"}:
        raise DomainError("VALIDATION_ERROR", "action 只能是 approve / reject", 422)
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.scalar(
                select(MallWithdrawRequest)
                .where(MallWithdrawRequest.id == request_id)
                .with_for_update()
            )
            if request is None:
                raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
            target = "approved" if action == "approve" else "rejected"
            if request.status == target:
                return {**_request_dict(request), "idempotent": True}
            if request.status != "pending":
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    f"提现申请状态为 {request.status}，不可执行该操作",
                    409,
                )
            request.status = target
            request.reviewed_by = reviewer_id
            request.reviewed_at = utcnow()
            request.reviewer_note = note[:255]
            if action == "reject":
                await unfreeze_balance(
                    db,
                    request.account_id,
                    money(request.amount),
                    ref_id=f"withdraw:{request.id}:unfreeze",
                )
            return {**_request_dict(request), "idempotent": False}


async def pay(request_id: str, *, operator_id: str, note: str = "") -> dict[str, Any]:
    if not str(note or "").strip():
        raise DomainError("VALIDATION_ERROR", "请填写打款备注", 422)
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.scalar(
                select(MallWithdrawRequest)
                .where(MallWithdrawRequest.id == request_id)
                .with_for_update()
            )
            if request is None:
                raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
            if request.status == "paid":
                return {**_request_dict(request), "idempotent": True}
            if request.status != "approved":
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    "仅审核通过的提现申请可以出款",
                    409,
                )
            await settle_frozen(
                db,
                request.account_id,
                money(request.amount),
                ref_id=f"withdraw:{request.id}:settle",
                reason="withdraw_paid",
            )
            request.status = "paid"
            request.paid_at = utcnow()
            request.reviewed_by = request.reviewed_by or operator_id
            request.reviewer_note = (request.reviewer_note or note)[:255]
            return {**_request_dict(request), "idempotent": False}


__all__ = [
    "CHANNELS",
    "apply",
    "cancel",
    "get_config",
    "list_requests",
    "pay",
    "review",
    "save_config",
]
