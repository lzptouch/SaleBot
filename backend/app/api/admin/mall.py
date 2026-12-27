"""管理端商城路由：商品与规格维护、订单履约与售后、库存调整、交易看板、凭证对账。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.bootstrap.models import Account, Product
from app.modules.mall import catalog, hot, notify, points, promotion, refund, remind, review, seckill, service
from app.modules.mall.models import ProductSku
from app.modules.mall.money import money
from app.platform.audit.service import audit
from app.platform.identity.auth import require_permission
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok
from app.shared.serialization import model_dict

router = APIRouter(prefix="/api/v1/admin/mall", tags=["管理端-商城"])


@router.get("/products")
async def list_products(
    q: str = "",
    category: str = "",
    category_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    return ok(
        await catalog.list_products(
            q=q,
            category=category,
            category_id=category_id,
            page=page,
            page_size=page_size,
            include_off=True,
        )
    )


@router.post("/products")
async def create_product(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    title = str(payload.get("title") or "").strip()
    if not title:
        raise DomainError("VALIDATION_ERROR", "商品标题不能为空", 422)
    price = money(payload.get("price", 0))
    delivery_type = str(payload.get("delivery_type") or "virtual")
    skus = payload.get("skus") or []

    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=str(payload.get("sku") or "").strip() or f"SPU-{title[:16]}",
                title=title,
                subtitle=str(payload.get("subtitle") or ""),
                category=str(payload.get("category") or ""),
                category_id=str(payload.get("category_id") or ""),
                image_url=str(payload.get("image_url") or ""),
                gallery=payload.get("gallery"),
                price=price,
                min_price=price,
                stock=0,
                sales=0,
                status=str(payload.get("status") or "draft"),
                delivery_type=delivery_type,
                vendor=str(payload.get("vendor") or ""),
                description=str(payload.get("description") or ""),
                detail=str(payload.get("detail") or ""),
            )
            db.add(product)
            await db.flush()
            for index, sku_payload in enumerate(skus):
                sku_price = money(sku_payload.get("price", price))
                db.add(
                    ProductSku(
                        product_id=product.id,
                        code=str(sku_payload.get("code") or f"{product.sku}-S{index + 1}"),
                        spec_text=str(sku_payload.get("spec_text") or ""),
                        price=sku_price,
                        stock=int(sku_payload.get("stock", 0)),
                        sold=0,
                        status=str(sku_payload.get("status") or "on"),
                        sort_order=index,
                        image_url=str(sku_payload.get("image_url") or ""),
                    )
                )
            await db.flush()
            await catalog.sync_product_aggregate(db, product.id)
            await db.flush()
            product_id = product.id
            product_data = model_dict(product)
            product_data["price"] = float(product.price)
            product_data["min_price"] = float(product.min_price)

    await audit(account.id, account.primary_role, "mall.product.create", "mall_product", product_id, after={"title": title})
    return ok(product_data)


@router.patch("/products/{product_id}")
async def update_product(
    product_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if not product:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            before = {"title": product.title, "price": float(product.price), "status": product.status}
            for field in ("title", "subtitle", "category", "image_url", "description", "detail", "vendor", "delivery_type", "category_id"):
                if field in payload:
                    setattr(product, field, str(payload.get(field) or ""))
            if "status" in payload:
                product.status = str(payload.get("status") or "draft")
            if "price" in payload:
                product.price = money(payload.get("price"))
                product.min_price = product.price
            if "gallery" in payload:
                product.gallery = payload.get("gallery")
            await catalog.sync_product_aggregate(db, product.id)
            await db.flush()
            product_data = model_dict(product)
            product_data["price"] = float(product.price)
            product_data["min_price"] = float(product.min_price)

    await audit(account.id, account.primary_role, "mall.product.update", "mall_product", product_id, before=before, after=product_data)
    return ok(product_data)


@router.post("/products/{product_id}/publish")
async def publish_product(
    product_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """上架 / 下架。上架前过合规复核，命中 block 拒绝上架。"""
    action = str(payload.get("action") or "on")
    if action not in (catalog.STATUS_ON, catalog.STATUS_OFF, catalog.STATUS_DRAFT):
        raise DomainError("VALIDATION_ERROR", "商品状态只能是 on / off / draft", 422)

    async with SessionLocal() as db:
        product = await db.get(Product, product_id)
        if not product:
            raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)

    if action == catalog.STATUS_ON:
        from app.platform.compliance import classify

        report = classify(f"{product.title}\n{product.description}")
        if report["blocked"]:
            raise DomainError(
                "MALL_PRODUCT_COMPLIANCE_BLOCKED",
                "商品描述命中合规规则，拒绝上架",
                422,
                {"findings": report["findings"]},
            )

    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(Product, product_id)
            if not row:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            before = {"status": row.status}
            row.status = action
            if action == catalog.STATUS_ON and not row.published_at:
                from app.shared.db import utcnow

                row.published_at = utcnow()
            await db.flush()
            after = {"status": row.status}

    await audit(account.id, account.primary_role, "mall.product.publish", "mall_product", product_id, before=before, after=after)
    return ok(after)


@router.get("/products/{product_id}")
async def product_detail(
    product_id: str,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """商品详情（管理端）：不计数浏览量，返回全部状态的规格明细。"""
    return ok(await catalog.admin_product_detail(product_id))


@router.delete("/products/{product_id}")
async def delete_product(
    product_id: str,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """删除商品。已有成交记录的商品返回 409，应改用下架。"""
    result = await service.delete_product(product_id)
    await audit(account.id, account.primary_role, "mall.product.delete", "mall_product", product_id, after=result)
    return ok(result)


@router.post("/products/{product_id}/skus")
async def create_sku(
    product_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """新增商品规格。"""
    result = await service.create_sku(product_id, payload)
    await audit(account.id, account.primary_role, "mall.sku.create", "mall_sku", result["id"], after=result)
    return ok(result)


@router.patch("/skus/{sku_id}")
async def update_sku(
    sku_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """修改商品规格。"""
    result = await service.update_sku(sku_id, payload)
    await audit(account.id, account.primary_role, "mall.sku.update", "mall_sku", sku_id, after=result)
    return ok(result)


@router.delete("/skus/{sku_id}")
async def delete_sku(
    sku_id: str,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """删除商品规格。已有成交记录的规格返回 409，应改为下架。"""
    result = await service.delete_sku(sku_id)
    await audit(account.id, account.primary_role, "mall.sku.delete", "mall_sku", sku_id, after=result)
    return ok(result)


@router.post("/skus/{sku_id}/stock")
async def adjust_stock(
    sku_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:stock.manage")),
):
    delta = int(payload.get("delta", 0))
    if delta == 0:
        raise DomainError("VALIDATION_ERROR", "库存调整量不能为 0", 422)
    result = await service.adjust_stock(sku_id, delta)
    await audit(account.id, account.primary_role, "mall.stock.adjust", "mall_sku", sku_id, after={"delta": delta, "stock": result["stock"]})
    return ok(result)


@router.get("/skus")
async def list_skus(
    product_id: str = "",
    account: Account = Depends(require_permission("mall:product.manage")),
):
    async with SessionLocal() as db:
        stmt = select(ProductSku)
        if product_id:
            stmt = stmt.where(ProductSku.product_id == product_id)
        rows = (await db.execute(stmt.order_by(ProductSku.sort_order))).scalars().all()
        return ok({"items": [model_dict(row) for row in rows]})


@router.get("/orders")
async def list_orders(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:order.read.all")),
):
    return ok(await service.list_orders("", status=status, page=page, page_size=page_size, admin_view=True))


@router.get("/orders/{order_id}")
async def order_detail(
    order_id: str,
    account: Account = Depends(require_permission("mall:order.read.all")),
):
    return ok(await service.get_order_detail(order_id, admin_view=True))


@router.post("/orders/{order_id}/ship")
async def ship_order(
    order_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.fulfill")),
):
    logistics_no = str(payload.get("logistics_no") or "")
    result = await service.ship_order(order_id, logistics_no)
    await audit(account.id, account.primary_role, "mall.order.ship", "mall_order", order_id, after={"logistics_no": logistics_no})
    return ok(result)


@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.fulfill")),
):
    from app.modules.mall import checkout

    reason = str(payload.get("reason") or "管理员取消")
    result = await checkout.cancel_order("", order_id, reason)
    await audit(account.id, account.primary_role, "mall.order.cancel", "mall_order", order_id, after={"reason": reason})
    return ok(result)


@router.post("/orders/{order_id}/refund")
async def refund_order(
    order_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.refund")),
):
    reason = str(payload.get("reason") or "管理员退款")
    result = await service.refund_order(order_id, reason)
    await audit(account.id, account.primary_role, "mall.order.refund", "mall_order", order_id, after={"reason": reason})
    return ok(result)


@router.get("/stats")
async def stats(category_id: str = "", account: Account = Depends(require_permission("mall:stats.read"))):
    """交易看板；category_id 非空时按类目切片（W3-7）。"""
    return ok(await service.mall_stats(category_id=category_id))


@router.post("/messages/hot-products/run")
async def run_hot_products(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """手动生成并推送昨日热销榜（不依赖定时器，便于演示与验证）。

    body 可带 `{"date": "YYYY-MM-DD", "force": true}`；
    `force` 忽略当日幂等判定，重复推送。
    """
    date_key = str(payload.get("date") or "").strip()
    force = bool(payload.get("force"))
    result = await hot.publish_hot_products(date_key, force=force)
    await audit(
        account.id,
        account.primary_role,
        "mall.hot_product.publish",
        "user_message",
        str(result.get("date")),
        after=result,
    )
    return ok(result)


@router.get("/messages/hot-products")
async def hot_products(account: Account = Depends(require_permission("mall:product.manage"))):
    """查看当前生效的昨日热销榜。"""
    return ok(await hot.current_hot_products())


@router.post("/messages/campaign")
async def push_campaign(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    """向全量或指定用户推送优惠大促消息。"""
    title = str(payload.get("title") or "").strip()
    content = str(payload.get("content") or "").strip()
    if not title or not content:
        raise DomainError("VALIDATION_ERROR", "推送标题与内容不能为空", 422)
    account_ids = [str(x) for x in payload.get("account_ids") or [] if str(x).strip()] or None
    count = await notify.fanout_message(
        category="promotion",
        kind="campaign",
        title=title,
        content=content,
        payload={"link": payload.get("link") or "/mall"},
        account_ids=account_ids,
    )
    await audit(account.id, account.primary_role, "mall.campaign.push", "user_message", title, after={"delivered": count})
    return ok({"delivered": count})


@router.get("/categories/tree")
async def admin_categories_tree(account: Account = Depends(require_permission("mall:product.manage"))):
    return ok({"items": await promotion.category_tree(admin=True)})


@router.post("/categories")
async def admin_create_category(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.save_category(payload)
    await audit(account.id, account.primary_role, "mall.category.create", "mall_category", result["id"], after=result)
    return ok(result)


@router.patch("/categories/{category_id}")
async def admin_update_category(category_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.save_category(payload, category_id=category_id)
    await audit(account.id, account.primary_role, "mall.category.update", "mall_category", category_id, after=result)
    return ok(result)


@router.delete("/categories/{category_id}")
async def admin_delete_category(category_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.delete_category(category_id)
    await audit(account.id, account.primary_role, "mall.category.delete", "mall_category", category_id, after=result)
    return ok(result)


@router.get("/banners")
async def admin_banners(account: Account = Depends(require_permission("mall:product.manage"))):
    return ok({"items": await promotion.list_banners(admin=True)})


@router.post("/banners")
async def admin_create_banner(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.save_banner(payload)
    await audit(account.id, account.primary_role, "mall.banner.create", "mall_banner", result["id"], after=result)
    return ok(result)


@router.patch("/banners/{banner_id}")
async def admin_update_banner(banner_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.save_banner(payload, banner_id=banner_id)
    await audit(account.id, account.primary_role, "mall.banner.update", "mall_banner", banner_id, after=result)
    return ok(result)


@router.delete("/banners/{banner_id}")
async def admin_delete_banner(banner_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.delete_banner(banner_id)
    await audit(account.id, account.primary_role, "mall.banner.delete", "mall_banner", banner_id, after=result)
    return ok(result)


@router.get("/recommends")
async def admin_recommends(account: Account = Depends(require_permission("mall:product.manage"))):
    return ok(await promotion.list_recommends(pool="featured"))


@router.post("/recommends")
async def admin_save_recommend(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.save_recommend(payload)
    await audit(account.id, account.primary_role, "mall.recommend.save", "mall_recommend", result["id"], after=result)
    return ok(result)


@router.delete("/recommends/{recommend_id}")
async def admin_delete_recommend(recommend_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.delete_recommend(recommend_id)
    await audit(account.id, account.primary_role, "mall.recommend.delete", "mall_recommend", recommend_id, after=result)
    return ok(result)


@router.post("/coupons")
async def admin_create_coupon(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.create_coupon(payload)
    await audit(account.id, account.primary_role, "mall.coupon.create", "mall_coupon", result["id"], after=result)
    return ok(result)


@router.patch("/coupons/{coupon_id}")
async def admin_update_coupon(coupon_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await promotion.update_coupon(coupon_id, payload)
    await audit(account.id, account.primary_role, "mall.coupon.update", "mall_coupon", coupon_id, after=result)
    return ok(result)


@router.post("/coupons/{coupon_id}/grant")
async def admin_grant_coupon(coupon_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    account_ids = [str(x) for x in payload.get("account_ids") or [] if str(x).strip()] or None
    result = await promotion.grant_coupon(coupon_id, account_ids=account_ids)
    await audit(account.id, account.primary_role, "mall.coupon.grant", "mall_coupon", coupon_id, after=result)
    return ok(result)


@router.get("/reviews")
async def admin_list_reviews(
    status: str = "",
    product_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """评价列表：status 为空返回全部，pending 为待审核队列。"""
    return ok(await review.list_reviews_admin(status=status, product_id=product_id, page=page, page_size=page_size))


@router.post("/reviews/{review_id}/moderate")
async def admin_moderate_review(
    review_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """审核动作：approve（pending → visible）/ hide / show；可附带商家回复。"""
    action = str(payload.get("action") or "").strip()
    result = await review.moderate_review(review_id, action, str(payload.get("reply") or ""))
    await audit(account.id, account.primary_role, f"mall.review.{action}", "mall_review", review_id, after={"status": result["status"]})
    return ok(result)


@router.get("/refund-requests")
async def admin_refund_requests(status: str = "", order_id: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:order.read.all"))):
    """售后单列表：status=applied 为待审核队列。"""
    return ok(await refund.list_requests_admin(status=status, order_id=order_id, page=page, page_size=page_size))


@router.post("/refund-requests/{request_id}/review")
async def admin_review_refund(request_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.read.all"))):
    """售后审核：approve（仅退款直接退款）/ reject；退货退款 approve 后等收货 confirm-receipt。"""
    action = str(payload.get("action") or "")
    result = await refund.review_request(request_id, action, str(payload.get("note") or ""))
    await audit(account.id, account.primary_role, f"mall.refund.{action}", "mall_refund_request", request_id, after={"status": result["status"]})
    return ok(result)


@router.post("/refund-requests/{request_id}/receipt")
async def admin_refund_receipt(request_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.read.all"))):
    """退货退款确认收货并执行退款。"""
    result = await refund.confirm_receipt(request_id, str(payload.get("note") or ""))
    await audit(account.id, account.primary_role, "mall.refund.receipt", "mall_refund_request", request_id, after={"status": result["status"]})
    return ok(result)


@router.get("/points-config")
async def admin_points_config(account: Account = Depends(require_permission("mall:product.manage"))):
    return ok(await points.get_config())


@router.put("/points-config")
async def admin_save_points_config(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await points.save_config(payload)
    await audit(account.id, account.primary_role, "mall.points.config", "system_config", "mall_points", after=result)
    return ok(result)


@router.get("/remind-config")
async def admin_remind_config(account: Account = Depends(require_permission("mall:product.manage"))):
    return ok(await remind.get_config())


@router.put("/remind-config")
async def admin_save_remind_config(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await remind.save_config(payload)
    await audit(account.id, account.primary_role, "mall.remind.config", "system_config", "mall_remind", after=result)
    return ok(result)


@router.get("/seckill/sessions")
async def admin_seckill_sessions(account: Account = Depends(require_permission("mall:product.manage"))):
    return ok(await seckill.list_sessions(admin=True))


@router.post("/seckill/sessions")
async def admin_create_seckill_session(payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await seckill.save_session(payload)
    await audit(account.id, account.primary_role, "mall.seckill.session.create", "mall_seckill_session", result["id"], after=result)
    return ok(result)


@router.patch("/seckill/sessions/{session_id}")
async def admin_update_seckill_session(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await seckill.save_session(payload, session_id)
    await audit(account.id, account.primary_role, "mall.seckill.session.update", "mall_seckill_session", session_id, after=result)
    return ok(result)


@router.post("/seckill/sessions/{session_id}/items")
async def admin_add_seckill_item(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await seckill.add_item(session_id, payload)
    await audit(account.id, account.primary_role, "mall.seckill.item.create", "mall_seckill_item", result["id"], after=result)
    return ok(result)


@router.patch("/seckill/items/{item_id}")
async def admin_update_seckill_item(item_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await seckill.update_item(item_id, payload)
    await audit(account.id, account.primary_role, "mall.seckill.item.update", "mall_seckill_item", item_id, after=result)
    return ok(result)


@router.delete("/seckill/items/{item_id}")
async def admin_remove_seckill_item(item_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await seckill.remove_item(item_id)
    await audit(account.id, account.primary_role, "mall.seckill.item.delete", "mall_seckill_item", item_id, after=result)
    return ok(result)


@router.get("/marketing/events")
async def marketing_events(
    status: str = "",
    limit: int = 50,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    """营销事件 outbox 可观测（W3-3）：pending/done/dead 三态 + 重试次数 + 死信原因。"""
    from sqlalchemy import select

    from app.modules.mall.remind import MARKETING_EVENTS
    from app.shared.outbox import OutboxEvent

    limit = max(1, min(200, limit))
    async with SessionLocal() as db:
        stmt = (
            select(OutboxEvent)
            .where(OutboxEvent.event_type.in_(MARKETING_EVENTS))
            .order_by(OutboxEvent.id.desc())
            .limit(500)
        )
        if status in {"pending", "done", "dead"}:
            stmt = stmt.where(OutboxEvent.status == status)
        rows = (await db.execute(stmt)).scalars().all()
    events = [
        {
            "id": row.id,
            "type": row.event_type,
            "dedup_key": row.dedup_key,
            "status": row.status,
            "attempts": int(row.attempts or 0),
            "next_retry_at": row.next_retry_at.isoformat() if row.next_retry_at else "",
            "last_error": row.last_error,
            "payload_summary": {k: str(v)[:64] for k, v in (row.payload or {}).items()},
        }
        for row in rows
    ]
    return ok({"events": events[:limit], "total": len(events)})


@router.post("/reconcile/import")
async def reconcile_import(payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.manage"))):
    """W3-5：导入三方对账记录并生成差异单。"""
    from app.modules.mall import reconcile

    result = await reconcile.import_records(str(payload.get("channel") or ""), payload.get("records") or [], account.id)
    await audit(account.id, account.primary_role, "mall.reconcile.import", "mall_reconcile", result["channel"], after=result)
    return ok(result)


@router.get("/reconcile/diffs")
async def reconcile_diffs(status: str = "", account: Account = Depends(require_permission("mall:order.manage"))):
    from app.modules.mall import reconcile

    return ok(await reconcile.list_diffs(status))


@router.post("/reconcile/diffs/{diff_id}/resolve")
async def reconcile_resolve(diff_id: int, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.manage"))):
    from app.modules.mall import reconcile

    result = await reconcile.resolve_diff(diff_id, str(payload.get("action") or ""), str(payload.get("note") or ""), account.id)
    await audit(account.id, account.primary_role, f"mall.reconcile.{result['status']}", "mall_reconcile_diff", str(diff_id), after=result)
    return ok(result)


@router.get("/refund-auto-rule")
async def refund_auto_rule_get(account: Account = Depends(require_permission("mall:order.manage"))):
    from app.modules.mall import refund

    return ok(await refund.get_auto_rule())


@router.put("/refund-auto-rule")
async def refund_auto_rule_put(payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.manage"))):
    from app.modules.mall import refund

    return ok(await refund.save_auto_rule(payload, account.id))
