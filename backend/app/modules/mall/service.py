"""商城业务编排：目录外的购物车、订单查询、履约与售后。

购物车是服务端状态（`cart_item` 表），不引入前端状态库。
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from sqlalchemy import delete, func, or_, select, update

from app.bootstrap.models import CartItem, Order, OrderItem, Product
from app.modules.mall import catalog, notify, states, wallet
from app.modules.mall.models import Payment, ProductSku
from app.modules.mall.money import money
from app.shared.db import SessionLocal, utcnow, utcnow_iso
from app.shared.errors import DomainError
from app.shared.serialization import model_dict


async def add_to_cart(account_id: str, sku_id: str, quantity: int = 1) -> dict[str, Any]:
    """加购：同 SKU 重复加购数量累加而非新增行。"""
    quantity = max(1, min(999, int(quantity)))
    async with SessionLocal() as db:
        async with db.begin():
            sku = await db.get(ProductSku, sku_id)
            product = None
            if sku:
                product = await db.get(Product, sku.product_id)
            else:
                product = await db.get(Product, sku_id)
                if product:
                    skus = await catalog.list_skus(product.id)
                    sku = skus[0] if skus else None
            if not product or product.status != catalog.STATUS_ON:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在或已下架", 404)
            if sku is None:
                raise DomainError("MALL_SKU_NOT_FOUND", "商品没有可用规格", 422)
            if sku.status != catalog.STATUS_ON:
                raise DomainError("MALL_SKU_NOT_FOUND", "商品规格已下架", 422)

            existing = await db.scalar(
                select(CartItem).where(CartItem.account_id == account_id, CartItem.sku_id == sku.id)
            )
            price = money(sku.price)
            if existing:
                existing.quantity = min(999, existing.quantity + quantity)
                existing.added_price = price
                row = existing
            else:
                row = CartItem(
                    account_id=account_id,
                    product_id=product.id,
                    sku_id=sku.id,
                    quantity=quantity,
                    selected=True,
                    added_price=price,
                )
                db.add(row)
            await db.flush()
            # W3-1：加购提醒事件与加购同事务发布（dedup 按天，30 分钟后到点复验触达）
            from app.modules.mall import remind

            await remind.publish_cart_remind_trigger(db, account_id)
            return _cart_item_data(db, row)


def _cart_item_data(db, row: CartItem) -> dict[str, Any]:
    """组装购物车行（含小计）。"""
    return {
        "id": row.id,
        "account_id": row.account_id,
        "product_id": row.product_id,
        "sku_id": row.sku_id,
        "quantity": row.quantity,
        "selected": bool(row.selected),
        "added_price": float(row.added_price or 0),
        "subtotal": float(money(money(row.added_price or 0) * row.quantity)),
    }


async def list_cart(account_id: str) -> dict[str, Any]:
    """购物车列表：含选中项小计。"""
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(CartItem)
                .where(CartItem.account_id == account_id)
                .order_by(CartItem.updated_at.desc(), CartItem.created_at.desc())
            )
        ).scalars().all()
        items = []
        selected_total = Decimal("0.00")
        for row in rows:
            data = _cart_item_data(db, row)
            product = await db.get(Product, row.product_id)
            sku = await db.get(ProductSku, row.sku_id) if row.sku_id else None
            data["title"] = product.title if product else ""
            data["image_url"] = (sku.image_url or product.image_url) if (product and sku) else (product.image_url if product else "")
            data["spec_text"] = sku.spec_text if sku else ""
            data["price"] = float(sku.price) if sku else float(product.price) if product else 0.0
            data["stock"] = sku.stock if sku else (product.stock if product else 0)
            data["valid"] = bool(
                product
                and product.status == catalog.STATUS_ON
                and (not sku or (sku.status == catalog.STATUS_ON and sku.stock >= row.quantity))
            )
            items.append(data)
            if row.selected and data["valid"]:
                selected_total += money(data["subtotal"])
        return {
            "items": items,
            "total": len(items),
            "selected_count": sum(1 for i in items if i["selected"] and i["valid"]),
            "selected_amount": float(selected_total),
        }


async def update_cart_item(account_id: str, item_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """改数量 / 改选中态。"""
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(CartItem, item_id)
            if not row or row.account_id != account_id:
                raise DomainError("MALL_CART_ITEM_NOT_FOUND", "购物车条目不存在", 404)
            if "quantity" in payload:
                quantity = max(1, min(999, int(payload.get("quantity", row.quantity))))
                row.quantity = quantity
            if "selected" in payload:
                row.selected = bool(payload.get("selected"))
            await db.flush()
            return _cart_item_data(db, row)


async def remove_cart_item(account_id: str, item_id: str) -> dict[str, Any]:
    """删除购物车行。"""
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(CartItem, item_id)
            if not row or row.account_id != account_id:
                raise DomainError("MALL_CART_ITEM_NOT_FOUND", "购物车条目不存在", 404)
            await db.delete(row)
            await db.flush()
            return {"id": item_id, "removed": True}


async def set_cart_selected_all(account_id: str, selected: bool) -> dict[str, Any]:
    """全选 / 取消全选购物车。"""
    async with SessionLocal() as db:
        await db.execute(update(CartItem).where(CartItem.account_id == account_id).values(selected=bool(selected)))
        await db.commit()
    return await list_cart(account_id)


async def remove_invalid_cart_items(account_id: str) -> dict[str, Any]:
    """一键清理失效购物车行（商品/规格下架或库存不足）。"""
    cart = await list_cart(account_id)
    invalid_ids = [item["id"] for item in cart["items"] if not item["valid"]]
    if invalid_ids:
        async with SessionLocal() as db:
            await db.execute(CartItem.__table__.delete().where(CartItem.id.in_(invalid_ids), CartItem.account_id == account_id))
            await db.commit()
    return {"removed": len(invalid_ids)}


async def list_orders(
    account_id: str,
    *,
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    admin_view: bool = False,
    order_type: str = "",
    order_source: str = "",
    filter_account_id: str = "",
    keyword: str = "",
    start_date: str = "",
    end_date: str = "",
    shipping_status: str = "",
    include_deleted: bool = False,
) -> dict[str, Any]:
    """订单列表：用户视角只看自己的订单，管理端可看全部；支持阶段 5 筛选与软删过滤。"""
    from datetime import datetime, timedelta

    from sqlalchemy import or_

    page = max(1, page)
    page_size = max(1, min(page_size, 100))
    async with SessionLocal() as db:
        stmt = select(Order)
        if not admin_view:
            stmt = stmt.where(Order.account_id == account_id, Order.deleted_at.is_(None))
        elif not include_deleted:
            stmt = stmt.where(Order.deleted_at.is_(None))
        if filter_account_id:
            stmt = stmt.where(Order.account_id == filter_account_id)
        if status:
            stmt = stmt.where(Order.status == status)
        if order_type:
            stmt = stmt.where(Order.order_type == order_type)
        if order_source:
            stmt = stmt.where(Order.order_source == order_source)
        if shipping_status:
            stmt = stmt.where(Order.shipping_status == shipping_status)
        if keyword:
            kw = f"%{keyword.strip()}%"
            stmt = stmt.where(or_(Order.order_no.like(kw), Order.receiver_name.like(kw), Order.receiver_phone.like(kw), Order.logistics_no.like(kw)))
        for field_name, bound, is_end in (("start_date", start_date, False), ("end_date", end_date, True)):
            if bound:
                try:
                    parsed = datetime.fromisoformat(str(bound))
                except ValueError:
                    raise DomainError("VALIDATION_ERROR", f"{field_name} 日期格式应为 YYYY-MM-DD", 422) from None
                if len(str(bound)) == 10:
                    parsed = parsed + (timedelta(days=1) if is_end else timedelta(0))
                stmt = stmt.where(Order.created_at < parsed if is_end else Order.created_at >= parsed)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(Order.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
            )
        ).scalars().all()
        company_map = {}
        try:
            from app.modules.mall.models import MallExpressCompany

            company_map = {c.code: c.name for c in (await db.execute(select(MallExpressCompany))).scalars().all()}
        except Exception:  # noqa: BLE001
            company_map = {}
        items = []
        for row in rows:
            data = model_dict(row)
            data["total_amount"] = float(row.total_amount or 0)
            data["pay_amount"] = float(row.pay_amount or 0)
            data["shipping_fee"] = float(row.shipping_fee or 0)
            data["refunded_amount"] = float(row.refunded_amount or 0)
            data["status_label"] = states.ORDER_STATUS_LABELS.get(row.status, row.status)
            data["_company_name"] = company_map.get((row.logistics_company if hasattr(row, "logistics_company") else ""), "")
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def get_order_detail(order_id: str, account_id: str = "", admin_view: bool = False) -> dict[str, Any]:
    """订单详情：含明细快照。"""
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        if not order or (not admin_view and order.account_id != account_id):
            raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
        rows = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
        data = model_dict(order)
        data["total_amount"] = float(order.total_amount or 0)
        data["pay_amount"] = float(order.pay_amount or 0)
        data["shipping_fee"] = float(order.shipping_fee or 0)
        data["refunded_amount"] = float(order.refunded_amount or 0)
        data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
        data["items"] = [
            {
                **model_dict(row),
                "price": float(row.price or 0),
                "subtotal": float(row.subtotal or 0),
            }
            for row in rows
        ]
    from app.modules.mall import fulfillment

    try:
        data.update(await fulfillment.get_order_fulfillment_extras(order.id, user_view=not admin_view))
    except Exception:  # noqa: BLE001 - 日志/发货单读取失败不影响订单主详情
        data.setdefault("logs", [])
    return data


async def ship_order(
    order_id: str,
    logistics_no: str = "",
    *,
    company_code: str = "",
    tracking_no: str = "",
    actor_id: str = "",
    actor_role: str = "admin",
) -> dict[str, Any]:
    """发货：委托 fulfillment 写发货单/日志/兼容物流单号，并推送通知。"""
    from app.modules.mall import fulfillment

    return await fulfillment.ship_order(
        order_id, logistics_no, company_code=company_code, tracking_no=tracking_no,
        actor_id=actor_id, actor_role=actor_role,
    )


async def confirm_order(order_id: str, account_id: str) -> dict[str, Any]:
    """确认收货：已发货 → 已完成。"""
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or order.account_id != account_id:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            states.assert_transition(order.status, states.ORDER_COMPLETED)
            order.status = states.ORDER_COMPLETED
            order.completed_at = utcnow()
            order.shipping_status = "delivered"
            from app.modules.mall import fulfillment

            fulfillment.add_order_log(db, order.id, "completed", "用户确认收货", actor_id=account_id, actor_role="user")
            await db.flush()
            order_data = model_dict(order)
            # W3-1：复购唤醒事件与订单完成同事务发布（延迟 30 天投递，dedup 按订单）
            from app.modules.mall import remind

            await remind.publish_repurchase_remind(db, order)
    try:
        from app.modules.mall import distribution

        await distribution.settle_pending()
    except Exception as exc:  # noqa: BLE001 —— 结算失败由后台任务补偿，不影响确认收货
        import logging

        logging.getLogger("mall.service").warning("distribution settle after confirm failed: %s", exc)
    return {"order": order_data}


async def refund_order(order_id: str, reason: str = "") -> dict[str, Any]:
    """退款：未发货回补库存；余额支付原路退回钱包并标记支付流水已退款。

    已发货订单货已发出，不回补库存。
    """
    from app.modules.mall.checkout import _restore_stock

    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            states.assert_transition(order.status, states.ORDER_REFUNDED)
            was_shipped = order.status == states.ORDER_SHIPPED
            order.status = states.ORDER_REFUNDED
            order.refund_status = "full"
            order.cancel_reason = reason[:255]
            from app.modules.mall import fulfillment

            fulfillment.add_order_log(db, order.id, "refunded", f"管理员整单退款：{reason}"[:255], actor_role="admin", detail={"refund_amount": float(order.pay_amount or 0)})
            if not was_shipped:
                await _restore_stock(db, order.id)

            refund_amount = money(order.pay_amount or 0)
            payment = await db.scalar(
                select(Payment).where(Payment.order_id == order.id, Payment.status == "success").limit(1)
            )
            if payment:
                payment.status = "refunded"
                payment.refunded_at = utcnow()
            if order.pay_method == "balance" and refund_amount > 0:
                await wallet.apply_balance_change(
                    db,
                    order.account_id,
                    refund_amount,
                    reason="order_refund",
                    ref_id=f"order_refund:{order.id}",
                )
            await db.flush()
            order_data = model_dict(order)

    await notify.notify_order_event(order_data, "order_refunded", reason=reason)
    return {"order": order_data}


async def adjust_stock(sku_id: str, delta: int) -> dict[str, Any]:
    """库存调整：SKU 级增减，带留痕由调用方写审计。"""
    async with SessionLocal() as db:
        async with db.begin():
            sku = await db.get(ProductSku, sku_id)
            if not sku:
                raise DomainError("MALL_SKU_NOT_FOUND", "商品规格不存在", 404)
            new_stock = sku.stock + int(delta)
            if new_stock < 0:
                raise DomainError("MALL_OUT_OF_STOCK", "库存不能为负", 409)
            sku.stock = new_stock
            await catalog.sync_product_aggregate(db, sku.product_id)
            await db.flush()
            return {"sku_id": sku.id, "product_id": sku.product_id, "stock": sku.stock}


async def create_sku(product_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """新增商品规格。规格价是真实成交价，写完必须回写 SPU 聚合口径。"""
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if not product:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            code = str(payload.get("code") or "").strip()
            if not code:
                raise DomainError("VALIDATION_ERROR", "规格编码不能为空", 422)
            duplicated = await db.scalar(select(ProductSku.id).where(ProductSku.code == code))
            if duplicated:
                raise DomainError("MALL_SKU_CODE_DUPLICATED", "规格编码已存在", 409)
            spec_value_ids, spec_value_text = await catalog.resolve_sku_spec_values(
                db, product.id, payload.get("spec_value_ids")
            )
            await catalog.ensure_unique_sku_combo(db, product.id, spec_value_ids)
            max_order = await db.scalar(
                select(func.max(ProductSku.sort_order)).where(ProductSku.product_id == product.id)
            )
            sku = ProductSku(
                product_id=product.id,
                code=code,
                spec_text=str(payload.get("spec_text") or ""),
                price=money(payload.get("price", product.price)),
                stock=int(payload.get("stock", 0)),
                sold=0,
                status=str(payload.get("status") or catalog.STATUS_ON),
                sort_order=int(payload.get("sort_order", (max_order or 0) + 1)),
                image_url=str(payload.get("image_url") or ""),
                spec_value_ids=spec_value_ids or None,
                spec_value_text=spec_value_text,
            )
            db.add(sku)
            await db.flush()
            await catalog.sync_product_aggregate(db, product.id)
            await db.flush()
            await db.refresh(sku)
            return {
                "id": sku.id,
                "product_id": sku.product_id,
                "code": sku.code,
                "spec_text": sku.spec_text,
                "price": float(sku.price or 0),
                "stock": sku.stock,
                "sold": sku.sold,
                "status": sku.status,
                "sort_order": sku.sort_order,
                "image_url": sku.image_url or "",
                "spec_value_ids": list(sku.spec_value_ids or []),
                "spec_value_text": sku.spec_value_text or "",
            }


async def update_sku(sku_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """修改商品规格。已售数量不可改，避免与历史订单口径打架。"""
    async with SessionLocal() as db:
        async with db.begin():
            sku = await db.get(ProductSku, sku_id)
            if not sku:
                raise DomainError("MALL_SKU_NOT_FOUND", "商品规格不存在", 404)
            if "code" in payload:
                code = str(payload.get("code") or "").strip()
                if not code:
                    raise DomainError("VALIDATION_ERROR", "规格编码不能为空", 422)
                duplicated = await db.scalar(
                    select(ProductSku.id).where(ProductSku.code == code, ProductSku.id != sku.id)
                )
                if duplicated:
                    raise DomainError("MALL_SKU_CODE_DUPLICATED", "规格编码已存在", 409)
                sku.code = code
            if "spec_text" in payload:
                sku.spec_text = str(payload.get("spec_text") or "")
            if "price" in payload:
                sku.price = money(payload.get("price"))
            if "stock" in payload:
                sku.stock = max(0, int(payload.get("stock", sku.stock)))
            if "status" in payload:
                status = str(payload.get("status") or catalog.STATUS_ON)
                if status not in (catalog.STATUS_ON, catalog.STATUS_OFF, catalog.STATUS_DRAFT):
                    raise DomainError("VALIDATION_ERROR", "规格状态只能是 on / off / draft", 422)
                sku.status = status
            if "sort_order" in payload:
                sku.sort_order = int(payload.get("sort_order", sku.sort_order))
            if "image_url" in payload:
                sku.image_url = str(payload.get("image_url") or "")
            if "spec_value_ids" in payload:
                spec_value_ids, spec_value_text = await catalog.resolve_sku_spec_values(
                    db, sku.product_id, payload.get("spec_value_ids")
                )
                await catalog.ensure_unique_sku_combo(
                    db, sku.product_id, spec_value_ids, exclude_sku_id=sku.id
                )
                sku.spec_value_ids = spec_value_ids or None
                sku.spec_value_text = spec_value_text
            await catalog.sync_product_aggregate(db, sku.product_id)
            await db.flush()
            await db.refresh(sku)
            return {
                "id": sku.id,
                "product_id": sku.product_id,
                "code": sku.code,
                "spec_text": sku.spec_text,
                "price": float(sku.price or 0),
                "stock": sku.stock,
                "sold": sku.sold,
                "status": sku.status,
                "sort_order": sku.sort_order,
                "image_url": sku.image_url or "",
                "spec_value_ids": list(sku.spec_value_ids or []),
                "spec_value_text": sku.spec_value_text or "",
            }


async def delete_sku(sku_id: str) -> dict[str, Any]:
    """删除商品规格。已有成交记录的规格不可删，避免历史订单对不上账。"""
    async with SessionLocal() as db:
        async with db.begin():
            sku = await db.get(ProductSku, sku_id)
            if not sku:
                raise DomainError("MALL_SKU_NOT_FOUND", "商品规格不存在", 404)
            if (sku.sold or 0) > 0:
                raise DomainError(
                    "MALL_SKU_HAS_SALES",
                    "该规格已有成交记录，不能删除，可改为下架",
                    409,
                    {"sold": sku.sold},
                )
            product_id = sku.product_id
            await db.execute(delete(CartItem).where(CartItem.sku_id == sku.id))
            await db.delete(sku)
            await db.flush()
            await catalog.sync_product_aggregate(db, product_id)
            await db.flush()
            return {"id": sku_id, "removed": True, "product_id": product_id}


async def delete_product(product_id: str) -> dict[str, Any]:
    """删除商品（连同规格与购物车行）。

    有成交记录的商品不物理删除：订单明细里是快照，商品没了就对不上账。
    这类商品只能下架。
    """
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if not product:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            ordered = await db.scalar(
                select(func.count())
                .select_from(OrderItem)
                .where(OrderItem.product_id == product.id)
            )
            if int(ordered or 0) > 0:
                raise DomainError(
                    "MALL_PRODUCT_HAS_ORDERS",
                    "该商品已有成交记录，不能删除，请改为下架",
                    409,
                    {"order_items": int(ordered)},
                )
            sku_count = await db.scalar(
                select(func.count()).select_from(ProductSku).where(ProductSku.product_id == product.id)
            )
            await db.execute(delete(ProductSku).where(ProductSku.product_id == product.id))
            await db.execute(delete(CartItem).where(CartItem.product_id == product.id))
            await db.delete(product)
            await db.flush()
            return {"id": product_id, "removed": True, "skus_removed": int(sku_count or 0)}


async def mall_stats(category_id: str = "") -> dict[str, Any]:
    """交易看板：订单量 / 成交额 / 客单价 / 分类分布；可按类目切片（W3-7）。"""
    async with SessionLocal() as db:
        paid_statuses = [states.ORDER_PAID, states.ORDER_COMPLETED]
        if category_id:
            # 类目切片：成交额与订单数按「含该类目明细且已支付/完成」的订单聚合
            item_rows = (
                await db.execute(
                    select(OrderItem.order_id, OrderItem.subtotal)
                    .join(Product, Product.id == OrderItem.product_id)
                    .join(Order, Order.id == OrderItem.order_id)
                    .where(or_(Product.category_id == category_id, Product.category == category_id), Order.status.in_(paid_statuses))
                )
            ).all()
            revenue_value = money(sum(money(subtotal) for _oid, subtotal in item_rows))
            paid_count = len({oid for oid, _sub in item_rows})
            stats = {
                "total_orders": int(paid_count or 0),
                "paid_orders": paid_count,
                "completed_orders": 0,
                "revenue": float(revenue_value),
                "avg_order_amount": float(money(revenue_value / paid_count)) if paid_count else 0.0,
                "category_slice": category_id,
                "generated_at": utcnow_iso(),
            }
            stats.update(await _stats_enhanced(db))  # 增强指标（趋势/漏斗）为全局口径，切片视图不重复过滤
            return stats
        total_orders = await db.scalar(select(func.count()).select_from(Order))
        paid_orders = await db.scalar(
            select(func.count()).select_from(Order).where(Order.status == states.ORDER_PAID)
        )
        completed = await db.scalar(
            select(func.count()).select_from(Order).where(Order.status == states.ORDER_COMPLETED)
        )
        revenue = await db.scalar(
            select(func.coalesce(func.sum(Order.pay_amount), 0)).where(Order.status.in_([states.ORDER_PAID, states.ORDER_COMPLETED]))
        )
        sku_count = await db.scalar(select(func.count()).select_from(ProductSku))
        product_count = await db.scalar(select(func.count()).select_from(Product))
        category_rows = (
            await db.execute(
                select(Product.category, func.count(Product.id))
                .where(Product.category != "")
                .group_by(Product.category)
                .order_by(func.count(Product.id).desc())
            )
        ).all()
        revenue_value = money(revenue or 0)
        paid_count = int(paid_orders or 0) + int(completed or 0)
        stats = {
            "total_orders": int(total_orders or 0),
            "paid_orders": paid_count,
            "completed_orders": int(completed or 0),
            "revenue": float(revenue_value),
            "avg_order_amount": float(money(revenue_value / paid_count)) if paid_count else 0.0,
            "product_count": int(product_count or 0),
            "sku_count": int(sku_count or 0),
            "categories": [{"category": c, "count": int(n)} for c, n in category_rows],
            "generated_at": utcnow_iso(),
        }
        stats.update(await _stats_enhanced(db))
        return stats


async def _stats_enhanced(db, category_id: str = "") -> dict[str, Any]:
    """P1 看板增强：GMV 趋势 / 转化漏斗 / 复购率 / 商品动销 / 退款原因分布。"""
    from datetime import timedelta

    from sqlalchemy import Date, cast

    from app.modules.mall.models import MallRefundRequest

    now = utcnow()
    trend_rows = (
        await db.execute(
            select(cast(Order.paid_at, Date), func.coalesce(func.sum(Order.pay_amount), 0))
            .where(Order.status.in_([states.ORDER_PAID, states.ORDER_COMPLETED]), Order.paid_at.is_not(None), Order.paid_at >= now - timedelta(days=30))
            .group_by(cast(Order.paid_at, Date))
            .order_by(cast(Order.paid_at, Date))
        )
    ).all()
    # 漏斗口径（30 天，按时间窗内是否到达过该节点累计）：
    # 虚拟商品支付即完成、不会写 shipped_at，因此「已发货」节点同时计入已完成订单，
    # 避免出现「已完成 170 > 已发货 14」的非单调漏斗；paid 仍以 paid_at 为准。
    funnel = {
        "created": await db.scalar(select(func.count()).select_from(Order).where(Order.created_at >= now - timedelta(days=30))),
        "paid": await db.scalar(select(func.count()).select_from(Order).where(Order.paid_at.is_not(None), Order.paid_at >= now - timedelta(days=30))),
        "shipped": await db.scalar(
            select(func.count()).select_from(Order).where(
                or_(
                    (Order.shipped_at.is_not(None)) & (Order.shipped_at >= now - timedelta(days=30)),
                    (Order.completed_at.is_not(None)) & (Order.completed_at >= now - timedelta(days=30)),
                )
            )
        ),
        "completed": await db.scalar(select(func.count()).select_from(Order).where(Order.completed_at.is_not(None), Order.completed_at >= now - timedelta(days=30))),
    }
    buyers = (
        await db.execute(
            select(func.count(func.distinct(Order.account_id)))
            .where(Order.status.in_([states.ORDER_PAID, states.ORDER_COMPLETED]))
        )
    ).scalar()
    repeat_buyers = (
        await db.execute(
            select(func.count()).select_from(
                select(Order.account_id)
                .where(Order.status.in_([states.ORDER_PAID, states.ORDER_COMPLETED]))
                .group_by(Order.account_id)
                .having(func.count(Order.id) >= 2)
                .subquery()
            )
        )
    ).scalar()
    top_products = (
        await db.execute(
            select(Product.id, Product.title, Product.sales)
            .where(Product.status == "on")
            .order_by(Product.sales.desc())
            .limit(5)
        )
    ).all()
    slow_products = (
        await db.execute(
            select(Product.id, Product.title, Product.sales)
            .where(Product.status == "on", Product.sales == 0)
            .order_by(Product.created_at.desc())
            .limit(5)
        )
    ).all()
    refund_reasons = (
        await db.execute(
            select(MallRefundRequest.reason, func.count(MallRefundRequest.id))
            .where(MallRefundRequest.status != "cancelled")
            .group_by(MallRefundRequest.reason)
            .order_by(func.count(MallRefundRequest.id).desc())
            .limit(8)
        )
    ).all()
    return {
        "gmv_trend": [{"date": str(d), "amount": float(money(v or 0))} for d, v in trend_rows],
        "funnel": {k: int(v or 0) for k, v in funnel.items()},
        "repeat_rate": round(float(repeat_buyers or 0) / float(buyers or 1), 4),
        "top_products": [{"id": pid, "title": t, "sales": int(s or 0)} for pid, t, s in top_products],
        "slow_products": [{"id": pid, "title": t} for pid, t, _s in slow_products],
        "refund_reasons": [{"reason": r or "未填写", "count": int(n)} for r, n in refund_reasons],
    }
