"""管理端商城路由：商品与规格维护、订单履约与售后、库存调整、交易看板、凭证对账。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy import select

from app.bootstrap.models import Account, Product
from app.modules.mall import (
    catalog,
    content,
    files,
    hot,
    live,
    member,
    notify,
    points,
    promotion,
    recharge,
    refund,
    remind,
    review,
    seckill,
    service,
    wallet,
    withdraw,
)
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import MallBrand, MallSupplier, ProductSku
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
    brand_id: str = "",
    page: int = 1,
    page_size: int = 20,
    include_recycled: bool = False,
    account: Account = Depends(require_permission("mall:product.manage")),
):
    return ok(
        await catalog.list_products(
            q=q,
            category=category,
            category_id=category_id,
            brand_id=brand_id,
            page=page,
            page_size=page_size,
            include_off=True,
            include_recycled=include_recycled,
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
    brand_id = str(payload.get("brand_id") or "").strip()
    supplier_id = str(payload.get("supplier_id") or "").strip()
    tags = payload.get("tags")
    if tags is not None and not isinstance(tags, list):
        raise DomainError("VALIDATION_ERROR", "tags 必须为数组", 422)
    virtual_sales = int(payload.get("virtual_sales") or 0)
    virtual_views = int(payload.get("virtual_views") or 0)
    if virtual_sales < 0 or virtual_views < 0:
        raise DomainError("VALIDATION_ERROR", "虚拟销量/浏览量不能为负数", 422)

    async with SessionLocal() as db:
        async with db.begin():
            if brand_id and await db.get(MallBrand, brand_id) is None:
                raise DomainError("MALL_BRAND_NOT_FOUND", "品牌不存在", 422)
            if supplier_id and await db.get(MallSupplier, supplier_id) is None:
                raise DomainError("MALL_SUPPLIER_NOT_FOUND", "供应商不存在", 422)
            product = Product(
                sku=str(payload.get("sku") or "").strip() or f"SPU-{title[:16]}",
                title=title,
                subtitle=str(payload.get("subtitle") or ""),
                category=str(payload.get("category") or ""),
                category_id=str(payload.get("category_id") or ""),
                image_url=str(payload.get("image_url") or ""),
                gallery=payload.get("gallery"),
                brand_id=brand_id,
                supplier_id=supplier_id,
                tags=[str(item)[:32] for item in (tags or [])][:20],
                video_url=str(payload.get("video_url") or "")[:512],
                is_new=bool(payload.get("is_new", False)),
                is_best=bool(payload.get("is_best", False)),
                is_like=bool(payload.get("is_like", False)),
                virtual_sales=virtual_sales,
                virtual_views=virtual_views,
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
            if "brand_id" in payload:
                brand_id = str(payload.get("brand_id") or "").strip()
                if brand_id and await db.get(MallBrand, brand_id) is None:
                    raise DomainError("MALL_BRAND_NOT_FOUND", "品牌不存在", 422)
                product.brand_id = brand_id
            if "supplier_id" in payload:
                supplier_id = str(payload.get("supplier_id") or "").strip()
                if supplier_id and await db.get(MallSupplier, supplier_id) is None:
                    raise DomainError("MALL_SUPPLIER_NOT_FOUND", "供应商不存在", 422)
                product.supplier_id = supplier_id
            if "tags" in payload:
                tags = payload.get("tags")
                if tags is not None and not isinstance(tags, list):
                    raise DomainError("VALIDATION_ERROR", "tags 必须为数组", 422)
                product.tags = [str(item)[:32] for item in (tags or [])][:20]
            if "video_url" in payload:
                product.video_url = str(payload.get("video_url") or "")[:512]
            for flag in ("is_new", "is_best", "is_like"):
                if flag in payload:
                    setattr(product, flag, bool(payload.get(flag)))
            for field in ("virtual_sales", "virtual_views"):
                if field in payload:
                    value = int(payload.get(field) or 0)
                    if value < 0:
                        raise DomainError("VALIDATION_ERROR", "虚拟销量/浏览量不能为负数", 422)
                    setattr(product, field, value)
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


@router.get("/members")
async def admin_members(
    keyword: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:member.manage")),
):
    return ok(await member.list_members(keyword=keyword, page=page, page_size=page_size))


@router.get("/member/levels")
async def admin_member_levels(
    account: Account = Depends(require_permission("mall:member.manage")),
):
    return ok({"items": await member.get_levels(admin=True)})


@router.post("/member/levels")
async def admin_create_member_level(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:member.manage")),
):
    result = await member.save_level(payload=payload)
    await audit(account.id, account.primary_role, "mall.member.level.create", "mall_member_level", result["id"], after=result)
    return ok(result)


@router.patch("/member/levels/{level_id}")
async def admin_update_member_level(
    level_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:member.manage")),
):
    result = await member.save_level(level_id=level_id, payload=payload)
    await audit(account.id, account.primary_role, "mall.member.level.update", "mall_member_level", level_id, after=result)
    return ok(result)


@router.post("/members/{account_id}/adjust")
async def admin_adjust_member(
    account_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:member.manage")),
):
    result = await member.adjust_member(
        account_id,
        growth_delta=int(payload.get("growth_delta") or 0),
        level_id=str(payload.get("level_id") or ""),
        group_id=str(payload.get("group_id") or ""),
    )
    await audit(account.id, account.primary_role, "mall.member.adjust", "mall_member_profile", account_id, after=result)
    return ok(result)


@router.get("/account-logs")
async def admin_account_logs(
    account_id: str = "",
    asset_type: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:finance.read")),
):
    return ok(
        await wallet.list_logs(
            account_id,
            all_accounts=not bool(account_id),
            asset_type=asset_type,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/pay-methods")
async def admin_pay_methods(
    account: Account = Depends(require_permission("mall:config.manage")),
):
    return ok({"items": await mall_settings.get_pay_methods()})


@router.put("/pay-methods")
async def admin_save_pay_methods(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:config.manage")),
):
    result = await mall_settings.save_pay_methods(payload)
    await audit(account.id, account.primary_role, "mall.pay_methods.update", "system_config", mall_settings.CONFIG_KEY, after=result)
    return ok({"items": result})


@router.get("/recharge/templates")
async def admin_recharge_templates(
    account: Account = Depends(require_permission("mall:recharge.manage")),
):
    return ok({"items": await recharge.list_templates(admin=True)})


@router.post("/recharge/templates")
async def admin_create_recharge_template(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:recharge.manage")),
):
    result = await recharge.save_template(payload=payload)
    await audit(account.id, account.primary_role, "mall.recharge.template.create", "mall_recharge_template", result["id"], after=result)
    return ok(result)


@router.patch("/recharge/templates/{template_id}")
async def admin_update_recharge_template(
    template_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:recharge.manage")),
):
    result = await recharge.save_template(template_id=template_id, payload=payload)
    await audit(account.id, account.primary_role, "mall.recharge.template.update", "mall_recharge_template", template_id, after=result)
    return ok(result)


@router.get("/recharge/orders")
async def admin_recharge_orders(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:recharge.manage")),
):
    return ok(await recharge.list_orders("", status=status, page=page, page_size=page_size, admin_view=True))


@router.get("/withdrawals")
async def admin_withdrawals(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    return ok(await withdraw.list_requests("", status=status, page=page, page_size=page_size, admin_view=True))


@router.post("/withdrawals/{request_id}/review")
async def admin_review_withdrawal(
    request_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    action = str(payload.get("action") or "")
    result = await withdraw.review(
        request_id,
        action,
        reviewer_id=account.id,
        note=str(payload.get("note") or ""),
    )
    await audit(account.id, account.primary_role, f"mall.withdraw.{action}", "mall_withdraw_request", request_id, after=result)
    return ok(result)


@router.post("/withdrawals/{request_id}/pay")
async def admin_pay_withdrawal(
    request_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    result = await withdraw.pay(
        request_id, operator_id=account.id, note=str(payload.get("note") or "")
    )
    await audit(account.id, account.primary_role, "mall.withdraw.pay", "mall_withdraw_request", request_id, after=result)
    return ok(result)


@router.get("/withdraw-config")
async def admin_withdraw_config(
    account: Account = Depends(require_permission("mall:config.manage")),
):
    return ok(await withdraw.get_config())


@router.put("/withdraw-config")
async def admin_save_withdraw_config(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:config.manage")),
):
    result = await withdraw.save_config(payload)
    await audit(account.id, account.primary_role, "mall.withdraw.config.update", "system_config", withdraw.CONFIG_KEY, after=result)
    return ok(result)


@router.get("/content/brands")
async def admin_brands(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_brands(admin=True)})


@router.post("/content/brands")
async def admin_create_brand(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_brand(payload)
    await audit(account.id, account.primary_role, "mall.brand.create", "mall_brand", result["id"], after=result)
    return ok(result)


@router.patch("/content/brands/{brand_id}")
async def admin_update_brand(brand_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_brand(payload, brand_id)
    await audit(account.id, account.primary_role, "mall.brand.update", "mall_brand", brand_id, after=result)
    return ok(result)


@router.delete("/content/brands/{brand_id}")
async def admin_delete_brand(brand_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_brand(brand_id)
    await audit(account.id, account.primary_role, "mall.brand.delete", "mall_brand", brand_id, after=result)
    return ok(result)


@router.get("/content/suppliers")
async def admin_suppliers(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_suppliers(admin=True)})


@router.post("/content/suppliers")
async def admin_create_supplier(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_supplier(payload)
    await audit(account.id, account.primary_role, "mall.supplier.create", "mall_supplier", result["id"], after=result)
    return ok(result)


@router.patch("/content/suppliers/{supplier_id}")
async def admin_update_supplier(supplier_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_supplier(payload, supplier_id)
    await audit(account.id, account.primary_role, "mall.supplier.update", "mall_supplier", supplier_id, after=result)
    return ok(result)


@router.delete("/content/suppliers/{supplier_id}")
async def admin_delete_supplier(supplier_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_supplier(supplier_id)
    await audit(account.id, account.primary_role, "mall.supplier.delete", "mall_supplier", supplier_id, after=result)
    return ok(result)


@router.get("/content/articles")
async def admin_articles(
    category: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:content.manage")),
):
    return ok(await content.list_articles(admin=True, category=category, page=page, page_size=page_size))


@router.get("/content/articles/{article_id}")
async def admin_article_detail(article_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    return ok(await content.get_article(article_id, admin=True))


@router.post("/content/articles")
async def admin_create_article(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_article(payload)
    await audit(account.id, account.primary_role, "mall.article.create", "mall_article", result["id"], after={"title": result["title"], "status": result["status"]})
    return ok(result)


@router.patch("/content/articles/{article_id}")
async def admin_update_article(article_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_article(payload, article_id)
    await audit(account.id, account.primary_role, "mall.article.update", "mall_article", article_id, after={"title": result["title"], "status": result["status"]})
    return ok(result)


@router.delete("/content/articles/{article_id}")
async def admin_delete_article(article_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_article(article_id)
    await audit(account.id, account.primary_role, "mall.article.delete", "mall_article", article_id, after=result)
    return ok(result)


@router.get("/content/policies")
async def admin_policies(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_policies(admin=True)})


@router.post("/content/policies")
async def admin_save_policy(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_policy(payload)
    await audit(account.id, account.primary_role, "mall.policy.save", "mall_policy", result["id"], after={"type": result["type"]})
    return ok(result)


@router.get("/content/decorations")
async def admin_decorations(scene: str = "", account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_decorations(admin=True, scene=scene)})


@router.post("/content/decorations")
async def admin_create_decoration(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_decoration(payload)
    await audit(account.id, account.primary_role, "mall.decoration.create", "mall_decoration", result["id"], after={"title": result["title"]})
    return ok(result)


@router.patch("/content/decorations/{decoration_id}")
async def admin_update_decoration(decoration_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_decoration(payload, decoration_id)
    await audit(account.id, account.primary_role, "mall.decoration.update", "mall_decoration", decoration_id, after={"title": result["title"]})
    return ok(result)


@router.delete("/content/decorations/{decoration_id}")
async def admin_delete_decoration(decoration_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_decoration(decoration_id)
    await audit(account.id, account.primary_role, "mall.decoration.delete", "mall_decoration", decoration_id, after=result)
    return ok(result)


@router.get("/content/activity-areas")
async def admin_activity_areas(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_activity_areas(admin=True)})


@router.post("/content/activity-areas")
async def admin_create_activity_area(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_activity_area(payload)
    await audit(account.id, account.primary_role, "mall.activity_area.create", "mall_activity_area", result["id"], after={"title": result["title"]})
    return ok(result)


@router.patch("/content/activity-areas/{area_id}")
async def admin_update_activity_area(area_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_activity_area(payload, area_id)
    await audit(account.id, account.primary_role, "mall.activity_area.update", "mall_activity_area", area_id, after={"title": result["title"]})
    return ok(result)


@router.delete("/content/activity-areas/{area_id}")
async def admin_delete_activity_area(area_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_activity_area(area_id)
    await audit(account.id, account.primary_role, "mall.activity_area.delete", "mall_activity_area", area_id, after=result)
    return ok(result)


@router.get("/content/hot-searches")
async def admin_hot_searches(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_hot_searches(admin=True, limit=50)})


@router.post("/content/hot-searches")
async def admin_create_hot_search(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_hot_search(payload)
    await audit(account.id, account.primary_role, "mall.hot_search.create", "mall_hot_search", result["id"], after={"keyword": result["keyword"]})
    return ok(result)


@router.patch("/content/hot-searches/{hot_id}")
async def admin_update_hot_search(hot_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_hot_search(payload, hot_id)
    await audit(account.id, account.primary_role, "mall.hot_search.update", "mall_hot_search", hot_id, after={"keyword": result["keyword"]})
    return ok(result)


@router.delete("/content/hot-searches/{hot_id}")
async def admin_delete_hot_search(hot_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_hot_search(hot_id)
    await audit(account.id, account.primary_role, "mall.hot_search.delete", "mall_hot_search", hot_id, after=result)
    return ok(result)


@router.get("/content/file-categories")
async def admin_file_categories(account: Account = Depends(require_permission("mall:file.manage"))):
    return ok({"items": await files.list_categories(admin=True)})


@router.post("/content/file-categories")
async def admin_create_file_category(payload: dict[str, Any], account: Account = Depends(require_permission("mall:file.manage"))):
    result = await files.save_category(payload)
    await audit(account.id, account.primary_role, "mall.file_category.create", "mall_file_category", result["id"], after=result)
    return ok(result)


@router.patch("/content/file-categories/{category_id}")
async def admin_update_file_category(category_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:file.manage"))):
    result = await files.save_category(payload, category_id)
    await audit(account.id, account.primary_role, "mall.file_category.update", "mall_file_category", category_id, after=result)
    return ok(result)


@router.delete("/content/file-categories/{category_id}")
async def admin_delete_file_category(category_id: str, account: Account = Depends(require_permission("mall:file.manage"))):
    result = await files.delete_category(category_id)
    await audit(account.id, account.primary_role, "mall.file_category.delete", "mall_file_category", category_id, after=result)
    return ok(result)


@router.get("/content/files")
async def admin_files(
    category_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:file.manage")),
):
    return ok(await files.list_files(category_id=category_id, page=page, page_size=page_size))


@router.post("/content/files/upload")
async def admin_upload_file(
    file: UploadFile = File(...),
    category_id: str = Form(""),
    account: Account = Depends(require_permission("mall:file.manage")),
):
    data = await file.read()
    result = await files.save_upload(
        data,
        filename=file.filename or "upload.bin",
        content_type=file.content_type or "",
        uploader_id=account.id,
        category_id=category_id,
    )
    await audit(account.id, account.primary_role, "mall.file.upload", "mall_file", result["id"], after={"filename": result["filename"], "size": result["size"]})
    return ok(result)


@router.delete("/content/files/{file_id}")
async def admin_delete_file(
    file_id: str,
    remove_physical: bool = False,
    account: Account = Depends(require_permission("mall:file.manage")),
):
    result = await files.delete_file(file_id, remove_physical=remove_physical)
    await audit(account.id, account.primary_role, "mall.file.delete", "mall_file", file_id, after=result)
    return ok(result)


@router.get("/products/{product_id}/specs")
async def admin_product_specs(product_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    return ok({"items": await catalog.list_product_specs(product_id, admin=True)})


@router.post("/products/{product_id}/specs")
async def admin_create_spec(product_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await catalog.save_product_spec(product_id, payload)
    await audit(account.id, account.primary_role, "mall.spec.create", "mall_product_spec", result["id"], after={"name": result["name"]})
    return ok(result)


@router.patch("/products/{product_id}/specs/{spec_id}")
async def admin_update_spec(product_id: str, spec_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:product.manage"))):
    result = await catalog.save_product_spec(product_id, payload, spec_id)
    await audit(account.id, account.primary_role, "mall.spec.update", "mall_product_spec", spec_id, after={"name": result["name"]})
    return ok(result)


@router.delete("/products/{product_id}/specs/{spec_id}")
async def admin_delete_spec(product_id: str, spec_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await catalog.delete_product_spec(product_id, spec_id)
    await audit(account.id, account.primary_role, "mall.spec.delete", "mall_product_spec", spec_id, after=result)
    return ok(result)


@router.post("/products/{product_id}/recycle")
async def admin_recycle_product(product_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await catalog.recycle_product(product_id)
    await audit(account.id, account.primary_role, "mall.product.recycle", "mall_product", product_id, after=result)
    return ok(result)


@router.post("/products/{product_id}/restore")
async def admin_restore_product(product_id: str, account: Account = Depends(require_permission("mall:product.manage"))):
    result = await catalog.restore_product(product_id)
    await audit(account.id, account.primary_role, "mall.product.restore", "mall_product", product_id, after=result)
    return ok(result)


@router.get("/content/live/rooms")
async def admin_live_rooms(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await live.list_rooms(admin=True, limit=100)})


@router.post("/content/live/rooms")
async def admin_create_live_room(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await live.save_room(payload)
    await audit(account.id, account.primary_role, "mall.live_room.create", "mall_live_room", result["id"], after={"title": result["title"]})
    return ok(result)


@router.patch("/content/live/rooms/{room_id}")
async def admin_update_live_room(room_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await live.save_room(payload, room_id)
    await audit(account.id, account.primary_role, "mall.live_room.update", "mall_live_room", room_id, after={"title": result["title"]})
    return ok(result)


@router.delete("/content/live/rooms/{room_id}")
async def admin_delete_live_room(room_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await live.delete_room(room_id)
    await audit(account.id, account.primary_role, "mall.live_room.delete", "mall_live_room", room_id, after=result)
    return ok(result)


@router.get("/content/ad-positions")
async def admin_ad_positions(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_ad_positions(admin=True)})


@router.post("/content/ad-positions")
async def admin_create_ad_position(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_ad_position(payload)
    await audit(account.id, account.primary_role, "mall.ad_position.create", "mall_ad_position", result["id"], after={"code": result["code"]})
    return ok(result)


@router.patch("/content/ad-positions/{position_id}")
async def admin_update_ad_position(position_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_ad_position(payload, position_id)
    await audit(account.id, account.primary_role, "mall.ad_position.update", "mall_ad_position", position_id, after={"code": result["code"]})
    return ok(result)


@router.delete("/content/ad-positions/{position_id}")
async def admin_delete_ad_position(position_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_ad_position(position_id)
    await audit(account.id, account.primary_role, "mall.ad_position.delete", "mall_ad_position", position_id, after=result)
    return ok(result)


@router.get("/content/ads")
async def admin_ads(account: Account = Depends(require_permission("mall:content.manage"))):
    return ok({"items": await content.list_ads(admin=True)})


@router.post("/content/ads")
async def admin_create_ad(payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_ad(payload)
    await audit(account.id, account.primary_role, "mall.ad.create", "mall_ad", result["id"], after={"name": result["name"]})
    return ok(result)


@router.patch("/content/ads/{ad_id}")
async def admin_update_ad(ad_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.save_ad(payload, ad_id)
    await audit(account.id, account.primary_role, "mall.ad.update", "mall_ad", ad_id, after={"name": result["name"]})
    return ok(result)


@router.delete("/content/ads/{ad_id}")
async def admin_delete_ad(ad_id: str, account: Account = Depends(require_permission("mall:content.manage"))):
    result = await content.delete_ad(ad_id)
    await audit(account.id, account.primary_role, "mall.ad.delete", "mall_ad", ad_id, after=result)
    return ok(result)
