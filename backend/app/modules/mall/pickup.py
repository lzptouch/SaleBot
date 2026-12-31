"""阶段 5 自提：门店、核销员、一次性核销码与核销记录。

订单主状态仍走 `states`：核销时 paid → completed，并同步 verification_status=verified。
并发正确性：核销用条件 UPDATE（status=paid 且未核销）+ verification.order_id 唯一键兜底。
"""

from __future__ import annotations

import secrets
from typing import Any

from sqlalchemy import func, select, update

from app.bootstrap.models import Order
from app.modules.mall import states
from app.modules.mall.models import MallSelffetchShop, MallSelffetchVerifier, MallVerification
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict


def generate_verification_code() -> str:
    """8 位数字一次性核销码（加密随机），只展示给订单归属用户与门店核销员。"""
    return f"{secrets.randbelow(100_000_000):08d}"


async def list_shops(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallSelffetchShop)
        if not admin:
            stmt = stmt.where(MallSelffetchShop.status == "on")
        rows = (await db.execute(stmt.order_by(MallSelffetchShop.sort_order, MallSelffetchShop.name))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            data["lat"] = float(row.lat or 0)
            data["lng"] = float(row.lng or 0)
            items.append(data)
        return items


async def save_shop(payload: dict[str, Any], shop_id: str = "") -> dict[str, Any]:
    name = str(payload.get("name") or "").strip()
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSelffetchShop, shop_id) if shop_id else None
            if shop_id and row is None:
                raise DomainError("MALL_SELFFETCH_SHOP_NOT_FOUND", "自提门店不存在", 404)
            if row is None:
                if not name:
                    raise DomainError("VALIDATION_ERROR", "请填写自提门店名称", 422)
                row = MallSelffetchShop(name=name)
                db.add(row)
            elif name:
                row.name = name[:128]
            for field in ("address", "phone", "business_hours"):
                if field in payload:
                    setattr(row, field, str(payload.get(field) or "")[:255 if field == "address" else 128])
            for field in ("lat", "lng"):
                if field in payload:
                    try:
                        setattr(row, field, round(float(payload.get(field) or 0), 6))
                    except (TypeError, ValueError):
                        raise DomainError("VALIDATION_ERROR", "经纬度必须为数字", 422) from None
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            if "sort_order" in payload:
                row.sort_order = int(payload.get("sort_order") or 0)
            await db.flush()
            data = model_dict(row)
            data["lat"] = float(row.lat or 0)
            data["lng"] = float(row.lng or 0)
            return data


async def delete_shop(shop_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSelffetchShop, shop_id)
            if row is None:
                raise DomainError("MALL_SELFFETCH_SHOP_NOT_FOUND", "自提门店不存在", 404)
            orders = await db.scalar(select(func.count()).select_from(Order).where(Order.selffetch_shop_id == shop_id))
            verifiers = await db.scalar(select(func.count()).select_from(MallSelffetchVerifier).where(MallSelffetchVerifier.shop_id == shop_id))
            if int(orders or 0) > 0 or int(verifiers or 0) > 0:
                raise DomainError("MALL_SELFFETCH_SHOP_IN_USE", "门店已有订单或核销员，请改为停用", 409)
            await db.delete(row)
            return {"id": shop_id, "deleted": True}


async def list_verifiers(*, shop_id: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallSelffetchVerifier)
        if shop_id:
            stmt = stmt.where(MallSelffetchVerifier.shop_id == shop_id)
        rows = (await db.execute(stmt.order_by(MallSelffetchVerifier.created_at))).scalars().all()
        return [model_dict(row) for row in rows]


async def save_verifier(payload: dict[str, Any], verifier_id: str = "") -> dict[str, Any]:
    shop_id = str(payload.get("shop_id") or "").strip()
    account_id = str(payload.get("account_id") or "").strip()
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSelffetchVerifier, verifier_id) if verifier_id else None
            if verifier_id and row is None:
                raise DomainError("MALL_SELFFETCH_VERIFIER_NOT_FOUND", "核销员不存在", 404)
            if row is None:
                if not shop_id or not account_id:
                    raise DomainError("VALIDATION_ERROR", "请选择门店与核销员账号", 422)
                if await db.get(MallSelffetchShop, shop_id) is None:
                    raise DomainError("MALL_SELFFETCH_SHOP_NOT_FOUND", "自提门店不存在", 404)
                duplicate = await db.scalar(
                    select(MallSelffetchVerifier.id).where(MallSelffetchVerifier.shop_id == shop_id, MallSelffetchVerifier.account_id == account_id)
                )
                if duplicate:
                    raise DomainError("MALL_SELFFETCH_VERIFIER_DUPLICATED", "该账号已是该门店核销员", 409)
                row = MallSelffetchVerifier(
                    shop_id=shop_id, account_id=account_id,
                    verifier_no=f"V{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}",
                    mobile=str(payload.get("mobile") or "")[:32], status=str(payload.get("status") or "on"),
                )
                db.add(row)
            else:
                if "mobile" in payload:
                    row.mobile = str(payload.get("mobile") or "")[:32]
                if "status" in payload:
                    row.status = str(payload.get("status") or "on")
            if "verifier_no" in payload and payload.get("verifier_no"):
                code = str(payload.get("verifier_no")).strip()[:64]
                dup = await db.scalar(select(MallSelffetchVerifier.id).where(MallSelffetchVerifier.verifier_no == code, MallSelffetchVerifier.id != (row.id or "")))
                if dup:
                    raise DomainError("MALL_SELFFETCH_VERIFIER_DUPLICATED", "核销员编码已存在", 409)
                row.verifier_no = code
            await db.flush()
            return model_dict(row)


async def delete_verifier(verifier_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSelffetchVerifier, verifier_id)
            if row is None:
                raise DomainError("MALL_SELFFETCH_VERIFIER_NOT_FOUND", "核销员不存在", 404)
            await db.delete(row)
            return {"id": verifier_id, "deleted": True}


async def _code_expired(order: Order) -> bool:
    from app.modules.mall import settings as mall_settings

    days = int(await mall_settings.get_setting("mall.trading.selffetch_code_valid_days", 7) or 0)
    if days <= 0 or not order.paid_at:
        return False
    from datetime import timedelta

    return order.paid_at < utcnow() - timedelta(days=days)


async def user_order_code(order_id: str, account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        if not order or order.account_id != account_id:
            raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
        if order.delivery_type != "selffetch":
            raise DomainError("MALL_ORDER_NOT_SELFFETCH", "该订单不是自提订单", 409)
        shop = await db.get(MallSelffetchShop, order.selffetch_shop_id) if order.selffetch_shop_id else None
        expired = order.status in {states.ORDER_CANCELLED, states.ORDER_REFUNDED} or await _code_expired(order)
        usable = order.status == states.ORDER_PAID and order.verification_status != "verified" and not expired
        return {
            "order_id": order.id,
            "order_no": order.order_no,
            "status": order.status,
            "verification_status": order.verification_status,
            "verification_code": order.verification_code if usable else "",
            "expired": expired,
            "verified": order.verification_status == "verified",
            "shop": model_dict(shop) if shop else None,
        }


async def _verifier_shop_ids(db, account_id: str) -> list[str]:
    rows = (
        await db.execute(
            select(MallSelffetchVerifier.shop_id).where(MallSelffetchVerifier.account_id == account_id, MallSelffetchVerifier.status == "on")
        )
    ).scalars().all()
    return [str(x) for x in rows]


async def verifiable_orders(account_id: str, *, actor_role: str = "admin", shop_id: str = "") -> dict[str, Any]:
    """待核销订单：核销员仅能看到所属门店订单；管理员可按门店筛选。"""
    async with SessionLocal() as db:
        stmt = select(Order).where(
            Order.delivery_type == "selffetch",
            Order.status == states.ORDER_PAID,
            Order.verification_status != "verified",
            Order.deleted_at.is_(None),
        )
        is_admin = actor_role == "admin"
        if not is_admin:
            shop_ids = await _verifier_shop_ids(db, account_id)
            if not shop_ids:
                return {"items": [], "total": 0, "scope": []}
            if shop_id and shop_id not in shop_ids:
                raise DomainError("MALL_SELFFETCH_FORBIDDEN", "无权查看该门店订单", 403)
            stmt = stmt.where(Order.selffetch_shop_id.in_([shop_id] if shop_id else shop_ids))
        elif shop_id:
            stmt = stmt.where(Order.selffetch_shop_id == shop_id)
        rows = (await db.execute(stmt.order_by(Order.paid_at.desc()).limit(200))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            # 列表不展示完整核销码，核销时由用户出示
            data["verification_code"] = ""
            items.append(data)
        return {"items": items, "total": len(items), "scope": await _verifier_shop_ids(db, account_id) if not is_admin else []}


async def verify_order(code: str = "", *, order_id: str = "", verifier_account_id: str, actor_role: str = "agent", note: str = "", ip: str = "") -> dict[str, Any]:
    """核销：校验门店归属/订单状态/一次性码，成功后订单 completed 并写核销记录。

    幂等：已核销订单再次提交返回 idempotent=True；跨店/已取消/错误码明确拒绝。
    """
    from app.modules.mall import notify
    from app.modules.mall.fulfillment import add_order_log

    code = (code or "").strip()
    if not code and not order_id:
        raise DomainError("VALIDATION_ERROR", "请提供核销码或订单 ID", 422)
    async with SessionLocal() as db:
        async with db.begin():
            if order_id:
                order = await db.get(Order, order_id)
            else:
                rows = (await db.execute(select(Order).where(Order.verification_code == code, Order.delivery_type == "selffetch"))).scalars().all()
                if not rows:
                    raise DomainError("MALL_VERIFY_CODE_INVALID", "核销码无效", 404)
                active = [r for r in rows if r.status == states.ORDER_PAID and r.verification_status != "verified"]
                if len(active) > 1:
                    raise DomainError("MALL_VERIFY_CODE_AMBIGUOUS", "核销码不唯一，请提供订单号", 409)
                order = active[0] if active else rows[0]
            if order is None or order.deleted_at is not None:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            if order.delivery_type != "selffetch":
                raise DomainError("MALL_ORDER_NOT_SELFFETCH", "该订单不是自提订单", 409)
            is_admin = actor_role == "admin"
            if not is_admin:
                shop_ids = await _verifier_shop_ids(db, verifier_account_id)
                if not shop_ids or order.selffetch_shop_id not in shop_ids:
                    raise DomainError("MALL_SELFFETCH_FORBIDDEN", "无权核销该门店订单", 403)
            elif order.selffetch_shop_id and await db.get(MallSelffetchShop, order.selffetch_shop_id) is None:
                raise DomainError("MALL_SELFFETCH_SHOP_NOT_FOUND", "自提门店不存在", 404)
            if order.verification_status == "verified" or order.status == states.ORDER_COMPLETED:
                verification = await db.scalar(select(MallVerification).where(MallVerification.order_id == order.id))
                return {"order": model_dict(order), "verification": model_dict(verification) if verification else None, "idempotent": True}
            if order.status != states.ORDER_PAID:
                raise DomainError("MALL_ORDER_INVALID_TRANSITION", f"订单状态为 {order.status}，不可核销", 409)
            if await _code_expired(order):
                raise DomainError("MALL_VERIFY_CODE_EXPIRED", "核销码已过期", 409)
            if code and order.verification_code != code:
                raise DomainError("MALL_VERIFY_CODE_INVALID", "核销码与订单不匹配", 409)
            now = utcnow()
            result = await db.execute(
                update(Order)
                .where(Order.id == order.id, Order.status == states.ORDER_PAID, Order.verification_status != "verified")
                .values(status=states.ORDER_COMPLETED, verification_status="verified", completed_at=now)
            )
            if result.rowcount == 0:
                await db.refresh(order)
                verification = await db.scalar(select(MallVerification).where(MallVerification.order_id == order.id))
                if order.verification_status == "verified":
                    return {"order": model_dict(order), "verification": model_dict(verification) if verification else None, "idempotent": True}
                raise DomainError("MALL_ORDER_INVALID_TRANSITION", "订单状态已变化，无法核销", 409)
            await db.refresh(order)
            verification = MallVerification(
                order_id=order.id, shop_id=order.selffetch_shop_id, verifier_id=verifier_account_id,
                code=order.verification_code or code, scene="selffetch", verified_at=now, note=note[:255],
            )
            db.add(verification)
            add_order_log(db, order.id, "verified", "自提核销完成", actor_id=verifier_account_id, actor_role=actor_role, detail={"shop_id": order.selffetch_shop_id})
            await db.flush()
            order_data = model_dict(order)
            verification_data = model_dict(verification)
    try:
        from app.modules.mall import distribution

        await distribution.settle_pending()
    except Exception:  # noqa: BLE001
        pass
    try:
        await notify.notify_order_event(order_data, "order_completed")
    except Exception:  # noqa: BLE001
        pass
    return {"order": order_data, "verification": verification_data, "idempotent": False}


async def list_verifications(*, shop_id: str = "", order_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallVerification)
        if shop_id:
            stmt = stmt.where(MallVerification.shop_id == shop_id)
        if order_id:
            stmt = stmt.where(MallVerification.order_id == order_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (await db.execute(stmt.order_by(MallVerification.verified_at.desc()).offset((page - 1) * page_size).limit(page_size))).scalars().all()
        return {"items": [model_dict(r) for r in rows], "total": int(total or 0), "page": page, "page_size": page_size}


__all__ = [
    "delete_shop", "delete_verifier", "generate_verification_code", "list_shops", "list_verifications",
    "list_verifiers", "save_shop", "save_verifier", "user_order_code", "verifiable_orders", "verify_order",
]
