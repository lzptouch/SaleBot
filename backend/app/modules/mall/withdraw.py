"""余额提现：申请、审核、出款与驳回回滚。

资金路径：
`pending` 时冻结余额（balance 不变，frozen 增加）→ `approved` → `paid` 时同时扣减 balance/frozen；
`rejected`/`cancelled` 时解冻。每步写资产流水并以 ref_id 幂等，避免重复出款。
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update

from app.bootstrap.models import SystemConfig
from app.modules.mall import activity, member
from app.modules.mall.models import MallWithdrawAccount, MallWithdrawLog, MallWithdrawRequest
from app.modules.mall.money import money
from app.modules.mall.wallet import (
    freeze_balance,
    settle_frozen,
    unfreeze_balance,
)
from app.platform.identity.auth import decrypt_text, encrypt_text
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
    "daily_limit": 0,
    "channels": ["manual", "wechat", "alipay", "wechat_balance", "wechat_qr", "alipay_qr", "bank"],
    "sandbox_fail_channels": [],
}
CHANNELS = {"manual", "wechat", "alipay", "wechat_balance", "wechat_qr", "alipay_qr", "bank"}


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
    if "daily_limit" in payload:
        limit_value = int(payload["daily_limit"])
        if limit_value < 0:
            raise DomainError("VALIDATION_ERROR", "每日提现次数不能为负数（0 表示不限）", 422)
        config["daily_limit"] = limit_value
    if "sandbox_fail_channels" in payload:
        fail_channels = payload.get("sandbox_fail_channels") or []
        if not isinstance(fail_channels, list):
            raise DomainError("VALIDATION_ERROR", "sandbox_fail_channels 必须为数组", 422)
        config["sandbox_fail_channels"] = [str(c) for c in fail_channels if str(c) in CHANNELS]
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


def _mask_account_info(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    if len(text) <= 4:
        return "****"
    if len(text) <= 8:
        return text[:1] + "****" + text[-2:]
    return text[:2] + "******" + text[-4:]


def _account_dict(row: MallWithdrawAccount) -> dict[str, Any]:
    return {
        "id": row.id,
        "account_id": row.account_id,
        "channel": row.channel,
        "account_info": row.account_info_masked,
        "is_default": bool(row.is_default),
        "status": row.status,
        "created_at": row.created_at.isoformat() if row.created_at else "",
    }


async def _append_log(
    db,
    request_id: str,
    action: str,
    *,
    operator_id: str = "",
    note: str = "",
    detail: dict[str, Any] | None = None,
) -> None:
    db.add(
        MallWithdrawLog(
            request_id=request_id,
            action=action,
            operator_id=str(operator_id or "")[:64],
            note=str(note or "")[:255],
            detail=detail,
        )
    )


def _gen_payment_no() -> str:
    return f"PO{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}"


# ---------- 提现账户 ----------


async def list_accounts(account_id: str) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallWithdrawAccount)
                .where(MallWithdrawAccount.account_id == account_id, MallWithdrawAccount.status == "on")
                .order_by(MallWithdrawAccount.is_default.desc(), MallWithdrawAccount.created_at.desc())
            )
        ).scalars().all()
        return [_account_dict(row) for row in rows]


async def save_account(account_id: str, payload: dict[str, Any], account_row_id: str = "") -> dict[str, Any]:
    channel = str(payload.get("channel") or "manual")
    if channel not in CHANNELS:
        raise DomainError("VALIDATION_ERROR", "不支持的提现渠道", 422)
    account_info = str(payload.get("account_info") or "").strip()
    if not account_info:
        raise DomainError("VALIDATION_ERROR", "请填写收款账户信息", 422)
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallWithdrawAccount, account_row_id) if account_row_id else None
            if account_row_id and (row is None or row.account_id != account_id):
                raise DomainError("MALL_WITHDRAW_ACCOUNT_NOT_FOUND", "提现账户不存在", 404)
            if row is None:
                count = await db.scalar(
                    select(func.count()).select_from(MallWithdrawAccount).where(
                        MallWithdrawAccount.account_id == account_id,
                        MallWithdrawAccount.status == "on",
                    )
                )
                if int(count or 0) >= 10:
                    raise DomainError("MALL_WITHDRAW_ACCOUNT_LIMIT", "最多保存 10 个提现账户", 409)
                row = MallWithdrawAccount(account_id=account_id)
                db.add(row)
            is_default = bool(payload.get("is_default", row.is_default))
            if is_default:
                await db.execute(
                    update(MallWithdrawAccount)
                    .where(MallWithdrawAccount.account_id == account_id, MallWithdrawAccount.id != (row.id or ""))
                    .values(is_default=False)
                )
            row.channel = channel
            row.account_info = encrypt_text(account_info)[:1024]
            row.account_info_masked = _mask_account_info(account_info)
            row.is_default = is_default
            row.status = "on"
            await db.flush()
            await db.refresh(row)
            return _account_dict(row)


async def delete_account(account_id: str, account_row_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallWithdrawAccount, account_row_id)
            if row is None or row.account_id != account_id:
                raise DomainError("MALL_WITHDRAW_ACCOUNT_NOT_FOUND", "提现账户不存在", 404)
            row.status = "off"
            row.is_default = False
            return {"id": account_row_id, "deleted": True}


async def apply(
    account_id: str,
    amount: Any,
    *,
    pay_password: str,
    channel: str = "manual",
    account_info: str = "",
    request_id: str = "",
    withdraw_account_id: str = "",
) -> dict[str, Any]:
    config = await get_config()
    if not config.get("enabled", True):
        raise DomainError("MALL_WITHDRAW_DISABLED", "提现功能暂未开启", 403)
    value = money(amount)
    if value < money(config.get("min_amount", 1)):
        raise DomainError("MALL_WITHDRAW_AMOUNT_INVALID", "提现金额低于最低限额", 422)
    if value > money(config.get("max_amount", 100000)):
        raise DomainError("MALL_WITHDRAW_AMOUNT_INVALID", "提现金额超过单笔限额", 422)
    await member.verify_pay_password(account_id, pay_password)
    idempotency_key = f"{account_id}:{request_id}" if request_id else None
    fee = money(value * Decimal(str(config.get("fee_rate", 0))))
    moment = utcnow()
    day_start = datetime.combine(activity.business_day(moment), datetime.min.time()) - activity.BUSINESS_TZ_OFFSET
    day_end = day_start + timedelta(days=1)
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
            plain_info = str(account_info or "").strip()
            if withdraw_account_id:
                saved = await db.get(MallWithdrawAccount, withdraw_account_id)
                if saved is None or saved.account_id != account_id or saved.status != "on":
                    raise DomainError("MALL_WITHDRAW_ACCOUNT_NOT_FOUND", "提现账户不存在", 404)
                channel = saved.channel
                plain_info = decrypt_text(saved.account_info)
            if channel not in CHANNELS or channel not in config.get("channels", []):
                raise DomainError("VALIDATION_ERROR", "不支持的提现渠道", 422)
            if not plain_info:
                raise DomainError("VALIDATION_ERROR", "请填写收款账户信息", 422)
            daily_limit = int(config.get("daily_limit") or 0)
            if daily_limit:
                today_count = await db.scalar(
                    select(func.count()).select_from(MallWithdrawRequest).where(
                        MallWithdrawRequest.account_id == account_id,
                        MallWithdrawRequest.created_at >= day_start,
                        MallWithdrawRequest.created_at < day_end,
                        MallWithdrawRequest.status.notin_(["cancelled", "rejected", "failed"]),
                    )
                )
                if int(today_count or 0) >= daily_limit:
                    raise DomainError("MALL_WITHDRAW_DAILY_LIMIT", f"今日提现次数已用完（每日 {daily_limit} 次）", 409)
            request = MallWithdrawRequest(
                withdraw_no=_gen_withdraw_no(),
                account_id=account_id,
                amount=value,
                fee_amount=fee,
                actual_amount=money(value - fee),
                channel=channel,
                account_info=_mask_account_info(plain_info)[:255],
                status="pending",
                idempotency_key=idempotency_key,
                withdraw_account_id=withdraw_account_id,
            )
            db.add(request)
            await db.flush()
            await freeze_balance(
                db, account_id, value, ref_id=f"withdraw:{request.id}:freeze"
            )
            await _append_log(db, request.id, "apply", operator_id=account_id, note=f"申请提现 ¥{value:.2f}")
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
    page_size = max(1, min(page_size, 1000))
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
            await _append_log(db, request.id, "cancel", operator_id=account_id, note="用户取消提现申请")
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
                    ref_id=f"withdraw:{request.id}:unfreeze:{request.payout_attempts}",
                )
            await _append_log(
                db,
                request.id,
                action,
                operator_id=reviewer_id,
                note=note,
                detail={"status": target},
            )
            return {**_request_dict(request), "idempotent": False}


async def pay(request_id: str, *, operator_id: str, note: str = "") -> dict[str, Any]:
    if not str(note or "").strip():
        raise DomainError("VALIDATION_ERROR", "请填写打款备注", 422)
    config = await get_config()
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
            if request.status not in {"approved", "processing"}:
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    "仅审核通过的提现申请可以出款",
                    409,
                )
            request.payout_attempts = int(request.payout_attempts or 0) + 1
            fail_channels = set(config.get("sandbox_fail_channels") or [])
            if request.channel != "manual" and request.channel in fail_channels:
                request.status = "failed"
                request.last_error = "渠道出款失败（沙箱模拟）"
                await unfreeze_balance(
                    db,
                    request.account_id,
                    money(request.amount),
                    ref_id=f"withdraw:{request.id}:unfreeze",
                )
                await _append_log(
                    db,
                    request.id,
                    "failed",
                    operator_id=operator_id,
                    note=note,
                    detail={"reason": request.last_error, "attempt": request.payout_attempts},
                )
                return {**_request_dict(request), "idempotent": False}
            await settle_frozen(
                db,
                request.account_id,
                money(request.amount),
                ref_id=f"withdraw:{request.id}:settle",
                reason="withdraw_paid",
            )
            request.status = "paid"
            request.paid_at = utcnow()
            request.payment_no = request.payment_no or _gen_payment_no()
            request.voucher_url = request.voucher_url or f"sandbox://withdraw/{request.payment_no}"
            request.last_error = ""
            request.reviewed_by = request.reviewed_by or operator_id
            request.reviewer_note = (request.reviewer_note or note)[:255]
            await _append_log(
                db,
                request.id,
                "paid",
                operator_id=operator_id,
                note=note,
                detail={"payment_no": request.payment_no, "channel": request.channel, "attempt": request.payout_attempts},
            )
            return {**_request_dict(request), "idempotent": False}


async def start_processing(request_id: str, *, operator_id: str, note: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.scalar(
                select(MallWithdrawRequest).where(MallWithdrawRequest.id == request_id).with_for_update()
            )
            if request is None:
                raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
            if request.status == "processing":
                return {**_request_dict(request), "idempotent": True}
            if request.status != "approved":
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    f"提现申请状态为 {request.status}，不可开始出款",
                    409,
                )
            request.status = "processing"
            await _append_log(db, request.id, "processing", operator_id=operator_id, note=note)
            return {**_request_dict(request), "idempotent": False}


async def fail(request_id: str, *, operator_id: str, reason: str = "") -> dict[str, Any]:
    if not str(reason or "").strip():
        raise DomainError("VALIDATION_ERROR", "请填写出款失败原因", 422)
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.scalar(
                select(MallWithdrawRequest).where(MallWithdrawRequest.id == request_id).with_for_update()
            )
            if request is None:
                raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
            if request.status == "failed":
                return {**_request_dict(request), "idempotent": True}
            if request.status not in {"approved", "processing"}:
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    f"提现申请状态为 {request.status}，不可标记失败",
                    409,
                )
            request.status = "failed"
            request.last_error = str(reason)[:255]
            request.payout_attempts = int(request.payout_attempts or 0) + 1
            await unfreeze_balance(
                db,
                request.account_id,
                money(request.amount),
                ref_id=f"withdraw:{request.id}:unfreeze:{request.payout_attempts}",
            )
            await _append_log(
                db,
                request.id,
                "failed",
                operator_id=operator_id,
                note=str(reason)[:255],
            )
            return {**_request_dict(request), "idempotent": False}


async def retry(request_id: str, *, operator_id: str, note: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            request = await db.scalar(
                select(MallWithdrawRequest).where(MallWithdrawRequest.id == request_id).with_for_update()
            )
            if request is None:
                raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
            if request.status == "approved":
                return {**_request_dict(request), "idempotent": True}
            if request.status != "failed":
                raise DomainError(
                    "MALL_WITHDRAW_INVALID_TRANSITION",
                    f"提现申请状态为 {request.status}，不可重试",
                    409,
                )
            # 失败时已解冻，重试前重新冻结可用余额（新流水 ref 避免与首次冻结幂等冲突）
            request.payout_attempts = int(request.payout_attempts or 0) + 1
            await freeze_balance(
                db,
                request.account_id,
                money(request.amount),
                ref_id=f"withdraw:{request.id}:refreeze:{request.payout_attempts}",
            )
            request.status = "approved"
            request.last_error = ""
            await _append_log(db, request.id, "retry", operator_id=operator_id, note=note)
            return {**_request_dict(request), "idempotent": False}


async def get_request(account_id: str, request_id: str, *, admin_view: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        request = await db.get(MallWithdrawRequest, request_id)
        if request is None or (not admin_view and request.account_id != account_id):
            raise DomainError("MALL_WITHDRAW_NOT_FOUND", "提现申请不存在", 404)
        logs = (
            await db.execute(
                select(MallWithdrawLog)
                .where(MallWithdrawLog.request_id == request_id)
                .order_by(MallWithdrawLog.created_at)
            )
        ).scalars().all()
        data = _request_dict(request)
        data["logs"] = [model_dict(row) for row in logs]
        return data


async def export_csv(*, account_id: str = "", status: str = "") -> str:
    payload = await list_requests(account_id or "", status=status, page=1, page_size=1000, admin_view=not account_id)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(
        [
            "提现单号", "账号", "金额", "手续费", "实际到账", "渠道", "收款账户(脱敏)", "状态",
            "支付流水号", "创建时间", "审核时间", "打款时间", "备注",
        ]
    )
    for item in payload["items"]:
        writer.writerow(
            [
                item["withdraw_no"],
                item["account_id"],
                f"{item['amount']:.2f}",
                f"{item['fee_amount']:.2f}",
                f"{item['actual_amount']:.2f}",
                item["channel"],
                item["account_info"],
                item["status"],
                item.get("payment_no") or "",
                item.get("created_at") or "",
                item.get("reviewed_at") or "",
                item.get("paid_at") or "",
                item.get("reviewer_note") or "",
            ]
        )
    return buffer.getvalue()


__all__ = [
    "CHANNELS",
    "delete_account",
    "export_csv",
    "fail",
    "get_request",
    "apply",
    "cancel",
    "get_config",
    "list_accounts",
    "list_requests",
    "pay",
    "retry",
    "review",
    "save_account",
    "save_config",
    "start_processing",
]
