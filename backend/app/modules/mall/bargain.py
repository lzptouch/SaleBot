"""砍价玩法：活动 / 发起 / 助力 / 底价 / 过期关闭。

并发口径：
- 发起：锁活动行，校验每人发起次数，避免并发同账号产生多条进行中记录；
- 助力：锁发起行串行化进度更新（`current_price` 永不低于 `floor_price`），
  同一发起同一助力人由唯一约束兜底只助力一次；
- 到谷底（success）后不可再助力，可按下单时的 `current_price` 创建砍价订单；
- 订单取消/超时回补 SKU 库存，并释放该发起占用的下单标记。
"""

from __future__ import annotations

import random
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import MallAddress, Order, OrderItem, Product
from app.modules.mall import catalog, marketing, notify, states
from app.modules.mall.models import (
    MallBargain,
    MallBargainKnife,
    MallBargainLaunch,
    ProductSku,
)
from app.modules.mall.money import money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

TRANSITIONS: dict[str, set[str]] = {
    "ongoing": {"success", "expired", "closed"},
    "success": set(),
    "expired": set(),
    "closed": set(),
}


def _parse(payload: dict[str, Any], key: str):
    from app.modules.mall.activity import parse_dt

    return parse_dt(payload.get(key), key, required=True)


async def _snapshot(db, bargain: MallBargain) -> dict[str, Any]:
    data = model_dict(bargain)
    for key in ("start_price", "floor_price", "knife_min_amount", "knife_max_amount"):
        data[key] = float(getattr(bargain, key) or 0)
    data["live"] = bargain.status == "on" and bargain.starts_at <= utcnow() < bargain.ends_at
    product = await db.get(Product, bargain.product_id)
    sku = await db.get(ProductSku, bargain.sku_id) if bargain.sku_id else None
    if product:
        data["product"] = {
            "id": product.id,
            "title": product.title,
            "image_url": product.image_url,
            "status": product.status,
            "delivery_type": product.delivery_type,
        }
    if sku:
        data["sku"] = {
            "id": sku.id,
            "code": sku.code,
            "spec_text": sku.spec_text,
            "price": float(sku.price or 0),
            "stock": int(sku.stock or 0),
        }
    return data


async def _launch_snapshot(db, launch: MallBargainLaunch) -> dict[str, Any]:
    data = model_dict(launch)
    data["current_price"] = float(launch.current_price or 0)
    bargain = await db.get(MallBargain, launch.bargain_id)
    if bargain:
        data["bargain"] = await _snapshot(db, bargain)
        data["remaining_amount"] = float(max(Decimal("0"), money(launch.current_price) - money(bargain.floor_price)))
        data["expired"] = launch.status == "ongoing" and launch.expire_at <= utcnow()
    knives = (
        await db.execute(
            select(MallBargainKnife)
            .where(MallBargainKnife.launch_id == launch.id)
            .order_by(MallBargainKnife.created_at.desc())
        )
    ).scalars().all()
    data["knives"] = [
        {
            "id": row.id,
            "helper_account_id": row.helper_account_id,
            "amount": float(row.amount or 0),
            "created_at": row.created_at.isoformat() if row.created_at else "",
        }
        for row in knives
    ]
    data["knife_count"] = len(knives)
    return data


# ---------- 管理端：活动 ----------


async def save_bargain(payload: dict[str, Any], bargain_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallBargain, bargain_id) if bargain_id else None
            if bargain_id and not row:
                raise DomainError("MALL_BARGAIN_NOT_FOUND", "砍价活动不存在", 404)
            product_id = str(payload.get("product_id") or (row.product_id if row else "")).strip()
            sku_id = str(payload.get("sku_id") or (row.sku_id if row else "")).strip()
            if not product_id or not sku_id:
                raise DomainError("VALIDATION_ERROR", "砍价活动必须指定商品与规格", 422)
            product = await db.get(Product, product_id)
            sku = await db.get(ProductSku, sku_id)
            if not product or not sku or sku.product_id != product_id:
                raise DomainError("MALL_BARGAIN_INVALID_GOODS", "商品或规格不存在，或规格不属于该商品", 422)
            start_price = money(payload.get("start_price", row.start_price if row else 0))
            floor_price = money(payload.get("floor_price", row.floor_price if row else 0))
            if start_price <= 0:
                raise DomainError("VALIDATION_ERROR", "起始价必须大于 0", 422)
            if floor_price <= 0:
                raise DomainError("VALIDATION_ERROR", "底价必须大于 0（避免 0 元单）", 422)
            if floor_price > start_price:
                raise DomainError("VALIDATION_ERROR", "底价不能高于起始价", 422)
            starts_at = _parse(payload, "starts_at") if ("starts_at" in payload or row is None) else row.starts_at
            ends_at = _parse(payload, "ends_at") if ("ends_at" in payload or row is None) else row.ends_at
            if ends_at <= starts_at:
                raise DomainError("VALIDATION_ERROR", "活动结束时间必须晚于开始时间", 422)
            time_limit = int(payload.get("time_limit_seconds", row.time_limit_seconds if row else 86400))
            if time_limit < 60:
                raise DomainError("VALIDATION_ERROR", "砍价有效时长至少 60 秒", 422)
            limit_count = int(payload.get("limit_count", row.limit_count if row else 1))
            if limit_count < 0:
                raise DomainError("VALIDATION_ERROR", "发起次数不能为负（0 表示不限）", 422)
            knife_min = money(payload.get("knife_min_amount", row.knife_min_amount if row else Decimal("1.00")))
            knife_max = money(payload.get("knife_max_amount", row.knife_max_amount if row else Decimal("5.00")))
            if knife_min <= 0 or knife_max < knife_min:
                raise DomainError("VALIDATION_ERROR", "单次助力金额应满足 0 < min <= max", 422)
            status = str(payload.get("status", row.status if row else "on"))
            if status not in {"on", "off"}:
                raise DomainError("VALIDATION_ERROR", "活动状态只能是 on / off", 422)
            if row is None:
                row = MallBargain(
                    id=gen_id("mbgn"),
                    product_id=product_id,
                    sku_id=sku_id,
                    start_price=start_price,
                    floor_price=floor_price,
                    starts_at=starts_at,
                    ends_at=ends_at,
                )
                db.add(row)
            row.product_id = product_id
            row.sku_id = sku_id
            row.start_price = start_price
            row.floor_price = floor_price
            row.starts_at = starts_at
            row.ends_at = ends_at
            row.time_limit_seconds = time_limit
            row.limit_count = limit_count
            row.knife_min_amount = knife_min
            row.knife_max_amount = knife_max
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = status
            await db.flush()
            return await _snapshot(db, row)


async def delete_bargain(bargain_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallBargain, bargain_id)
            if not row:
                raise DomainError("MALL_BARGAIN_NOT_FOUND", "砍价活动不存在", 404)
            launches = await db.scalar(
                select(func.count()).select_from(MallBargainLaunch).where(MallBargainLaunch.bargain_id == bargain_id)
            )
            if int(launches or 0) > 0:
                raise DomainError("MALL_BARGAIN_IN_USE", "已有发起记录，请改用停用", 409)
            await db.delete(row)
            return {"id": bargain_id, "deleted": True}


async def list_bargains(*, admin: bool = False) -> dict[str, Any]:
    moment = utcnow()
    async with SessionLocal() as db:
        stmt = select(MallBargain)
        if not admin:
            stmt = stmt.where(MallBargain.status == "on", MallBargain.ends_at > moment)
        rows = (await db.execute(stmt.order_by(MallBargain.sort_order, MallBargain.ends_at).limit(100))).scalars().all()
        return {"items": [await _snapshot(db, row) for row in rows]}


async def get_bargain(bargain_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(MallBargain, bargain_id)
        if not row:
            raise DomainError("MALL_BARGAIN_NOT_FOUND", "砍价活动不存在", 404)
        data = await _snapshot(db, row)
        # 最近完成砍价的发起（供详情页展示“已有 N 人砍到最低价”）
        count = await db.scalar(
            select(func.count())
            .select_from(MallBargainLaunch)
            .where(MallBargainLaunch.bargain_id == bargain_id, MallBargainLaunch.status == "success")
        )
        data["success_count"] = int(count or 0)
        return data


# ---------- 用户端：发起 / 助力 ----------


async def sponsor(account_id: str, bargain_id: str, *, request_id: str = "") -> dict[str, Any]:
    if not await marketing.feature_enabled("bargain"):
        raise DomainError("MALL_BARGAIN_DISABLED", "砍价活动已关闭", 409)
    moment = utcnow()
    idem_key = f"{account_id}:{request_id}" if request_id else None
    async with SessionLocal() as db:
        async with db.begin():
            if idem_key:
                existing = await db.scalar(
                    select(MallBargainLaunch).where(MallBargainLaunch.idempotency_key == idem_key)
                )
                if existing:
                    data = await _launch_snapshot(db, existing)
                    data["idempotent"] = True
                    return data
            # 主动锁活动行：同一活动的并发发起串行化，同账号不会产生多条进行中记录
            bargain = await db.scalar(
                select(MallBargain).where(MallBargain.id == bargain_id).with_for_update()
            )
            if not bargain:
                raise DomainError("MALL_BARGAIN_NOT_FOUND", "砍价活动不存在", 404)
            if bargain.status != "on" or not (bargain.starts_at <= moment < bargain.ends_at):
                raise DomainError("MALL_BARGAIN_NOT_LIVE", "砍价活动未开始或已结束", 409)
            product = await db.get(Product, bargain.product_id)
            sku = await db.get(ProductSku, bargain.sku_id)
            if not product or product.status != catalog.STATUS_ON:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "砍价商品不存在或已下架", 422)
            if not sku or sku.status != catalog.STATUS_ON:
                raise DomainError("MALL_SKU_NOT_FOUND", "砍价商品规格已下架", 422)
            if bargain.limit_count:
                used_rows = (
                    await db.execute(
                        select(MallBargainLaunch.id)
                        .where(
                            MallBargainLaunch.bargain_id == bargain.id,
                            MallBargainLaunch.account_id == account_id,
                            MallBargainLaunch.status.in_(["ongoing", "success"]),
                        )
                        .with_for_update()
                    )
                ).scalars().all()
                used = len(used_rows)
                if used >= bargain.limit_count:
                    raise DomainError("MALL_BARGAIN_LIMIT_REACHED", f"最多可发起 {bargain.limit_count} 次砍价", 409)
            launch = MallBargainLaunch(
                id=gen_id("mbln"),
                bargain_id=bargain.id,
                account_id=account_id,
                current_price=money(bargain.start_price),
                status="ongoing",
                expire_at=min(moment + timedelta(seconds=max(60, int(bargain.time_limit_seconds or 86400))), bargain.ends_at),
                idempotency_key=idem_key,
            )
            if money(bargain.start_price) <= money(bargain.floor_price):
                launch.status = "success"
                launch.success_at = moment
            db.add(launch)
            await db.flush()
            data = await _launch_snapshot(db, launch)
            data["idempotent"] = False
            return data


async def knife(launch_id: str, helper_account_id: str) -> dict[str, Any]:
    if not await marketing.feature_enabled("bargain"):
        raise DomainError("MALL_BARGAIN_DISABLED", "砍价活动已关闭", 409)
    moment = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            launch = await db.scalar(
                select(MallBargainLaunch).where(MallBargainLaunch.id == launch_id).with_for_update()
            )
            if not launch:
                raise DomainError("MALL_BARGAIN_LAUNCH_NOT_FOUND", "砍价发起不存在", 404)
            if launch.account_id == helper_account_id:
                raise DomainError("MALL_BARGAIN_SELF_HELP", "不能给自己砍价", 409)
            if launch.status != "ongoing":
                raise DomainError("MALL_BARGAIN_LAUNCH_CLOSED", "该砍价已结束，不能继续助力", 409)
            if launch.expire_at <= moment:
                raise DomainError("MALL_BARGAIN_LAUNCH_EXPIRED", "该砍价已过期", 409)
            bargain = await db.get(MallBargain, launch.bargain_id)
            if not bargain or bargain.status != "on" or not (bargain.starts_at <= moment < bargain.ends_at):
                raise DomainError("MALL_BARGAIN_NOT_LIVE", "砍价活动未开始或已结束", 409)
            existing = await db.scalar(
                select(MallBargainKnife.id).where(
                    MallBargainKnife.launch_id == launch.id,
                    MallBargainKnife.helper_account_id == helper_account_id,
                )
            )
            if existing:
                raise DomainError("MALL_BARGAIN_ALREADY_HELPED", "您已为该好友助力过", 409)
            remaining = money(money(launch.current_price) - money(bargain.floor_price))
            if remaining <= 0:
                raise DomainError("MALL_BARGAIN_FLOOR_REACHED", "已砍到底价，无需继续助力", 409)
            low = money(bargain.knife_min_amount)
            high = money(bargain.knife_max_amount)
            # 以分为单位随机，保证 min == max 时可精确断言
            low_cents = int(low * 100)
            high_cents = max(low_cents, int(high * 100))
            cut = money(Decimal(random.SystemRandom().randint(low_cents, high_cents)) / Decimal(100))
            cut = min(cut, remaining)
            if cut <= 0:
                raise DomainError("MALL_BARGAIN_KNIFE_INVALID", "助力金额异常", 409)
            try:
                record = MallBargainKnife(
                    launch_id=launch.id,
                    helper_account_id=helper_account_id,
                    amount=cut,
                )
                db.add(record)
                await db.flush()
            except IntegrityError:
                raise DomainError("MALL_BARGAIN_ALREADY_HELPED", "您已为该好友助力过", 409) from None
            new_price = money(money(launch.current_price) - cut)
            launch.current_price = new_price
            if new_price <= money(bargain.floor_price):
                launch.current_price = money(bargain.floor_price)
                launch.status = "success"
                launch.success_at = moment
            await db.flush()
            data = await _launch_snapshot(db, launch)
            data["cut_amount"] = float(cut)
            data["knife"] = model_dict(record)
            return data


async def get_launch(launch_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        launch = await db.get(MallBargainLaunch, launch_id)
        if not launch:
            raise DomainError("MALL_BARGAIN_LAUNCH_NOT_FOUND", "砍价发起不存在", 404)
        return await _launch_snapshot(db, launch)


async def my_launches(account_id: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallBargainLaunch).where(MallBargainLaunch.account_id == account_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallBargainLaunch.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        items = [await _launch_snapshot(db, row) for row in rows]
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def close_launch(account_id: str, launch_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            launch = await db.scalar(
                select(MallBargainLaunch).where(MallBargainLaunch.id == launch_id).with_for_update()
            )
            if not launch or launch.account_id != account_id:
                raise DomainError("MALL_BARGAIN_LAUNCH_NOT_FOUND", "砍价发起不存在", 404)
            if launch.status in {"closed", "expired"}:
                data = await _launch_snapshot(db, launch)
                data["idempotent"] = True
                return data
            if launch.status != "ongoing":
                raise DomainError("MALL_BARGAIN_LAUNCH_CLOSED", "砍价已成功或已结束，不能关闭", 409)
            launch.status = "closed"
            await db.flush()
            return await _launch_snapshot(db, launch)


# ---------- 下单 ----------


def _gen_order_no() -> str:
    from app.modules.mall.checkout import gen_order_no

    return gen_order_no()


async def create_bargain_order(
    account_id: str,
    *,
    launch_id: str,
    address_id: str = "",
    request_id: str = "",
) -> dict[str, Any]:
    if not await marketing.feature_enabled("bargain"):
        raise DomainError("MALL_BARGAIN_DISABLED", "砍价活动已关闭", 409)
    moment = utcnow()
    idem_key = f"{account_id}:{request_id}" if request_id else None
    async with SessionLocal() as db:
        async with db.begin():
            if idem_key:
                existing = await db.scalar(select(Order).where(Order.idempotency_key == idem_key))
                if existing:
                    items = (await db.execute(select(OrderItem).where(OrderItem.order_id == existing.id))).scalars().all()
                    data = model_dict(existing)
                    data["status_label"] = states.ORDER_STATUS_LABELS.get(existing.status, existing.status)
                    return {"order": data, "items": [model_dict(i) for i in items], "idempotent": True}
            launch = await db.scalar(
                select(MallBargainLaunch).where(MallBargainLaunch.id == launch_id).with_for_update()
            )
            if not launch or launch.account_id != account_id:
                raise DomainError("MALL_BARGAIN_LAUNCH_NOT_FOUND", "砍价发起不存在", 404)
            if launch.status != "success":
                raise DomainError("MALL_BARGAIN_NOT_SUCCESS", "砍价尚未达到底价，暂不能下单", 409)
            bargain = await db.get(MallBargain, launch.bargain_id)
            if not bargain or bargain.status != "on" or not (bargain.starts_at <= moment < bargain.ends_at):
                raise DomainError("MALL_BARGAIN_NOT_LIVE", "砍价活动未开始或已结束", 409)
            if launch.order_id:
                old_order = await db.get(Order, launch.order_id)
                if old_order and old_order.status != states.ORDER_CANCELLED:
                    raise DomainError("MALL_BARGAIN_ALREADY_ORDERED", "该砍价已生成订单", 409)
                launch.order_id = ""
            product = await db.get(Product, bargain.product_id)
            sku = await db.get(ProductSku, bargain.sku_id)
            if not product or product.status != catalog.STATUS_ON:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "砍价商品不存在或已下架", 422)
            if not sku or sku.status != catalog.STATUS_ON:
                raise DomainError("MALL_SKU_NOT_FOUND", "砍价商品规格已下架", 422)
            result = await db.execute(
                update(ProductSku)
                .where(ProductSku.id == sku.id, ProductSku.stock >= 1, ProductSku.status == catalog.STATUS_ON)
                .values(stock=ProductSku.stock - 1, sold=ProductSku.sold + 1)
            )
            if result.rowcount == 0:
                raise DomainError("MALL_OUT_OF_STOCK", "商品库存不足", 409)
            name = phone = addr = ""
            if address_id:
                address = await db.get(MallAddress, address_id)
                if not address or address.account_id != account_id:
                    raise DomainError("MALL_ADDRESS_NOT_FOUND", "收货地址不存在", 404)
                name, phone = address.receiver_name, address.receiver_phone
                addr = f"{address.region}{address.detail}"
            if product.delivery_type == states.DELIVERY_PHYSICAL and not (name and phone and addr):
                raise DomainError("VALIDATION_ERROR", "实物商品必须填写收货人、手机号与收货地址", 422)
            price = money(launch.current_price)
            order = Order(
                order_no=_gen_order_no(),
                account_id=account_id,
                status=states.ORDER_CREATED,
                total_amount=price,
                discount_amount=money(0),
                pay_amount=price,
                pay_method="",
                pay_expire_at=moment + timedelta(minutes=30),
                idempotency_key=idem_key,
                source="bargain",
                activity_id=launch.id,
                receiver_name=name,
                receiver_phone=phone,
                receiver_address=addr,
                address_snapshot=addr,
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
                    quantity=1,
                    subtotal=price,
                )
            )
            launch.order_id = order.id
            await db.flush()
            await catalog.sync_product_aggregate(db, product.id)
            data = model_dict(order)
            data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
            items = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
            order_id = order.id
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        data = model_dict(order)
        data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
    await notify.notify_order_event(data, "order_created")
    return {"order": data, "items": [model_dict(i) for i in items], "idempotent": False}


async def on_order_cancelled(db, order: Order) -> None:
    """待支付砍价订单取消/超时：释放发起的下单占位（保留已成功价格）。"""
    if order.source != "bargain":
        return
    launch = await db.get(MallBargainLaunch, order.activity_id) if order.activity_id else None
    if launch and launch.order_id == order.id:
        launch.order_id = ""


# ---------- 过期任务 ----------


async def expire_launches() -> dict[str, Any]:
    moment = utcnow()
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                update(MallBargainLaunch)
                .where(MallBargainLaunch.status == "ongoing", MallBargainLaunch.expire_at <= moment)
                .values(status="expired")
            )
            return {"expired": int(result.rowcount or 0)}


# ---------- 管理端查询 ----------


async def list_launches_admin(
    *, bargain_id: str = "", status: str = "", page: int = 1, page_size: int = 20
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallBargainLaunch)
        if bargain_id:
            stmt = stmt.where(MallBargainLaunch.bargain_id == bargain_id)
        if status:
            stmt = stmt.where(MallBargainLaunch.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallBargainLaunch.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            data["current_price"] = float(row.current_price or 0)
            knife_count = await db.scalar(
                select(func.count()).select_from(MallBargainKnife).where(MallBargainKnife.launch_id == row.id)
            )
            data["knife_count"] = int(knife_count or 0)
            items.append(data)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def list_knives_admin(launch_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        launch = await db.get(MallBargainLaunch, launch_id)
        if not launch:
            raise DomainError("MALL_BARGAIN_LAUNCH_NOT_FOUND", "砍价发起不存在", 404)
        rows = (
            await db.execute(
                select(MallBargainKnife)
                .where(MallBargainKnife.launch_id == launch_id)
                .order_by(MallBargainKnife.created_at.desc())
            )
        ).scalars().all()
        return {
            "launch_id": launch_id,
            "items": [
                {
                    "id": row.id,
                    "helper_account_id": row.helper_account_id,
                    "amount": float(row.amount or 0),
                    "created_at": row.created_at.isoformat() if row.created_at else "",
                }
                for row in rows
            ],
        }


__all__ = [
    "TRANSITIONS",
    "close_launch",
    "create_bargain_order",
    "delete_bargain",
    "expire_launches",
    "get_bargain",
    "get_launch",
    "knife",
    "list_bargains",
    "list_knives_admin",
    "list_launches_admin",
    "my_launches",
    "on_order_cancelled",
    "save_bargain",
    "sponsor",
]
