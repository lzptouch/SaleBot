"""拼团玩法：活动 / 开团 / 参团 / 成团 / 过期失败退款。

并发与状态口径：
- 席位：`mall_team_found.joined` 为**占位人数**（含待支付），参团/开团用条件 UPDATE
  `WHERE joined < need AND status='open'` 防超员；未支付超时释放席位。
- 成团：以已支付团员数（follow.status='joined'）达到 `need` 为准；支付事务内锁团行后统计，
  避免并发支付各自只看到 need-1 导致永远不成团。
- 成团/失败均只发生一次；失败退款对每个已支付订单独立幂等（refunded_amount 满额即跳过），
  并回补 SKU 库存、活动库存、券与已抵扣积分。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import MallAddress, Order, OrderItem, Product
from app.modules.mall import catalog, marketing, notify, states
from app.modules.mall.models import (
    MallTeamActivity,
    MallTeamFollow,
    MallTeamFound,
    ProductSku,
)
from app.modules.mall.money import money
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.serialization import model_dict

LOGGER = get_logger("mall.team")

TRANSITIONS: dict[str, set[str]] = {
    "open": {"success", "failed", "closed"},
    "success": set(),
    "failed": set(),
    "closed": set(),
}


def _parse(payload: dict[str, Any], key: str):
    from app.modules.mall.activity import parse_dt

    return parse_dt(payload.get(key), key, required=True)


async def _snapshot(db, activity: MallTeamActivity) -> dict[str, Any]:
    data = model_dict(activity)
    data["team_price"] = float(activity.team_price or 0)
    data["remaining_stock"] = max(0, int(activity.stock or 0))
    data["live"] = activity.status == "on" and activity.starts_at <= utcnow() < activity.ends_at
    sku = await db.get(ProductSku, activity.sku_id) if activity.sku_id else None
    product = await db.get(Product, activity.product_id)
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


async def _found_snapshot(db, found: MallTeamFound) -> dict[str, Any]:
    data = model_dict(found)
    activity = await db.get(MallTeamActivity, found.activity_id)
    if activity:
        data["activity"] = await _snapshot(db, activity)
    follows = (
        await db.execute(
            select(MallTeamFollow).where(MallTeamFollow.found_id == found.id).order_by(MallTeamFollow.created_at)
        )
    ).scalars().all()
    data["follows"] = [model_dict(row) for row in follows]
    data["paid_count"] = sum(1 for row in follows if row.status == "joined")
    data["pending_count"] = sum(1 for row in follows if row.status == "pending")
    data["need"] = int(found.need or 0)
    data["remaining"] = max(0, int(found.need or 0) - int(data["paid_count"]))
    return data


# ---------- 管理端：活动 ----------


async def save_activity(payload: dict[str, Any], activity_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallTeamActivity, activity_id) if activity_id else None
            if activity_id and not row:
                raise DomainError("MALL_TEAM_ACTIVITY_NOT_FOUND", "拼团活动不存在", 404)
            product_id = str(payload.get("product_id") or (row.product_id if row else "")).strip()
            sku_id = str(payload.get("sku_id") or (row.sku_id if row else "")).strip()
            if not product_id or not sku_id:
                raise DomainError("VALIDATION_ERROR", "拼团活动必须指定商品与规格", 422)
            product = await db.get(Product, product_id)
            sku = await db.get(ProductSku, sku_id)
            if not product or not sku or sku.product_id != product_id:
                raise DomainError("MALL_TEAM_INVALID_GOODS", "商品或规格不存在，或规格不属于该商品", 422)
            price = money(payload.get("team_price", row.team_price if row else 0))
            if price <= 0:
                raise DomainError("VALIDATION_ERROR", "拼团价必须大于 0", 422)
            if price > money(sku.price):
                raise DomainError("VALIDATION_ERROR", "拼团价不能高于商品规格原价", 422)
            people = int(payload.get("people_num", row.people_num if row else 2))
            if people < 2 or people > 100:
                raise DomainError("VALIDATION_ERROR", "成团人数应在 2~100 之间", 422)
            limit_seconds = int(payload.get("time_limit_seconds", row.time_limit_seconds if row else 86400))
            if limit_seconds < 60:
                raise DomainError("VALIDATION_ERROR", "拼团有效时长至少 60 秒", 422)
            starts_at = _parse(payload, "starts_at") if ("starts_at" in payload or row is None) else row.starts_at
            ends_at = _parse(payload, "ends_at") if ("ends_at" in payload or row is None) else row.ends_at
            if ends_at <= starts_at:
                raise DomainError("VALIDATION_ERROR", "活动结束时间必须晚于开始时间", 422)
            stock = int(payload.get("stock", row.stock if row else 0))
            if stock < 0:
                raise DomainError("VALIDATION_ERROR", "活动库存不能为负", 422)
            if row and stock < int(row.sold or 0):
                raise DomainError("MALL_TEAM_STOCK_INVALID", "活动库存不能小于已售数量", 422)
            per_user_limit = int(payload.get("per_user_limit", row.per_user_limit if row else 0))
            if per_user_limit < 0:
                raise DomainError("VALIDATION_ERROR", "每人限购不能为负（0 表示不限购）", 422)
            status = str(payload.get("status", row.status if row else "on"))
            if status not in {"on", "off"}:
                raise DomainError("VALIDATION_ERROR", "活动状态只能是 on / off", 422)
            if row is None:
                row = MallTeamActivity(
                    id=gen_id("mtact"),
                    product_id=product_id,
                    sku_id=sku_id,
                    team_price=price,
                    starts_at=starts_at,
                    ends_at=ends_at,
                )
                db.add(row)
            row.product_id = product_id
            row.sku_id = sku_id
            row.team_price = price
            row.people_num = people
            row.time_limit_seconds = limit_seconds
            row.starts_at = starts_at
            row.ends_at = ends_at
            row.stock = stock
            row.per_user_limit = per_user_limit
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = status
            await db.flush()
            return await _snapshot(db, row)


async def delete_activity(activity_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallTeamActivity, activity_id)
            if not row:
                raise DomainError("MALL_TEAM_ACTIVITY_NOT_FOUND", "拼团活动不存在", 404)
            founds = await db.scalar(
                select(func.count()).select_from(MallTeamFound).where(MallTeamFound.activity_id == activity_id)
            )
            if int(founds or 0) > 0 or int(row.sold or 0) > 0:
                raise DomainError("MALL_TEAM_ACTIVITY_IN_USE", "已有开团记录，请改用停用", 409)
            await db.delete(row)
            return {"id": activity_id, "deleted": True}


async def list_activities(*, admin: bool = False) -> dict[str, Any]:
    moment = utcnow()
    async with SessionLocal() as db:
        stmt = select(MallTeamActivity)
        if not admin:
            stmt = stmt.where(
                MallTeamActivity.status == "on",
                MallTeamActivity.ends_at > moment,
            )
        rows = (await db.execute(stmt.order_by(MallTeamActivity.sort_order, MallTeamActivity.ends_at).limit(100))).scalars().all()
        items = []
        for row in rows:
            item = await _snapshot(db, row)
            if not admin and item["live"]:
                open_founds = (
                    await db.execute(
                        select(MallTeamFound)
                        .where(
                            MallTeamFound.activity_id == row.id,
                            MallTeamFound.status == "open",
                            MallTeamFound.expire_at > moment,
                            MallTeamFound.joined < MallTeamFound.need,
                        )
                        .order_by(MallTeamFound.created_at.desc())
                        .limit(10)
                    )
                ).scalars().all()
                item["open_founds"] = [model_dict(f) for f in open_founds]
            else:
                item["open_founds"] = []
            items.append(item)
        return {"items": items}


async def get_activity(activity_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(MallTeamActivity, activity_id)
        if not row:
            raise DomainError("MALL_TEAM_ACTIVITY_NOT_FOUND", "拼团活动不存在", 404)
        data = await _snapshot(db, row)
        founds = (
            await db.execute(
                select(MallTeamFound)
                .where(MallTeamFound.activity_id == row.id, MallTeamFound.status == "open", MallTeamFound.joined < MallTeamFound.need)
                .order_by(MallTeamFound.created_at.desc())
                .limit(20)
            )
        ).scalars().all()
        data["open_founds"] = [model_dict(f) for f in founds]
        return data


# ---------- 用户端：开团 / 参团 ----------


def _gen_order_no() -> str:
    from app.modules.mall.checkout import gen_order_no

    return gen_order_no()


async def _address(db, account_id: str, address_id: str, product: Product) -> tuple[str, str, str]:
    name = phone = addr = ""
    if address_id:
        address = await db.get(MallAddress, address_id)
        if not address or address.account_id != account_id:
            raise DomainError("MALL_ADDRESS_NOT_FOUND", "收货地址不存在", 404)
        name, phone = address.receiver_name, address.receiver_phone
        addr = f"{address.region}{address.detail}"
    if product.delivery_type == states.DELIVERY_PHYSICAL and not (name and phone and addr):
        raise DomainError("VALIDATION_ERROR", "实物商品必须填写收货人、手机号与收货地址", 422)
    return name, phone, addr


async def _order_response(db, order: Order, *, idempotent: bool) -> dict[str, Any]:
    follow = await db.scalar(select(MallTeamFollow).where(MallTeamFollow.order_id == order.id))
    found = await db.get(MallTeamFound, follow.found_id) if follow else None
    items = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
    order_data = model_dict(order)
    order_data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
    result: dict[str, Any] = {
        "order": order_data,
        "items": [model_dict(i) for i in items],
        "idempotent": idempotent,
    }
    if found:
        result["found"] = await _found_snapshot(db, found)
    return result


async def _existing_idempotent(db, account_id: str, request_id: str) -> dict[str, Any] | None:
    if not request_id:
        return None
    order = await db.scalar(
        select(Order).where(Order.idempotency_key == f"{account_id}:{request_id}")
    )
    if order is None:
        return None
    return await _order_response(db, order, idempotent=True)


async def _reserve_sku(db, sku_id: str, product_id: str) -> None:
    result = await db.execute(
        update(ProductSku)
        .where(ProductSku.id == sku_id, ProductSku.stock >= 1, ProductSku.status == catalog.STATUS_ON)
        .values(stock=ProductSku.stock - 1, sold=ProductSku.sold + 1)
    )
    if result.rowcount == 0:
        raise DomainError("MALL_OUT_OF_STOCK", "商品库存不足", 409)
    await catalog.sync_product_aggregate(db, product_id)


async def _user_active_quantity(db, account_id: str, activity_id: str) -> int:
    # 锁定读（FOR UPDATE）拿到最新已提交数据：普通一致性读在可重复读下会看到旧快照，
    # 导致同账号并发发起绕过每人限购。
    rows = (
        await db.execute(
            select(OrderItem.id)
            .join(Order, Order.id == OrderItem.order_id)
            .join(MallTeamFound, MallTeamFound.id == Order.activity_id)
            .where(
                Order.account_id == account_id,
                Order.source == "team",
                Order.status != states.ORDER_CANCELLED,
                MallTeamFound.activity_id == activity_id,
            )
            .with_for_update()
        )
    ).scalars().all()
    return len(rows)


async def _new_member_order(
    db,
    account_id: str,
    activity: MallTeamActivity,
    found: MallTeamFound,
    *,
    is_leader: bool,
    address_id: str,
    request_id: str,
) -> Order:
    product = await db.get(Product, activity.product_id)
    sku = await db.get(ProductSku, activity.sku_id)
    if not product or product.status != catalog.STATUS_ON:
        raise DomainError("MALL_PRODUCT_NOT_FOUND", "拼团商品不存在或已下架", 422)
    if not sku or sku.status != catalog.STATUS_ON:
        raise DomainError("MALL_SKU_NOT_FOUND", "拼团商品规格已下架", 422)
    name, phone, addr = await _address(db, account_id, address_id, product)
    price = money(activity.team_price)
    now = utcnow()
    order = Order(
        order_no=_gen_order_no(),
        account_id=account_id,
        status=states.ORDER_CREATED,
        total_amount=price,
        discount_amount=money(0),
        pay_amount=price,
        pay_method="",
        pay_expire_at=now + timedelta(minutes=30),
        idempotency_key=f"{account_id}:{request_id}" if request_id else None,
        source="team",
        activity_id=found.id,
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
    db.add(
        MallTeamFollow(
            found_id=found.id,
            account_id=account_id,
            order_id=order.id,
            is_leader=is_leader,
            status="pending",
        )
    )
    await db.flush()
    return order


async def open_team(
    account_id: str,
    activity_id: str,
    *,
    address_id: str = "",
    request_id: str = "",
) -> dict[str, Any]:
    if not await marketing.feature_enabled("team"):
        raise DomainError("MALL_TEAM_DISABLED", "拼团活动已关闭", 409)
    moment = utcnow()
    order_id = ""
    async with SessionLocal() as db:
        async with db.begin():
            existing = await _existing_idempotent(db, account_id, request_id)
            if existing:
                return existing
            activity = await db.scalar(
                select(MallTeamActivity).where(MallTeamActivity.id == activity_id).with_for_update()
            )
            if not activity:
                raise DomainError("MALL_TEAM_ACTIVITY_NOT_FOUND", "拼团活动不存在", 404)
            if activity.status != "on" or not (activity.starts_at <= moment < activity.ends_at):
                raise DomainError("MALL_TEAM_NOT_LIVE", "拼团活动未开始或已结束", 409)
            if activity.stock <= 0:
                raise DomainError("MALL_TEAM_OUT_OF_STOCK", "拼团活动库存已抢完", 409)
            if activity.per_user_limit and await _user_active_quantity(db, account_id, activity.id) >= activity.per_user_limit:
                raise DomainError("MALL_TEAM_LIMIT_EXCEEDED", f"超出每人限购数量（{activity.per_user_limit}）", 409)
            result = await db.execute(
                update(MallTeamActivity)
                .where(MallTeamActivity.id == activity.id, MallTeamActivity.stock >= 1)
                .values(stock=MallTeamActivity.stock - 1, sold=MallTeamActivity.sold + 1)
            )
            if result.rowcount == 0:
                raise DomainError("MALL_TEAM_OUT_OF_STOCK", "拼团活动库存已抢完", 409)
            await _reserve_sku(db, activity.sku_id, activity.product_id)
            expire_at = min(moment + timedelta(seconds=max(60, int(activity.time_limit_seconds or 86400))), activity.ends_at)
            found = MallTeamFound(
                id=gen_id("mtfnd"),
                activity_id=activity.id,
                leader_account_id=account_id,
                need=int(activity.people_num or 2),
                joined=1,
                status="open",
                expire_at=expire_at,
            )
            db.add(found)
            await db.flush()
            order = await _new_member_order(
                db, account_id, activity, found, is_leader=True, address_id=address_id, request_id=request_id
            )
            found.order_id = order.id
            await db.flush()
            order_id = order.id
            result_data = await _order_response(db, order, idempotent=False)
    await _notify_order_created(order_id)
    return result_data


async def join_team(
    account_id: str,
    found_id: str,
    *,
    address_id: str = "",
    request_id: str = "",
) -> dict[str, Any]:
    if not await marketing.feature_enabled("team"):
        raise DomainError("MALL_TEAM_DISABLED", "拼团活动已关闭", 409)
    moment = utcnow()
    order_id = ""
    async with SessionLocal() as db:
        async with db.begin():
            existing = await _existing_idempotent(db, account_id, request_id)
            if existing:
                return existing
            found = await db.scalar(
                select(MallTeamFound).where(MallTeamFound.id == found_id).with_for_update()
            )
            if not found:
                raise DomainError("MALL_TEAM_FOUND_NOT_FOUND", "拼团记录不存在", 404)
            if found.status != "open":
                raise DomainError("MALL_TEAM_FOUND_CLOSED", "该团已结束，请参加其他团", 409)
            if found.expire_at <= moment:
                raise DomainError("MALL_TEAM_FOUND_EXPIRED", "该团已过期，请参加其他团", 409)
            activity = await db.scalar(
                select(MallTeamActivity).where(MallTeamActivity.id == found.activity_id).with_for_update()
            )
            if not activity or activity.status != "on" or not (activity.starts_at <= moment < activity.ends_at):
                raise DomainError("MALL_TEAM_NOT_LIVE", "拼团活动未开始或已结束", 409)
            existing_follow = await db.scalar(
                select(MallTeamFollow).where(
                    MallTeamFollow.found_id == found.id,
                    MallTeamFollow.account_id == account_id,
                )
            )
            if existing_follow:
                raise DomainError("MALL_TEAM_ALREADY_JOINED", "已参加该团，不能重复参团", 409)
            if activity.per_user_limit and await _user_active_quantity(db, account_id, activity.id) >= activity.per_user_limit:
                raise DomainError("MALL_TEAM_LIMIT_EXCEEDED", f"超出每人限购数量（{activity.per_user_limit}）", 409)
            result = await db.execute(
                update(MallTeamFound)
                .where(
                    MallTeamFound.id == found.id,
                    MallTeamFound.status == "open",
                    MallTeamFound.joined < MallTeamFound.need,
                )
                .values(joined=MallTeamFound.joined + 1)
            )
            if result.rowcount == 0:
                raise DomainError("MALL_TEAM_FULL", "该团人数已满", 409)
            activity_result = await db.execute(
                update(MallTeamActivity)
                .where(MallTeamActivity.id == activity.id, MallTeamActivity.stock >= 1)
                .values(stock=MallTeamActivity.stock - 1, sold=MallTeamActivity.sold + 1)
            )
            if activity_result.rowcount == 0:
                raise DomainError("MALL_TEAM_OUT_OF_STOCK", "拼团活动库存已抢完", 409)
            await _reserve_sku(db, activity.sku_id, activity.product_id)
            await db.refresh(found)
            try:
                order = await _new_member_order(
                    db, account_id, activity, found, is_leader=False, address_id=address_id, request_id=request_id
                )
            except IntegrityError:
                raise DomainError("MALL_TEAM_ALREADY_JOINED", "已参加该团，不能重复参团", 409) from None
            order_id = order.id
            order_data = await _order_response(db, order, idempotent=False)
    await _notify_order_created(order_id)
    return order_data


async def create_team_order(account_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    mode = str(payload.get("mode") or "").strip()
    found_id = str(payload.get("found_id") or "").strip()
    activity_id = str(payload.get("activity_id") or "").strip()
    address_id = str(payload.get("address_id") or "").strip()
    request_id = str(payload.get("request_id") or "").strip()
    if mode == "join" or (not mode and found_id):
        if not found_id:
            raise DomainError("VALIDATION_ERROR", "参团必须提供 found_id", 422)
        return await join_team(account_id, found_id, address_id=address_id, request_id=request_id)
    if not activity_id:
        raise DomainError("VALIDATION_ERROR", "开团必须提供 activity_id", 422)
    return await open_team(account_id, activity_id, address_id=address_id, request_id=request_id)


async def _notify_order_created(order_id: str) -> None:
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        if order:
            data = model_dict(order)
            data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
    await notify.notify_order_event(data, "order_created")


# ---------- 支付/取消/退款钩子 ----------


async def settle_paid_order(db, order: Order) -> dict[str, Any] | None:
    """支付成功后（同事务）标记参团并尝试成团。"""
    if order.source != "team":
        return None
    follow = await db.scalar(select(MallTeamFollow).where(MallTeamFollow.order_id == order.id))
    if follow is None:
        return None
    found = await db.scalar(
        select(MallTeamFound).where(MallTeamFound.id == follow.found_id).with_for_update()
    )
    if found is None:
        return None
    if follow.status == "pending":
        follow.status = "joined"
        follow.joined_at = utcnow()
    if found.status != "open":
        return {"found_id": found.id, "success": False, "status": found.status}
    follows = (
        await db.execute(
            select(MallTeamFollow)
            .where(MallTeamFollow.found_id == found.id)
            .with_for_update()
        )
    ).scalars().all()
    paid_count = sum(1 for row in follows if row.status == "joined")
    if paid_count >= int(found.need or 0):
        result = await db.execute(
            update(MallTeamFound)
            .where(
                MallTeamFound.id == found.id,
                MallTeamFound.status == "open",
                MallTeamFound.joined >= MallTeamFound.need,
            )
            .values(status="success", success_at=utcnow())
        )
        if result.rowcount:
            return {"found_id": found.id, "success": True, "status": "success"}
    return {"found_id": found.id, "success": False, "status": found.status}


async def after_order_paid(info: dict[str, Any] | None) -> None:
    if info and info.get("success"):
        await notify_team_success(info["found_id"])


async def notify_team_success(found_id: str) -> None:
    async with SessionLocal() as db:
        found = await db.get(MallTeamFound, found_id)
        follows = (
            await db.execute(select(MallTeamFollow).where(MallTeamFollow.found_id == found_id))
        ).scalars().all()
        accounts = [row.account_id for row in follows if row.status == "joined"]
    if not found:
        return
    for account_id in accounts:
        await notify.push_user_message(
            account_id,
            category="promotion",
            kind="team_success",
            title="拼团成功",
            content="您参团的商品已成团，商家将尽快为您安排发货/交付。",
            payload={"found_id": found_id, "activity_id": found.activity_id},
            dedup_key=f"team:{found_id}:success:{account_id}",
        )


async def on_order_cancelled(db, order: Order) -> None:
    """待支付拼团订单取消/超时：释放席位与参团记录。"""
    if order.source != "team":
        return
    follow = await db.scalar(select(MallTeamFollow).where(MallTeamFollow.order_id == order.id))
    if follow is None or follow.status != "pending":
        return
    follow.status = "cancelled"
    found = await db.scalar(
        select(MallTeamFound).where(MallTeamFound.id == follow.found_id).with_for_update()
    )
    if found is None:
        return
    if found.status == "open":
        await db.execute(
            update(MallTeamFound)
            .where(MallTeamFound.id == found.id, MallTeamFound.joined > 0)
            .values(joined=MallTeamFound.joined - 1)
        )
        await db.refresh(found)
        if int(found.joined or 0) <= 0:
            found.status = "failed"
            found.failed_at = utcnow()


async def restore_activity_stock(db, order: Order) -> None:
    """回补拼团活动库存与已售（SKU 由 checkout._restore_stock 统一回补）。"""
    follow = await db.scalar(select(MallTeamFollow).where(MallTeamFollow.order_id == order.id))
    if follow is None:
        return
    found = await db.get(MallTeamFound, follow.found_id)
    if found is None:
        return
    await db.execute(
        update(MallTeamActivity)
        .where(MallTeamActivity.id == found.activity_id)
        .values(
            stock=MallTeamActivity.stock + 1,
            sold=func.greatest(MallTeamActivity.sold - 1, 0),
        )
    )


async def _release_used_coupon(db, order: Order) -> None:
    from app.modules.mall.models import MallUserCoupon

    if not order.user_coupon_id:
        return
    now = utcnow()
    await db.execute(
        update(MallUserCoupon)
        .where(
            MallUserCoupon.id == order.user_coupon_id,
            MallUserCoupon.status == "used",
            (MallUserCoupon.expire_at.is_(None)) | (MallUserCoupon.expire_at > now),
        )
        .values(status="unused", order_id="", used_at=None)
    )


async def _refund_paid_order(db, order: Order, *, operator_note: str) -> bool:
    """对失败团内的已支付订单做全额退款（幂等：已全额退款则跳过）。"""
    from app.modules.mall import checkout, refund
    from app.modules.mall.models import MallRefundRequest

    pay_amount = money(order.pay_amount or 0)
    already = money(order.refunded_amount or 0)
    if pay_amount <= 0:
        return False
    if already >= pay_amount:
        return False
    remaining = money(pay_amount - already)
    items = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
    if not items:
        return False
    # 全额退款按明细逐行创建并执行（单明细团购订单一行；多行按剩余金额顺序分摊）
    left = remaining
    for item in items:
        if left <= 0:
            break
        amount = min(money(item.subtotal), left)
        if amount <= 0:
            continue
        request = MallRefundRequest(
            id=gen_id("refd"),
            refund_no=refund._gen_refund_no(),
            order_id=order.id,
            order_item_id=item.id,
            account_id=order.account_id,
            type="refund_only",
            amount=amount,
            reason="拼团失败自动退款",
            status="approved",
            operator_note=operator_note[:255],
            approved_at=utcnow(),
        )
        db.add(request)
        await db.flush()
        await refund._execute_refund(db, request)
        left = money(left - amount)
    # 回补 SKU/活动库存、已抵扣积分与券（幂等由库存恢复路径与券状态守卫保证）
    await checkout._restore_stock(db, order.id)
    await _release_used_coupon(db, order)
    refreshed = await db.get(Order, order.id)
    if refreshed and money(refreshed.refunded_amount or 0) >= pay_amount and refreshed.status in {
        states.ORDER_PAID,
        states.ORDER_SHIPPED,
        states.ORDER_COMPLETED,
    }:
        refreshed.status = states.ORDER_REFUNDED
    return True


async def _close_failed_found(db, found: MallTeamFound, *, target: str, note: str) -> dict[str, Any]:
    from app.modules.mall import checkout

    if target not in {"failed", "closed"}:
        raise DomainError("VALIDATION_ERROR", "目标状态不合法", 422)
    result = await db.execute(
        update(MallTeamFound)
        .where(MallTeamFound.id == found.id, MallTeamFound.status == "open")
        .values(status=target, failed_at=utcnow())
    )
    if result.rowcount == 0:
        return {"found_id": found.id, "changed": False, "refunded": 0, "cancelled": 0}
    follows = (await db.execute(select(MallTeamFollow).where(MallTeamFollow.found_id == found.id))).scalars().all()
    refunded = cancelled = 0
    for follow in follows:
        order = await db.get(Order, follow.order_id) if follow.order_id else None
        if order is None:
            if follow.status == "pending":
                follow.status = "cancelled"
            continue
        if order.status == states.ORDER_CREATED:
            states.assert_transition(order.status, states.ORDER_CANCELLED)
            order.status = states.ORDER_CANCELLED
            order.cancelled_at = utcnow()
            order.cancel_reason = "拼团未成团，支付超时关闭"
            await checkout._restore_stock(db, order.id)
            await checkout._release_coupon(db, order.user_coupon_id)
            if follow.status == "pending":
                follow.status = "cancelled"
            cancelled += 1
        elif order.status in {states.ORDER_PAID, states.ORDER_SHIPPED, states.ORDER_COMPLETED}:
            changed = await _refund_paid_order(db, order, operator_note=note)
            if follow.status == "joined":
                follow.status = "refunded"
            refunded += 1 if changed else 0
    await db.execute(
        update(MallTeamFound)
        .where(MallTeamFound.id == found.id)
        .values(joined=func.greatest(MallTeamFound.joined - sum(1 for f in follows if f.status == "cancelled"), 0))
    )
    return {"found_id": found.id, "changed": True, "status": target, "refunded": refunded, "cancelled": cancelled}


async def expire_founds() -> dict[str, Any]:
    """定时任务：过期未成团 → failed → 取消未支付订单 / 退款已支付订单。"""
    moment = utcnow()
    processed = refunded = 0
    async with SessionLocal() as db:
        found_ids = (
            await db.execute(
                select(MallTeamFound.id).where(
                    MallTeamFound.status == "open",
                    MallTeamFound.expire_at <= moment,
                )
            )
        ).scalars().all()
    for found_id in found_ids:
        async with SessionLocal() as db:
            async with db.begin():
                locked = await db.scalar(
                    select(MallTeamFound).where(MallTeamFound.id == found_id).with_for_update()
                )
                if locked is None or locked.status != "open" or locked.expire_at > moment:
                    continue
                info = await _close_failed_found(db, locked, target="failed", note="拼团过期未成团自动退款")
                if info.get("changed"):
                    processed += 1
                    refunded += int(info.get("refunded") or 0)
    return {"expired": processed, "refunded": refunded}


async def close_found(found_id: str, note: str = "后台关闭拼团") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            found = await db.scalar(
                select(MallTeamFound).where(MallTeamFound.id == found_id).with_for_update()
            )
            if not found:
                raise DomainError("MALL_TEAM_FOUND_NOT_FOUND", "拼团记录不存在", 404)
            if found.status != "open":
                return {"found_id": found_id, "changed": False, "status": found.status}
            return await _close_failed_found(db, found, target="closed", note=note)


# ---------- 查询 ----------


async def get_found(found_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        found = await db.get(MallTeamFound, found_id)
        if not found:
            raise DomainError("MALL_TEAM_FOUND_NOT_FOUND", "拼团记录不存在", 404)
        return await _found_snapshot(db, found)


async def my_founds(account_id: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallTeamFound).where(MallTeamFound.leader_account_id == account_id)
        leader_total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        # 包含参团（非团长）记录：先取我参与的团 id
        follow_found_ids = (
            await db.execute(select(MallTeamFollow.found_id).where(MallTeamFollow.account_id == account_id))
        ).scalars().all()
        stmt = select(MallTeamFound).where(
            (MallTeamFound.leader_account_id == account_id) | (MallTeamFound.id.in_(follow_found_ids or [""]))
        )
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallTeamFound.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        items = []
        for row in rows:
            data = await _found_snapshot(db, row)
            data["my_follow"] = next(
                (f for f in data["follows"] if f["account_id"] == account_id), None
            )
            items.append(data)
    return {
        "items": items,
        "total": int(total or 0),
        "leader_total": int(leader_total or 0),
        "page": page,
        "page_size": page_size,
    }


async def list_founds_admin(*, activity_id: str = "", status: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(MallTeamFound)
        if activity_id:
            stmt = stmt.where(MallTeamFound.activity_id == activity_id)
        if status:
            stmt = stmt.where(MallTeamFound.status == status)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallTeamFound.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        items = []
        for row in rows:
            data = await _found_snapshot(db, row)
            items.append(data)
    return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


__all__ = [
    "TRANSITIONS",
    "after_order_paid",
    "close_found",
    "create_team_order",
    "delete_activity",
    "expire_founds",
    "get_activity",
    "get_found",
    "join_team",
    "list_activities",
    "list_founds_admin",
    "my_founds",
    "notify_team_success",
    "on_order_cancelled",
    "open_team",
    "restore_activity_stock",
    "save_activity",
    "settle_paid_order",
]
