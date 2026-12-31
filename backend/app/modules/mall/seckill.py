"""秒杀场次：独立活动库存与日常 SKU 库存隔离，条件 UPDATE 防超卖。

并发正确性纪律与商城下单一致：
- 活动库存扣减用单条条件 UPDATE（`WHERE activity_stock >= n`），先查后改会超卖；
- 秒杀订单不扣日常 SKU 库存，取消 / 超时 / 未发货退款统一走 `_restore_activity_stock` 回补活动库存；
- 秒杀与优惠券互斥（秒杀价已是活动价，不再叠加券），下单不接受 user_coupon_id；
- 订单 `source="seckill"`、`activity_id=session_id`，回补靠这两个字段识别，不影响普通订单路径。
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import Order, OrderItem, Product
from app.modules.mall import catalog, notify, pricing, states
from app.modules.mall.models import MallSeckillItem, MallSeckillSession, ProductSku
from app.modules.mall.money import money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

# 即将开始场次的预告窗口：未来 24 小时内开始的场次也展示（带「未开始」标记）
UPCOMING_WINDOW = timedelta(hours=24)


def _session_window_ok(session: MallSeckillSession, moment, *, allow_upcoming: bool = False) -> bool:
    if session.status != "on":
        return False
    if session.starts_at and session.starts_at > moment:
        return allow_upcoming
    return bool(session.ends_at and session.ends_at > moment)


def _money(value: Any) -> Decimal:
    return money(value)


# ---------- 管理端 ----------

async def save_session(payload: dict[str, Any], session_id: str = "") -> dict[str, Any]:
    title = str(payload.get("title") or "").strip()
    if not title:
        raise DomainError("VALIDATION_ERROR", "场次标题不能为空", 422)
    starts_at = payload.get("starts_at")
    ends_at = payload.get("ends_at")
    if not starts_at or not ends_at:
        raise DomainError("VALIDATION_ERROR", "场次必须填写开始与结束时间", 422)
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSeckillSession, session_id) if session_id else None
            if session_id and not row:
                raise DomainError("MALL_SECKILL_SESSION_NOT_FOUND", "秒杀场次不存在", 404)
            if row is None:
                row = MallSeckillSession(id=gen_id("seck"), title=title)
                db.add(row)
            row.title = title
            row.starts_at = _parse_dt(starts_at, "starts_at")
            row.ends_at = _parse_dt(ends_at, "ends_at")
            if row.ends_at <= row.starts_at:
                raise DomainError("VALIDATION_ERROR", "结束时间必须晚于开始时间", 422)
            if "status" in payload:
                row.status = str(payload.get("status") or "on")
            await db.flush()
            return model_dict(row)


def _parse_dt(value: Any, field: str):
    from datetime import UTC, datetime

    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        parsed = None
    if parsed is None:
        raise DomainError("VALIDATION_ERROR", f"{field} 时间格式不正确", 422)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC).replace(tzinfo=None)
    return parsed


async def list_sessions(*, admin: bool = False) -> dict[str, Any]:
    """场次列表：用户端只返回进行中与 24 小时内即将开始的场次；管理端全量。"""
    moment = utcnow()
    async with SessionLocal() as db:
        stmt = select(MallSeckillSession)
        if not admin:
            stmt = stmt.where(
                MallSeckillSession.status == "on",
                MallSeckillSession.ends_at > moment,
                MallSeckillSession.starts_at <= moment + UPCOMING_WINDOW,
            )
        rows = (await db.execute(stmt.order_by(MallSeckillSession.starts_at.desc()).limit(50))).scalars().all()
        sessions = []
        for row in rows:
            data = model_dict(row)
            data["live"] = _session_window_ok(row, moment)
            items = (
                await db.execute(
                    select(MallSeckillItem)
                    .where(
                        MallSeckillItem.session_id == row.id,
                        *([] if admin else [MallSeckillItem.status == "on"]),
                    )
                    .order_by(MallSeckillItem.created_at)
                )
            ).scalars().all()
            data["items"] = [await _item_snapshot(db, item) for item in items]
            sessions.append(data)
        return {"items": sessions}


async def _item_snapshot(db, item: MallSeckillItem) -> dict[str, Any]:
    data = model_dict(item)
    data["seckill_price"] = float(item.seckill_price or 0)
    sku = await db.get(ProductSku, item.sku_id) if item.sku_id else None
    product = await db.get(Product, sku.product_id) if sku else None
    if product:
        data["product"] = {
            "id": product.id,
            "title": product.title,
            "image_url": (sku.image_url or product.image_url) if sku else product.image_url,
            "delivery_type": product.delivery_type or "virtual",
            "status": product.status,
        }
    if sku:
        data["sku"] = {"id": sku.id, "spec_text": sku.spec_text, "code": sku.code, "price": float(sku.price or 0)}
    return data


async def add_item(session_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    sku_id = str(payload.get("sku_id") or "").strip()
    price = _money(payload.get("seckill_price"))
    stock = int(payload.get("activity_stock", 0) or 0)
    per_user_limit = int(payload.get("per_user_limit", 0) or 0)
    if not sku_id:
        raise DomainError("VALIDATION_ERROR", "缺少规格 ID", 422)
    if price <= 0:
        raise DomainError("VALIDATION_ERROR", "秒杀价必须大于 0", 422)
    if stock < 0:
        raise DomainError("VALIDATION_ERROR", "活动库存不能为负", 422)
    if per_user_limit < 0:
        raise DomainError("VALIDATION_ERROR", "每人限购不能为负（0 表示不限购）", 422)
    async with SessionLocal() as db:
        async with db.begin():
            session = await db.get(MallSeckillSession, session_id)
            if not session:
                raise DomainError("MALL_SECKILL_SESSION_NOT_FOUND", "秒杀场次不存在", 404)
            sku = await db.get(ProductSku, sku_id)
            if not sku:
                raise DomainError("MALL_SKU_NOT_FOUND", "规格不存在", 404)
            item = MallSeckillItem(
                id=gen_id("seci"),
                session_id=session_id,
                sku_id=sku_id,
                seckill_price=price,
                activity_stock=stock,
                per_user_limit=per_user_limit,
            )
            db.add(item)
            try:
                await db.flush()
            except IntegrityError:
                raise DomainError("MALL_SECKILL_ITEM_DUPLICATE", "该规格已在本场次中", 409) from None
            return await _item_snapshot(db, item)


async def update_item(item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            item = await db.get(MallSeckillItem, item_id)
            if not item:
                raise DomainError("MALL_SECKILL_ITEM_NOT_FOUND", "秒杀商品不存在", 404)
            if "seckill_price" in payload:
                price = _money(payload.get("seckill_price"))
                if price <= 0:
                    raise DomainError("VALIDATION_ERROR", "秒杀价必须大于 0", 422)
                item.seckill_price = price
            if "activity_stock" in payload:
                stock = int(payload.get("activity_stock") or 0)
                if stock < int(item.sold or 0):
                    raise DomainError("MALL_SECKILL_STOCK_INVALID", "活动库存不能小于已售数量", 422)
                item.activity_stock = stock
            if "per_user_limit" in payload:
                limit = int(payload.get("per_user_limit") or 0)
                if limit < 0:
                    raise DomainError("VALIDATION_ERROR", "每人限购不能为负（0 表示不限购）", 422)
                item.per_user_limit = limit
            if "status" in payload:
                status = str(payload.get("status") or "on")
                if status not in {"on", "off"}:
                    raise DomainError("VALIDATION_ERROR", "商品状态只能是 on / off", 422)
                item.status = status
            await db.flush()
            return await _item_snapshot(db, item)


async def batch_update_items(item_ids: list[str], status: str) -> dict[str, Any]:
    """批量上下架秒杀商品（后台列表）。"""
    if status not in {"on", "off"}:
        raise DomainError("VALIDATION_ERROR", "商品状态只能是 on / off", 422)
    ids = [str(x) for x in (item_ids or []) if str(x).strip()]
    if not ids:
        raise DomainError("VALIDATION_ERROR", "请选择要操作的秒杀商品", 422)
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                update(MallSeckillItem).where(MallSeckillItem.id.in_(ids)).values(status=status)
            )
            return {"updated": int(result.rowcount or 0), "status": status}


async def get_item(item_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        item = await db.get(MallSeckillItem, item_id)
        if not item:
            raise DomainError("MALL_SECKILL_ITEM_NOT_FOUND", "秒杀商品不存在", 404)
        return await _item_snapshot(db, item)


async def remove_item(item_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            item = await db.get(MallSeckillItem, item_id)
            if not item:
                raise DomainError("MALL_SECKILL_ITEM_NOT_FOUND", "秒杀商品不存在", 404)
            if int(item.sold or 0) > 0:
                raise DomainError("MALL_SECKILL_ITEM_SOLD", "已有成交的秒杀商品不能移除，请把库存调 0", 409)
            await db.delete(item)
            return {"id": item_id, "deleted": True}


# ---------- 用户端 ----------

async def create_seckill_order(
    account_id: str,
    *,
    item_id: str,
    quantity: int = 1,
    address_id: str = "",
    request_id: str = "",
    user_coupon_id: str = "",
) -> dict[str, Any]:
    """秒杀下单：扣活动库存（条件 UPDATE）→ 写订单快照（秒杀价）→ 幂等键兜底。"""
    if user_coupon_id:
        raise DomainError("MALL_SECKILL_NO_COUPON", "秒杀价订单不支持叠加优惠券", 422)
    quantity = max(1, min(99, int(quantity or 1)))
    idempotency_key = f"{account_id}:{request_id}" if request_id else None
    moment = utcnow()

    async with SessionLocal() as db:
        async with db.begin():
            if idempotency_key:
                existing = await db.scalar(select(Order).where(Order.idempotency_key == idempotency_key))
                if existing:
                    items = (
                        await db.execute(select(OrderItem).where(OrderItem.order_id == existing.id))
                    ).scalars().all()
                    return {"order": model_dict(existing), "items": [model_dict(i) for i in items], "idempotent": True}

            item = await db.scalar(
                select(MallSeckillItem).where(MallSeckillItem.id == item_id).with_for_update()
            )
            if not item:
                raise DomainError("MALL_SECKILL_ITEM_NOT_FOUND", "秒杀商品不存在", 404)
            if item.status != "on":
                raise DomainError("MALL_SECKILL_ITEM_OFF", "秒杀商品已下架", 409)
            session = await db.get(MallSeckillSession, item.session_id)
            if not session or not _session_window_ok(session, moment):
                raise DomainError("MALL_SECKILL_NOT_LIVE", "秒杀活动未开始或已结束", 409)
            if item.per_user_limit and item.per_user_limit > 0:
                used_rows = (
                    await db.execute(
                        select(OrderItem.quantity)
                        .join(Order, Order.id == OrderItem.order_id)
                        .where(
                            Order.account_id == account_id,
                            Order.source == "seckill",
                            Order.activity_id == session.id,
                            Order.status != states.ORDER_CANCELLED,
                            OrderItem.sku_id == item.sku_id,
                        )
                        .with_for_update()
                    )
                ).scalars().all()
                used = sum(int(q or 0) for q in used_rows)
                if used + quantity > item.per_user_limit:
                    raise DomainError(
                        "MALL_SECKILL_LIMIT_EXCEEDED",
                        f"超出每人限购数量（每人限购 {item.per_user_limit} 件）",
                        409,
                    )
            # 条件 UPDATE：判断与扣减一步完成，活动库存 1 并发 10 单恰 1 单成功
            result = await db.execute(
                update(MallSeckillItem)
                .where(
                    MallSeckillItem.id == item.id,
                    MallSeckillItem.activity_stock >= quantity,
                )
                .values(activity_stock=MallSeckillItem.activity_stock - quantity, sold=MallSeckillItem.sold + quantity)
            )
            if result.rowcount == 0:
                raise DomainError("MALL_OUT_OF_STOCK", "秒杀商品已被抢完", 409)

            sku = await db.get(ProductSku, item.sku_id)
            product = await db.get(Product, sku.product_id) if sku else None
            if not product or product.status != catalog.STATUS_ON:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在或已下架", 422)
            if not sku or sku.status != catalog.STATUS_ON:
                raise DomainError("MALL_SKU_NOT_FOUND", "商品规格已下架", 422)

            price = money(item.seckill_price)
            resolved = [{"product": product, "sku": sku, "quantity": quantity, "price": price, "subtotal": money(price * quantity)}]
            # 秒杀价已是活动底价，不与优惠券或会员折扣叠加
            quote = await pricing.quote_order(
                db,
                account_id,
                resolved,
                user_coupon_id="",
                use_member_discount=False,
            )

            receiver_name = receiver_phone = receiver_address = ""
            if address_id:
                from app.bootstrap.models import MallAddress

                address = await db.get(MallAddress, address_id)
                if not address or address.account_id != account_id:
                    raise DomainError("MALL_ADDRESS_NOT_FOUND", "收货地址不存在", 404)
                receiver_name, receiver_phone = address.receiver_name, address.receiver_phone
                receiver_address = f"{address.region}{address.detail}"
            needs_address = product.delivery_type == states.DELIVERY_PHYSICAL
            if needs_address and not (receiver_name and receiver_phone and receiver_address):
                raise DomainError("VALIDATION_ERROR", "实物商品必须填写收货人、手机号与收货地址", 422)

            order = Order(
                order_no=_gen_order_no(),
                account_id=account_id,
                status=states.ORDER_CREATED,
                total_amount=quote["total_amount"],
                discount_amount=quote["discount_amount"],
                pay_amount=quote["pay_amount"],
                pay_method="",
                pay_expire_at=moment + timedelta(minutes=30),
                idempotency_key=idempotency_key,
                source="seckill",
                activity_id=session.id,
                receiver_name=receiver_name,
                receiver_phone=receiver_phone,
                receiver_address=receiver_address,
                address_snapshot=receiver_address,
                address_id=address_id or "",
            )
            db.add(order)
            await db.flush()
            db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product.id,
                    sku_id=sku.id,
                    title=product.title,
                    sku_title=sku.spec_text,
                    image_url=sku.image_url or product.image_url,
                    price=price,
                    quantity=quantity,
                    subtotal=money(price * quantity),
                )
            )
            await db.flush()
            order_data = model_dict(order)
            order_data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
            item_rows = (
                await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))
            ).scalars().all()
            items_data = [model_dict(i) for i in item_rows]

    await notify.notify_order_event(order_data, "order_created")
    return {"order": order_data, "items": items_data, "idempotent": False, "session_id": session.id}


def _gen_order_no() -> str:
    from app.modules.mall.checkout import gen_order_no

    return gen_order_no()


async def _restore_activity_stock(db, order) -> None:
    """秒杀订单回补：活动库存加回、已售回退（只有未成交部分需要回补）。"""
    if not order.activity_id:
        return
    rows = (
        await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))
    ).scalars().all()
    for row in rows:
        if not row.sku_id:
            continue
        item = await db.scalar(
            select(MallSeckillItem).where(
                MallSeckillItem.session_id == order.activity_id,
                MallSeckillItem.sku_id == row.sku_id,
            )
        )
        if item:
            await db.execute(
                update(MallSeckillItem)
                .where(MallSeckillItem.id == item.id)
                .values(activity_stock=MallSeckillItem.activity_stock + row.quantity, sold=MallSeckillItem.sold - row.quantity)
            )


__all__ = [
    "save_session",
    "list_sessions",
    "add_item",
    "batch_update_items",
    "get_item",
    "update_item",
    "remove_item",
    "create_seckill_order",
    "_restore_activity_stock",
]
