"""余额充值：模板、充值订单、支付发起与回调入账。

充值订单的金额是下单时快照；支付回调按 `recharge_no` 定位订单，再按支付流水唯一幂等键
结算。入账（余额+赠送）、积分赠送、成长值赠送在同一个数据库事务内完成。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Payment
from app.modules.mall import member, points
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import MallRechargeOrder, MallRechargeTemplate
from app.modules.mall.money import money
from app.modules.mall.payments import get_channel
from app.modules.mall.wallet import apply_balance_change
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.serialization import model_dict

DEFAULT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {"id": "rctpl_50", "title": "充值 50 元", "amount": "50.00", "bonus_amount": "0.00", "points_bonus": 0, "growth_bonus": 50, "sort_order": 0},
    {"id": "rctpl_100", "title": "充值 100 元", "amount": "100.00", "bonus_amount": "5.00", "points_bonus": 100, "growth_bonus": 100, "sort_order": 1},
    {"id": "rctpl_200", "title": "充值 200 元", "amount": "200.00", "bonus_amount": "20.00", "points_bonus": 300, "growth_bonus": 200, "sort_order": 2},
)


def _gen_recharge_no() -> str:
    return f"RC{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}"


async def ensure_default_templates(db) -> None:
    count = await db.scalar(select(func.count()).select_from(MallRechargeTemplate))
    if int(count or 0) > 0:
        return
    for item in DEFAULT_TEMPLATES:
        db.add(
            MallRechargeTemplate(
                id=item["id"],
                title=item["title"],
                amount=Decimal(item["amount"]),
                bonus_amount=Decimal(item["bonus_amount"]),
                points_bonus=item["points_bonus"],
                growth_bonus=item["growth_bonus"],
                sort_order=item["sort_order"],
                status="on",
            )
        )
    await db.flush()


def _template_dict(row: MallRechargeTemplate) -> dict[str, Any]:
    data = model_dict(row)
    data["amount"] = float(row.amount or 0)
    data["bonus_amount"] = float(row.bonus_amount or 0)
    return data


def _order_dict(row: MallRechargeOrder) -> dict[str, Any]:
    data = model_dict(row)
    for key in ("amount", "bonus_amount"):
        data[key] = float(getattr(row, key) or 0)
    data["total_credit"] = float(money(row.amount) + money(row.bonus_amount))
    return data


async def list_templates(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        async with db.begin():
            await ensure_default_templates(db)
            stmt = select(MallRechargeTemplate)
            if not admin:
                stmt = stmt.where(MallRechargeTemplate.status == "on")
            rows = (
                await db.execute(
                    stmt.order_by(MallRechargeTemplate.sort_order, MallRechargeTemplate.amount)
                )
            ).scalars().all()
            return [_template_dict(row) for row in rows]


async def save_template(
    payload: dict[str, Any] | None = None, template_id: str = ""
) -> dict[str, Any]:
    data = payload or {}
    async with SessionLocal() as db:
        async with db.begin():
            await ensure_default_templates(db)
            row = await db.get(MallRechargeTemplate, template_id) if template_id else None
            if template_id and row is None:
                raise DomainError("MALL_RECHARGE_TEMPLATE_NOT_FOUND", "充值模板不存在", 404)
            title = str(data.get("title") or (row.title if row else "")).strip()
            if not title:
                raise DomainError("VALIDATION_ERROR", "充值模板标题不能为空", 422)
            amount = money(data.get("amount", row.amount if row else 0))
            bonus = money(data.get("bonus_amount", row.bonus_amount if row else 0))
            if amount <= 0:
                raise DomainError("VALIDATION_ERROR", "充值金额必须大于 0", 422)
            if bonus < 0:
                raise DomainError("VALIDATION_ERROR", "赠送金额不能小于 0", 422)
            points_bonus = int(data.get("points_bonus", row.points_bonus if row else 0))
            growth_bonus = int(data.get("growth_bonus", row.growth_bonus if row else 0))
            if points_bonus < 0 or growth_bonus < 0:
                raise DomainError("VALIDATION_ERROR", "赠送积分与成长值不能小于 0", 422)
            if row is None:
                row = MallRechargeTemplate(title=title)
                db.add(row)
            row.title = title[:128]
            row.amount = amount
            row.bonus_amount = bonus
            row.points_bonus = points_bonus
            row.growth_bonus = growth_bonus
            row.sort_order = int(data.get("sort_order", row.sort_order or 0))
            row.status = str(data.get("status") or row.status or "on")
            await db.flush()
            return _template_dict(row)


async def create_order(account_id: str, template_id: str, request_id: str = "") -> dict[str, Any]:
    idempotency_key = f"{account_id}:{request_id}" if request_id else None
    if not template_id:
        raise DomainError("VALIDATION_ERROR", "请选择充值模板", 422)
    async with SessionLocal() as db:
        async with db.begin():
            if idempotency_key:
                existing = await db.scalar(
                    select(MallRechargeOrder).where(
                        MallRechargeOrder.idempotency_key == idempotency_key
                    )
                )
                if existing:
                    return {**_order_dict(existing), "idempotent": True}
            template = await db.get(MallRechargeTemplate, template_id)
            if template is None or template.status != "on":
                raise DomainError("MALL_RECHARGE_TEMPLATE_NOT_FOUND", "充值模板不存在或已下架", 404)
            if money(template.amount) <= 0:
                raise DomainError("MALL_RECHARGE_AMOUNT_INVALID", "充值金额无效", 422)
            row = MallRechargeOrder(
                recharge_no=_gen_recharge_no(),
                account_id=account_id,
                template_id=template.id,
                amount=money(template.amount),
                bonus_amount=money(template.bonus_amount),
                points_bonus=int(template.points_bonus or 0),
                growth_bonus=int(template.growth_bonus or 0),
                status="pending",
                idempotency_key=idempotency_key,
            )
            db.add(row)
            await db.flush()
            return {**_order_dict(row), "idempotent": False}


async def list_orders(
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
        stmt = select(MallRechargeOrder)
        if not admin_view:
            stmt = stmt.where(MallRechargeOrder.account_id == account_id)
        if status:
            stmt = stmt.where(MallRechargeOrder.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallRechargeOrder.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return {
            "items": [_order_dict(row) for row in rows],
            "total": int(total or 0),
            "page": page,
            "page_size": page_size,
        }


async def pay_order(account_id: str, recharge_id: str, method: str) -> dict[str, Any]:
    await mall_settings.assert_method_enabled(method, "recharge")
    channel = get_channel(method)
    payment_key = f"recharge:{recharge_id}:{method}"
    payment_id = ""
    recharge_no = ""
    transaction_amount = Decimal("0.00")
    async with SessionLocal() as db:
        async with db.begin():
            recharge = await db.scalar(
                select(MallRechargeOrder)
                .where(MallRechargeOrder.id == recharge_id)
                .with_for_update()
            )
            if recharge is None or recharge.account_id != account_id:
                raise DomainError("MALL_RECHARGE_NOT_FOUND", "充值订单不存在", 404)
            if recharge.status == "paid":
                return {**_order_dict(recharge), "idempotent": True, "pending": False}
            if recharge.status != "pending":
                raise DomainError(
                    "MALL_RECHARGE_INVALID_TRANSITION",
                    f"充值订单状态为 {recharge.status}，不可支付",
                    409,
                )
            existing = await db.scalar(
                select(Payment).where(Payment.idempotency_key == payment_key)
            )
            if existing is not None:
                return {
                    **_order_dict(recharge),
                    "payment": model_dict(existing),
                    "idempotent": True,
                    "pending": existing.status == "pending",
                }
            payment = Payment(
                payment_no=f"PY{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}",
                order_id=recharge.id,
                order_no=recharge.recharge_no,
                account_id=account_id,
                amount=money(recharge.amount),
                method=method,
                channel=channel.code,
                status="pending",
                idempotency_key=payment_key,
            )
            db.add(payment)
            recharge.pay_method = method
            await db.flush()
            payment_id = payment.id
            recharge_no = recharge.recharge_no
            transaction_amount = money(recharge.amount)

    # 渠道创建不在数据库事务内；当前渠道均为本地/沙箱实现，失败时把流水标记 failed。
    try:
        result = await channel.create(
            type("RechargeRef", (), {"id": recharge_id, "order_no": recharge_no})(),
            transaction_amount,
        )
    except Exception as exc:  # noqa: BLE001
        async with SessionLocal() as db:
            async with db.begin():
                payment = await db.get(Payment, payment_id)
                if payment and payment.status == "pending":
                    payment.status = "failed"
                    payment.raw_payload = {"error": str(exc)[:255]}
            get_logger("mall.recharge").warning("recharge channel failed order=%s: %s", recharge_id, exc)
        raise DomainError("MALL_PAYMENT_FAILED", "支付渠道创建失败，请稍后重试", 503) from exc

    if result.get("pending"):
        async with SessionLocal() as db:
            async with db.begin():
                payment = await db.get(Payment, payment_id)
                if payment:
                    payment.provider_txn_id = str(result.get("provider_txn_id") or "")
                    payment.raw_payload = result.get("payload")
                    payment = payment
                    payment_id = payment.id
                    return {
                        "id": recharge_id,
                        "recharge_no": recharge_no,
                        "status": "pending",
                        "pending": True,
                        "idempotent": False,
                        "payment": model_dict(payment),
                        "payment_id": payment_id,
                    }
        raise DomainError("MALL_RECHARGE_NOT_FOUND", "充值订单不存在", 404)

    settled = await settle_payment(
        recharge_no,
        method,
        str(result.get("provider_txn_id") or ""),
        amount=transaction_amount,
        payment_id=payment_id,
    )
    settled["pending"] = False
    return settled


async def _settle_recharge(db, recharge: MallRechargeOrder, payment: Payment) -> None:
    if recharge.status == "paid":
        return
    if recharge.status != "pending":
        raise DomainError(
            "MALL_RECHARGE_INVALID_TRANSITION",
            f"充值订单状态为 {recharge.status}，不可入账",
            409,
        )
    total_credit = money(recharge.amount) + money(recharge.bonus_amount)
    await apply_balance_change(
        db,
        recharge.account_id,
        total_credit,
        reason="recharge",
        ref_id=f"recharge:{recharge.id}",
        total_recharge=money(recharge.amount),
    )
    if int(recharge.points_bonus or 0) > 0:
        await points.grant_in_session(
            db,
            recharge.account_id,
            int(recharge.points_bonus or 0),
            reason="recharge_bonus",
            ref_id=f"recharge_points:{recharge.id}",
        )
    if int(recharge.growth_bonus or 0) > 0:
        await member.change_growth_in_session(
            db,
            recharge.account_id,
            int(recharge.growth_bonus or 0),
            reason="recharge_bonus",
            ref_id=f"recharge_growth:{recharge.id}",
        )
    recharge.status = "paid"
    recharge.paid_at = utcnow()
    recharge.payment_id = payment.id
    payment.status = "success"
    payment.paid_at = utcnow()
    if not payment.provider_txn_id:
        payment.provider_txn_id = ""
    await db.flush()


async def settle_payment(
    recharge_no: str,
    method: str,
    txn_id: str,
    *,
    amount: Decimal | str | None = None,
    payment_id: str = "",
) -> dict[str, Any]:
    """充值支付结算：回调/同步渠道共用，重复调用返回既有结果。"""
    async with SessionLocal() as db:
        async with db.begin():
            recharge = await db.scalar(
                select(MallRechargeOrder)
                .where(MallRechargeOrder.recharge_no == recharge_no)
                .with_for_update()
            )
            if recharge is None:
                raise DomainError("MALL_RECHARGE_NOT_FOUND", "充值订单不存在", 404)
            payment = (
                await db.scalar(
                    select(Payment).where(Payment.id == payment_id).with_for_update()
                )
                if payment_id
                else None
            )
            if payment is None:
                payment = await db.scalar(
                    select(Payment)
                    .where(Payment.order_id == recharge.id, Payment.method == method)
                    .order_by(Payment.created_at.desc())
                    .limit(1)
                    .with_for_update()
                )
            if payment is None:
                raise DomainError("MALL_PAYMENT_NOT_FOUND", "支付流水不存在", 404)
            if amount is not None and money(amount) != money(payment.amount):
                raise DomainError("MALL_PAYMENT_AMOUNT_MISMATCH", "支付金额与订单不一致", 409)
            if recharge.status == "paid":
                return {
                    **_order_dict(recharge),
                    "payment": model_dict(payment),
                    "idempotent": True,
                }
            if payment.status == "success" and recharge.status != "paid":
                # 支付已成功但入账事务曾中断：继续完成同事务入账。
                payment.provider_txn_id = txn_id or payment.provider_txn_id
                await _settle_recharge(db, recharge, payment)
                return {**_order_dict(recharge), "payment": model_dict(payment), "idempotent": False}
            if payment.status != "pending":
                raise DomainError(
                    "MALL_PAYMENT_INVALID",
                    f"支付流水状态为 {payment.status}，不可结算",
                    409,
                )
            payment.provider_txn_id = txn_id or payment.provider_txn_id
            await _settle_recharge(db, recharge, payment)
            return {**_order_dict(recharge), "payment": model_dict(payment), "idempotent": False}


async def cancel_order(account_id: str, recharge_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            recharge = await db.get(MallRechargeOrder, recharge_id)
            if recharge is None or recharge.account_id != account_id:
                raise DomainError("MALL_RECHARGE_NOT_FOUND", "充值订单不存在", 404)
            if recharge.status == "pending":
                recharge.status = "cancelled"
                recharge.cancelled_at = utcnow()
            elif recharge.status != "cancelled":
                raise DomainError(
                    "MALL_RECHARGE_INVALID_TRANSITION",
                    "已支付或处理中的充值订单不可取消",
                    409,
                )
            await db.flush()
            return _order_dict(recharge)


__all__ = [
    "DEFAULT_TEMPLATES",
    "cancel_order",
    "create_order",
    "ensure_default_templates",
    "list_orders",
    "list_templates",
    "pay_order",
    "save_template",
    "settle_payment",
]
