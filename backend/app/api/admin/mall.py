"""管理端商城路由：商品与规格维护、订单履约与售后、库存调整、交易看板、凭证对账。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import select

from app.bootstrap.models import Account, Product
from app.modules.mall import (
    after_sale,
    bargain,
    catalog,
    content,
    distribution,
    files,
    fulfillment,
    hot,
    live,
    luckdraw,
    marketing,
    member,
    messaging,
    notify,
    ops,
    pickup,
    points,
    printing,
    promotion,
    recharge,
    refund,
    remind,
    review,
    seckill,
    service,
    sms,
    statistics,
    team,
    wallet,
    wechat,
    withdraw,
)
from app.modules.mall import settings as mall_settings
from app.modules.mall import sign as sign_service
from app.modules.mall.models import MallBrand, MallFreightTemplate, MallSupplier, ProductSku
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
            freight_template_id = str(payload.get("freight_template_id") or "").strip()
            if freight_template_id and await db.get(MallFreightTemplate, freight_template_id) is None:
                raise DomainError("MALL_FREIGHT_TEMPLATE_NOT_FOUND", "运费模板不存在", 422)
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
                freight_template_id=freight_template_id,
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
            if "freight_template_id" in payload:
                freight_template_id = str(payload.get("freight_template_id") or "").strip()
                if freight_template_id and await db.get(MallFreightTemplate, freight_template_id) is None:
                    raise DomainError("MALL_FREIGHT_TEMPLATE_NOT_FOUND", "运费模板不存在", 422)
                product.freight_template_id = freight_template_id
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
    order_type: str = "",
    order_source: str = "",
    account_id: str = "",
    keyword: str = "",
    start_date: str = "",
    end_date: str = "",
    shipping_status: str = "",
    include_deleted: bool = False,
    account: Account = Depends(require_permission("mall:order.read.all")),
):
    """订单列表：支持类型/来源/状态/时间/用户模糊筛选与软删查看。"""
    return ok(await service.list_orders(
        "", status=status, page=page, page_size=page_size, admin_view=True,
        order_type=order_type, order_source=order_source, filter_account_id=account_id,
        keyword=keyword, start_date=start_date, end_date=end_date,
        shipping_status=shipping_status, include_deleted=include_deleted,
    ))


@router.get("/orders/export")
async def export_orders(
    status: str = "",
    order_type: str = "",
    order_source: str = "",
    account_id: str = "",
    keyword: str = "",
    start_date: str = "",
    end_date: str = "",
    include_deleted: bool = False,
    account: Account = Depends(require_permission("mall:order.manage")),
):
    """导出订单 CSV（权限 + 审计；行数上限由 mall.trading.order_export_limit 控制）。"""
    filters = {
        "status": status, "order_type": order_type, "order_source": order_source,
        "filter_account_id": account_id, "keyword": keyword, "start_date": start_date,
        "end_date": end_date, "include_deleted": include_deleted,
    }
    text = await ops.export_orders(filters)
    await audit(account.id, account.primary_role, "mall.order.export", "mall_order", "", after={"filters": filters})
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=mall-orders.csv"})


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
    logistics_no = str(payload.get("logistics_no") or payload.get("tracking_no") or "")
    company_code = str(payload.get("company_code") or "")
    tracking_no = str(payload.get("tracking_no") or logistics_no)
    result = await service.ship_order(
        order_id, logistics_no, company_code=company_code, tracking_no=tracking_no,
        actor_id=account.id, actor_role=account.primary_role,
    )
    await audit(account.id, account.primary_role, "mall.order.ship", "mall_order", order_id, after={"company_code": company_code, "logistics_no": tracking_no, "idempotent": result.get("idempotent", False)})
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
    source = str(payload.get("source") or "system")
    if source not in {"system", "activity"}:
        source = "system"
    result = await promotion.grant_coupon(
        coupon_id,
        account_ids=account_ids,
        source=source,
        granted_by=account.id,
    )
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
    result = await refund.review_request(request_id, action, str(payload.get("note") or ""), actor_id=account.id, actor_role=account.primary_role)
    await audit(account.id, account.primary_role, f"mall.refund.{action}", "mall_refund_request", request_id, after={"status": result["status"]})
    return ok(result)


@router.post("/refund-requests/{request_id}/receipt")
async def admin_refund_receipt(request_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.read.all"))):
    """退货退款确认收货并执行退款。"""
    result = await refund.confirm_receipt(request_id, str(payload.get("note") or ""), actor_id=account.id, actor_role=account.primary_role)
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


# ---------- 阶段 3：营销增长玩法 ----------


@router.get("/coupons")
async def admin_list_coupons(account: Account = Depends(require_permission("mall:coupon.manage"))):
    return ok({"items": await promotion.list_coupons_admin()})


@router.get("/coupons/grants")
async def admin_coupon_grants(
    coupon_id: str = "",
    account_id: str = "",
    source: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:coupon.manage")),
):
    return ok(
        await promotion.list_user_coupons_admin(
            coupon_id=coupon_id,
            account_id=account_id,
            source=source,
            status=status,
            page=page,
            page_size=page_size,
        )
    )


@router.post("/seckill/items/batch-status")
async def admin_batch_seckill_status(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:seckill.manage")),
):
    result = await seckill.batch_update_items(
        [str(x) for x in payload.get("ids") or []], str(payload.get("status") or "")
    )
    await audit(account.id, account.primary_role, "mall.seckill.items.batch_status", "mall_seckill_item", "", after=result)
    return ok(result)


@router.get("/seckill/items/{item_id}")
async def admin_seckill_item_detail(
    item_id: str, account: Account = Depends(require_permission("mall:seckill.manage"))
):
    return ok(await seckill.get_item(item_id))


@router.get("/team/activities")
async def admin_team_activities(account: Account = Depends(require_permission("mall:team.manage"))):
    return ok(await team.list_activities(admin=True))


@router.post("/team/activities")
async def admin_create_team_activity(
    payload: dict[str, Any], account: Account = Depends(require_permission("mall:team.manage"))
):
    result = await team.save_activity(payload)
    await audit(account.id, account.primary_role, "mall.team.activity.create", "mall_team_activity", result["id"], after=result)
    return ok(result)


@router.patch("/team/activities/{activity_id}")
async def admin_update_team_activity(
    activity_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:team.manage")),
):
    result = await team.save_activity(payload, activity_id=activity_id)
    await audit(account.id, account.primary_role, "mall.team.activity.update", "mall_team_activity", activity_id, after=result)
    return ok(result)


@router.delete("/team/activities/{activity_id}")
async def admin_delete_team_activity(
    activity_id: str, account: Account = Depends(require_permission("mall:team.manage"))
):
    result = await team.delete_activity(activity_id)
    await audit(account.id, account.primary_role, "mall.team.activity.delete", "mall_team_activity", activity_id, after=result)
    return ok(result)


@router.get("/team/founds")
async def admin_team_founds(
    activity_id: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:team.manage")),
):
    return ok(await team.list_founds_admin(activity_id=activity_id, status=status, page=page, page_size=page_size))


@router.get("/team/founds/{found_id}")
async def admin_team_found_detail(
    found_id: str, account: Account = Depends(require_permission("mall:team.manage"))
):
    return ok(await team.get_found(found_id))


@router.post("/team/founds/{found_id}/close")
async def admin_close_team_found(
    found_id: str,
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("mall:team.manage")),
):
    result = await team.close_found(found_id, note=str((payload or {}).get("note") or "后台关闭拼团"))
    await audit(account.id, account.primary_role, "mall.team.found.close", "mall_team_found", found_id, after=result)
    return ok(result)


@router.get("/bargain/activities")
async def admin_bargain_activities(account: Account = Depends(require_permission("mall:bargain.manage"))):
    return ok(await bargain.list_bargains(admin=True))


@router.post("/bargain/activities")
async def admin_create_bargain(
    payload: dict[str, Any], account: Account = Depends(require_permission("mall:bargain.manage"))
):
    result = await bargain.save_bargain(payload)
    await audit(account.id, account.primary_role, "mall.bargain.create", "mall_bargain", result["id"], after=result)
    return ok(result)


@router.patch("/bargain/activities/{bargain_id}")
async def admin_update_bargain(
    bargain_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:bargain.manage")),
):
    result = await bargain.save_bargain(payload, bargain_id=bargain_id)
    await audit(account.id, account.primary_role, "mall.bargain.update", "mall_bargain", bargain_id, after=result)
    return ok(result)


@router.delete("/bargain/activities/{bargain_id}")
async def admin_delete_bargain(
    bargain_id: str, account: Account = Depends(require_permission("mall:bargain.manage"))
):
    result = await bargain.delete_bargain(bargain_id)
    await audit(account.id, account.primary_role, "mall.bargain.delete", "mall_bargain", bargain_id, after=result)
    return ok(result)


@router.get("/bargain/launches")
async def admin_bargain_launches(
    bargain_id: str = "",
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:bargain.manage")),
):
    return ok(await bargain.list_launches_admin(bargain_id=bargain_id, status=status, page=page, page_size=page_size))


@router.get("/bargain/launches/{launch_id}/knives")
async def admin_bargain_knives(
    launch_id: str, account: Account = Depends(require_permission("mall:bargain.manage"))
):
    return ok(await bargain.list_knives_admin(launch_id))


@router.get("/sign/rules")
async def admin_sign_rules(account: Account = Depends(require_permission("mall:sign.manage"))):
    return ok({"items": await sign_service.list_rules(admin=True)})


@router.post("/sign/rules")
async def admin_create_sign_rule(
    payload: dict[str, Any], account: Account = Depends(require_permission("mall:sign.manage"))
):
    result = await sign_service.save_rule(payload)
    await audit(account.id, account.primary_role, "mall.sign.rule.create", "mall_sign_rule", result["id"], after=result)
    return ok(result)


@router.patch("/sign/rules/{rule_id}")
async def admin_update_sign_rule(
    rule_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:sign.manage")),
):
    result = await sign_service.save_rule(payload, rule_id=rule_id)
    await audit(account.id, account.primary_role, "mall.sign.rule.update", "mall_sign_rule", rule_id, after=result)
    return ok(result)


@router.delete("/sign/rules/{rule_id}")
async def admin_delete_sign_rule(
    rule_id: str, account: Account = Depends(require_permission("mall:sign.manage"))
):
    result = await sign_service.delete_rule(rule_id)
    await audit(account.id, account.primary_role, "mall.sign.rule.delete", "mall_sign_rule", rule_id, after=result)
    return ok(result)


@router.get("/sign/records")
async def admin_sign_records(
    account_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:sign.manage")),
):
    return ok(await sign_service.list_records_admin(account_id=account_id, page=page, page_size=page_size))


@router.get("/luckdraw/prizes")
async def admin_luckdraw_prizes(account: Account = Depends(require_permission("mall:luckdraw.manage"))):
    return ok({"items": await luckdraw.list_prizes(admin=True)})


@router.post("/luckdraw/prizes")
async def admin_create_luckdraw_prize(
    payload: dict[str, Any], account: Account = Depends(require_permission("mall:luckdraw.manage"))
):
    result = await luckdraw.save_prize(payload)
    await audit(account.id, account.primary_role, "mall.luckdraw.prize.create", "mall_luckdraw_prize", result["id"], after=result)
    return ok(result)


@router.patch("/luckdraw/prizes/{prize_id}")
async def admin_update_luckdraw_prize(
    prize_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:luckdraw.manage")),
):
    result = await luckdraw.save_prize(payload, prize_id=prize_id)
    await audit(account.id, account.primary_role, "mall.luckdraw.prize.update", "mall_luckdraw_prize", prize_id, after=result)
    return ok(result)


@router.delete("/luckdraw/prizes/{prize_id}")
async def admin_delete_luckdraw_prize(
    prize_id: str, account: Account = Depends(require_permission("mall:luckdraw.manage"))
):
    result = await luckdraw.delete_prize(prize_id)
    await audit(account.id, account.primary_role, "mall.luckdraw.prize.delete", "mall_luckdraw_prize", prize_id, after=result)
    return ok(result)


@router.get("/luckdraw/records")
async def admin_luckdraw_records(
    account_id: str = "",
    prize_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:luckdraw.manage")),
):
    return ok(await luckdraw.list_records_admin(account_id=account_id, prize_id=prize_id, page=page, page_size=page_size))


@router.get("/luckdraw/config")
async def admin_luckdraw_config(account: Account = Depends(require_permission("mall:luckdraw.manage"))):
    return ok(await luckdraw.get_config())


@router.put("/luckdraw/config")
async def admin_save_luckdraw_config(
    payload: dict[str, Any], account: Account = Depends(require_permission("mall:luckdraw.manage"))
):
    result = await luckdraw.save_config(payload)
    await audit(account.id, account.primary_role, "mall.luckdraw.config", "system_config", luckdraw.CONFIG_KEY, after=result)
    return ok(result)


@router.get("/marketing/config")
async def admin_marketing_config(account: Account = Depends(require_permission("mall:marketing.config"))):
    return ok(await marketing.get_config())


@router.put("/marketing/config")
async def admin_save_marketing_config(
    payload: dict[str, Any], account: Account = Depends(require_permission("mall:marketing.config"))
):
    before = await marketing.get_config()
    result = await marketing.save_config(payload)
    await audit(
        account.id,
        account.primary_role,
        "mall.marketing.config",
        "system_config",
        marketing.CONFIG_KEY,
        before=before,
        after=result,
    )
    return ok(result)


# ---------- 阶段 4：分销与提现 ----------


@router.get("/distribution/settings")
async def admin_distribution_settings(
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    return ok(await distribution.get_config())


@router.put("/distribution/settings")
async def admin_save_distribution_settings(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    before = await distribution.get_config()
    result = await distribution.save_config(payload)
    await audit(
        account.id, account.primary_role, "mall.distribution.settings", "system_config",
        distribution.CONFIG_KEY, before=before, after=result,
    )
    return ok(result)


@router.get("/distribution/applications")
async def admin_distribution_applications(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    return ok(await distribution.list_applications(status=status, page=page, page_size=page_size))


@router.post("/distribution/applications/{application_id}/review")
async def admin_review_distribution_application(
    application_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    action = str(payload.get("action") or "")
    result = await distribution.review_application(
        application_id, action, reviewer_id=account.id, note=str(payload.get("note") or "")
    )
    await audit(
        account.id, account.primary_role, f"mall.distribution.apply.{action}",
        "mall_distribution_apply", application_id, after=result,
    )
    return ok(result)


@router.get("/distribution/members")
async def admin_distribution_members(
    is_distribution: bool | None = None,
    frozen: bool | None = None,
    keyword: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    return ok(
        await distribution.list_members(
            is_distribution=is_distribution, frozen=frozen, keyword=keyword, page=page, page_size=page_size
        )
    )


@router.post("/distribution/members/{member_id}/freeze")
async def admin_freeze_distribution_member(
    member_id: str,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.set_frozen(member_id, True)
    await audit(
        account.id, account.primary_role, "mall.distribution.member.freeze",
        "mall_distribution_member", member_id, after={"is_frozen": True},
    )
    return ok(result)


@router.post("/distribution/members/{member_id}/unfreeze")
async def admin_unfreeze_distribution_member(
    member_id: str,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.set_frozen(member_id, False)
    await audit(
        account.id, account.primary_role, "mall.distribution.member.unfreeze",
        "mall_distribution_member", member_id, after={"is_frozen": False},
    )
    return ok(result)


@router.patch("/distribution/members/{member_id}")
async def admin_update_distribution_member(
    member_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.set_member_level(member_id, str(payload.get("level_id") or ""))
    await audit(
        account.id, account.primary_role, "mall.distribution.member.level",
        "mall_distribution_member", member_id, after={"level_id": result.get("level_id", "")},
    )
    return ok(result)


@router.get("/distribution/levels")
async def admin_distribution_levels(
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    return ok({"items": await distribution.list_levels(admin=True)})


@router.post("/distribution/levels")
async def admin_create_distribution_level(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.save_level(payload)
    await audit(
        account.id, account.primary_role, "mall.distribution.level.create",
        "mall_distribution_level", result["id"], after=result,
    )
    return ok(result)


@router.patch("/distribution/levels/{level_id}")
async def admin_update_distribution_level(
    level_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.save_level(payload, level_id=level_id)
    await audit(
        account.id, account.primary_role, "mall.distribution.level.update",
        "mall_distribution_level", level_id, after=result,
    )
    return ok(result)


@router.delete("/distribution/levels/{level_id}")
async def admin_delete_distribution_level(
    level_id: str,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.delete_level(level_id)
    await audit(
        account.id, account.primary_role, "mall.distribution.level.delete",
        "mall_distribution_level", level_id, after=result,
    )
    return ok(result)


@router.get("/distribution/goods")
async def admin_distribution_goods(
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    return ok(await distribution.list_goods(admin=True))


@router.post("/distribution/goods")
async def admin_save_distribution_goods(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.upsert_goods(payload)
    await audit(
        account.id, account.primary_role, "mall.distribution.goods.save",
        "mall_distribution_goods", result["id"], after=result,
    )
    return ok(result)


@router.delete("/distribution/goods/{goods_id}")
async def admin_delete_distribution_goods(
    goods_id: str,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.delete_goods(goods_id)
    await audit(
        account.id, account.primary_role, "mall.distribution.goods.delete",
        "mall_distribution_goods", goods_id, after=result,
    )
    return ok(result)


@router.get("/distribution/commissions")
async def admin_distribution_commissions(
    account_id: str = "",
    status: str = "",
    order_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    return ok(
        await distribution.list_commissions(
            account_id=account_id, status=status, order_id=order_id, page=page, page_size=page_size
        )
    )


@router.get("/distribution/commissions/export")
async def admin_export_distribution_commissions(
    account_id: str = "",
    status: str = "",
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    csv_text = await distribution.export_commissions_csv(account_id=account_id, status=status)
    return PlainTextResponse(csv_text, media_type="text/csv")


@router.post("/distribution/commissions/settle")
async def admin_settle_distribution_commissions(
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.settle_pending()
    await audit(
        account.id, account.primary_role, "mall.distribution.commissions.settle",
        "mall_distribution_order_goods", "", after=result,
    )
    return ok(result)


@router.post("/distribution/orders/{order_id}/generate")
async def admin_generate_distribution_commissions(
    order_id: str,
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.generate_for_order(order_id)
    await audit(
        account.id, account.primary_role, "mall.distribution.order.generate",
        "order", order_id, after=result,
    )
    return ok(result)


@router.post("/distribution/rebuild-relations")
async def admin_rebuild_distribution_relations(
    account: Account = Depends(require_permission("mall:distribution.manage")),
):
    result = await distribution.rebuild_relations(operator_id=account.id)
    await audit(
        account.id, account.primary_role, "mall.distribution.relations.rebuild",
        "mall_distribution_relation", "", after=result,
    )
    return ok(result)


@router.get("/withdrawals/export")
async def admin_export_withdrawals(
    status: str = "",
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    csv_text = await withdraw.export_csv(status=status)
    return PlainTextResponse(csv_text, media_type="text/csv")


@router.get("/withdrawals/{request_id}")
async def admin_withdrawal_detail(
    request_id: str,
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    return ok(await withdraw.get_request("", request_id, admin_view=True))


@router.post("/withdrawals/{request_id}/process")
async def admin_process_withdrawal(
    request_id: str,
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    result = await withdraw.start_processing(
        request_id, operator_id=account.id, note=str((payload or {}).get("note") or "")
    )
    await audit(
        account.id, account.primary_role, "mall.withdraw.process",
        "mall_withdraw_request", request_id, after={"status": result["status"]},
    )
    return ok(result)


@router.post("/withdrawals/{request_id}/fail")
async def admin_fail_withdrawal(
    request_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    result = await withdraw.fail(
        request_id, operator_id=account.id, reason=str(payload.get("reason") or "")
    )
    await audit(
        account.id, account.primary_role, "mall.withdraw.fail",
        "mall_withdraw_request", request_id, after={"status": result["status"]},
    )
    return ok(result)


@router.post("/withdrawals/{request_id}/retry")
async def admin_retry_withdrawal(
    request_id: str,
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("mall:withdraw.manage")),
):
    result = await withdraw.retry(
        request_id, operator_id=account.id, note=str((payload or {}).get("note") or "")
    )
    await audit(
        account.id, account.primary_role, "mall.withdraw.retry",
        "mall_withdraw_request", request_id, after={"status": result["status"]},
    )
    return ok(result)


# ============================================================================
# 阶段 5 管理端：运费模板、快递/发货单、订单日志/备注/软删/改快递
# ============================================================================


@router.get("/freight-templates")
async def admin_freight_templates(account: Account = Depends(require_permission("mall:freight.manage"))):
    return ok({"items": await fulfillment.list_freight_templates()})


@router.post("/freight-templates")
async def admin_create_freight_template(payload: dict[str, Any], account: Account = Depends(require_permission("mall:freight.manage"))):
    result = await fulfillment.save_freight_template(payload)
    await audit(account.id, account.primary_role, "mall.freight.create", "mall_freight_template", result["id"], after=result)
    return ok(result)


@router.patch("/freight-templates/{template_id}")
async def admin_update_freight_template(template_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:freight.manage"))):
    result = await fulfillment.save_freight_template(payload, template_id)
    await audit(account.id, account.primary_role, "mall.freight.update", "mall_freight_template", template_id, after=result)
    return ok(result)


@router.delete("/freight-templates/{template_id}")
async def admin_delete_freight_template(template_id: str, account: Account = Depends(require_permission("mall:freight.manage"))):
    result = await fulfillment.delete_freight_template(template_id)
    await audit(account.id, account.primary_role, "mall.freight.delete", "mall_freight_template", template_id, after=result)
    return ok(result)


@router.get("/express-companies")
async def admin_express_companies(account: Account = Depends(require_permission("mall:delivery.manage"))):
    return ok({"items": await fulfillment.list_express_companies(admin=True)})


@router.post("/express-companies")
async def admin_create_express_company(payload: dict[str, Any], account: Account = Depends(require_permission("mall:delivery.manage"))):
    result = await fulfillment.save_express_company(payload)
    await audit(account.id, account.primary_role, "mall.express.create", "mall_express_company", result["id"], after=result)
    return ok(result)


@router.patch("/express-companies/{company_id}")
async def admin_update_express_company(company_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:delivery.manage"))):
    result = await fulfillment.save_express_company(payload, company_id)
    await audit(account.id, account.primary_role, "mall.express.update", "mall_express_company", company_id, after=result)
    return ok(result)


@router.delete("/express-companies/{company_id}")
async def admin_delete_express_company(company_id: str, account: Account = Depends(require_permission("mall:delivery.manage"))):
    result = await fulfillment.delete_express_company(company_id)
    await audit(account.id, account.primary_role, "mall.express.delete", "mall_express_company", company_id, after=result)
    return ok(result)


@router.get("/deliveries")
async def admin_deliveries(order_id: str = "", company_code: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:delivery.manage"))):
    return ok(await fulfillment.list_deliveries(order_id=order_id, company_code=company_code, page=page, page_size=page_size))


@router.get("/orders/{order_id}/logs")
async def admin_order_logs(order_id: str, account: Account = Depends(require_permission("mall:order.read.all"))):
    await service.get_order_detail(order_id, admin_view=True)
    return ok({"items": await fulfillment.list_order_logs(order_id)})


@router.post("/orders/{order_id}/notes")
async def admin_order_note(order_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.manage"))):
    result = await fulfillment.add_admin_note(order_id, str(payload.get("note") or ""), account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.order.note", "mall_order", order_id, after={"admin_remark": result["admin_remark"]})
    return ok(result)


@router.post("/orders/{order_id}/change-delivery")
async def admin_change_delivery(order_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.fulfill"))):
    result = await fulfillment.change_delivery(order_id, payload, account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.order.change_delivery", "mall_order", order_id, after={"company_code": payload.get("company_code"), "tracking_no": payload.get("tracking_no") or payload.get("logistics_no")})
    return ok(result)


@router.delete("/orders/{order_id}")
async def admin_delete_order(order_id: str, account: Account = Depends(require_permission("mall:order.manage"))):
    result = await fulfillment.soft_delete_order(order_id, account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.order.delete", "mall_order", order_id, after=result)
    return ok(result)


@router.post("/orders/{order_id}/restore")
async def admin_restore_order(order_id: str, account: Account = Depends(require_permission("mall:order.manage"))):
    result = await fulfillment.restore_order(order_id, account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.order.restore", "mall_order", order_id, after=result)
    return ok(result)


# ============================================================================
# 阶段 5 管理端：自提门店、核销员与核销
# ============================================================================


@router.get("/selffetch/shops")
async def admin_selffetch_shops(account: Account = Depends(require_permission("mall:selffetch.manage"))):
    return ok({"items": await pickup.list_shops(admin=True)})


@router.post("/selffetch/shops")
async def admin_create_shop(payload: dict[str, Any], account: Account = Depends(require_permission("mall:selffetch.manage"))):
    result = await pickup.save_shop(payload)
    await audit(account.id, account.primary_role, "mall.selffetch.shop.create", "mall_selffetch_shop", result["id"], after=result)
    return ok(result)


@router.patch("/selffetch/shops/{shop_id}")
async def admin_update_shop(shop_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:selffetch.manage"))):
    result = await pickup.save_shop(payload, shop_id)
    await audit(account.id, account.primary_role, "mall.selffetch.shop.update", "mall_selffetch_shop", shop_id, after=result)
    return ok(result)


@router.delete("/selffetch/shops/{shop_id}")
async def admin_delete_shop(shop_id: str, account: Account = Depends(require_permission("mall:selffetch.manage"))):
    result = await pickup.delete_shop(shop_id)
    await audit(account.id, account.primary_role, "mall.selffetch.shop.delete", "mall_selffetch_shop", shop_id, after=result)
    return ok(result)


@router.get("/selffetch/verifiers")
async def admin_verifiers(shop_id: str = "", account: Account = Depends(require_permission("mall:selffetch.manage"))):
    return ok({"items": await pickup.list_verifiers(shop_id=shop_id)})


@router.post("/selffetch/verifiers")
async def admin_create_verifier(payload: dict[str, Any], account: Account = Depends(require_permission("mall:selffetch.manage"))):
    result = await pickup.save_verifier(payload)
    await audit(account.id, account.primary_role, "mall.selffetch.verifier.create", "mall_selffetch_verifier", result["id"], after=result)
    return ok(result)


@router.patch("/selffetch/verifiers/{verifier_id}")
async def admin_update_verifier(verifier_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:selffetch.manage"))):
    result = await pickup.save_verifier(payload, verifier_id)
    await audit(account.id, account.primary_role, "mall.selffetch.verifier.update", "mall_selffetch_verifier", verifier_id, after=result)
    return ok(result)


@router.delete("/selffetch/verifiers/{verifier_id}")
async def admin_delete_verifier(verifier_id: str, account: Account = Depends(require_permission("mall:selffetch.manage"))):
    result = await pickup.delete_verifier(verifier_id)
    await audit(account.id, account.primary_role, "mall.selffetch.verifier.delete", "mall_selffetch_verifier", verifier_id, after=result)
    return ok(result)


@router.get("/selffetch/verifiable-orders")
async def admin_verifiable_orders(shop_id: str = "", account: Account = Depends(require_permission("mall:selffetch.verify"))):
    actor_role = "admin" if account.primary_role == "admin" else account.primary_role
    return ok(await pickup.verifiable_orders(account.id, actor_role=actor_role, shop_id=shop_id))


@router.post("/selffetch/verify")
async def admin_verify_order(payload: dict[str, Any], account: Account = Depends(require_permission("mall:selffetch.verify"))):
    actor_role = "admin" if account.primary_role == "admin" else account.primary_role
    result = await pickup.verify_order(
        str(payload.get("code") or ""), order_id=str(payload.get("order_id") or ""),
        verifier_account_id=account.id, actor_role=actor_role, note=str(payload.get("note") or ""),
    )
    await audit(account.id, account.primary_role, "mall.selffetch.verify", "mall_order", result["order"]["id"], after={"idempotent": result.get("idempotent", False), "shop_id": result["order"].get("selffetch_shop_id")})
    return ok(result)


@router.get("/verifications")
async def admin_verifications(shop_id: str = "", order_id: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:selffetch.verify"))):
    return ok(await pickup.list_verifications(shop_id=shop_id, order_id=order_id, page=page, page_size=page_size))


# ============================================================================
# 阶段 5 管理端：售后增强、退款流水
# ============================================================================


@router.get("/refund-orders")
async def admin_refund_orders(status: str = "", order_id: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:after-sale.manage"))):
    return ok(await after_sale.list_refund_orders(status=status, order_id=order_id, page=page, page_size=page_size))


@router.get("/refund-orders/export")
async def admin_export_refund_orders(account: Account = Depends(require_permission("mall:after-sale.manage"))):
    data = await after_sale.list_refund_orders(page=1, page_size=100)
    import csv as _csv
    import io as _io

    buffer = _io.StringIO()
    writer = _csv.writer(buffer)
    writer.writerow(["退款单号", "售后单ID", "订单ID", "金额", "渠道", "状态", "失败原因", "渠道退款号", "尝试次数", "创建时间"])
    for row in data["items"]:
        writer.writerow([row.get("refund_no", ""), row.get("request_id", ""), row.get("order_id", ""), row.get("amount", 0), row.get("channel", ""), row.get("status", ""), row.get("failure_reason", ""), row.get("channel_refund_no", ""), row.get("attempts", 0), row.get("created_at", "")])
    await audit(account.id, account.primary_role, "mall.refund_orders.export", "mall_refund_order", "", after={"count": data["total"]})
    return PlainTextResponse("\ufeff" + buffer.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=mall-refund-orders.csv"})


@router.post("/refund-orders/{refund_order_id}/fail")
async def admin_fail_refund_order(refund_order_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:after-sale.manage"))):
    result = await after_sale.fail_refund_order(refund_order_id, str(payload.get("reason") or "渠道退款失败"), account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.refund_order.fail", "mall_refund_order", refund_order_id, after=result)
    return ok(result)


@router.post("/refund-orders/{refund_order_id}/retry")
async def admin_retry_refund_order(refund_order_id: str, account: Account = Depends(require_permission("mall:after-sale.manage"))):
    result = await after_sale.retry_refund_order(refund_order_id, account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.refund_order.retry", "mall_refund_order", refund_order_id, after={"status": result.get("status")})
    return ok(result)


@router.get("/refund-requests/{request_id}")
async def admin_refund_detail(request_id: str, account: Account = Depends(require_permission("mall:after-sale.manage"))):
    return ok(await after_sale.get_request_detail(request_id, admin=True))


@router.get("/refund-requests/{request_id}/logs")
async def admin_refund_logs(request_id: str, account: Account = Depends(require_permission("mall:after-sale.manage"))):
    return ok({"items": await after_sale.list_logs(request_id)})


@router.post("/refund-requests/{request_id}/reject-receipt")
async def admin_reject_refund_receipt(request_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:after-sale.manage"))):
    result = await after_sale.reject_receipt(request_id, str(payload.get("note") or ""), account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.refund.reject_receipt", "mall_refund_request", request_id, after={"status": result["status"]})
    return ok(result)


# ============================================================================
# 阶段 5 管理端：电子面单与云打印
# ============================================================================


@router.get("/face-sheet/senders")
async def admin_face_sheet_senders(account: Account = Depends(require_permission("mall:print.manage"))):
    return ok({"items": await printing.list_senders()})


@router.post("/face-sheet/senders")
async def admin_create_sender(payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.save_sender(payload)
    await audit(account.id, account.primary_role, "mall.face_sheet.sender.create", "mall_face_sheet_sender", result["id"], after=result)
    return ok(result)


@router.patch("/face-sheet/senders/{sender_id}")
async def admin_update_sender(sender_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.save_sender(payload, sender_id)
    await audit(account.id, account.primary_role, "mall.face_sheet.sender.update", "mall_face_sheet_sender", sender_id, after=result)
    return ok(result)


@router.delete("/face-sheet/senders/{sender_id}")
async def admin_delete_sender(sender_id: str, account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.delete_sender(sender_id)
    await audit(account.id, account.primary_role, "mall.face_sheet.sender.delete", "mall_face_sheet_sender", sender_id, after=result)
    return ok(result)


@router.get("/face-sheet/templates")
async def admin_face_sheet_templates(account: Account = Depends(require_permission("mall:print.manage"))):
    return ok({"items": await printing.list_templates()})


@router.post("/face-sheet/templates")
async def admin_create_template(payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.save_template(payload)
    await audit(account.id, account.primary_role, "mall.face_sheet.template.create", "mall_face_sheet_template", result["id"], after=result)
    return ok(result)


@router.patch("/face-sheet/templates/{template_id}")
async def admin_update_template(template_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.save_template(payload, template_id)
    await audit(account.id, account.primary_role, "mall.face_sheet.template.update", "mall_face_sheet_template", template_id, after=result)
    return ok(result)


@router.delete("/face-sheet/templates/{template_id}")
async def admin_delete_template(template_id: str, account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.delete_template(template_id)
    await audit(account.id, account.primary_role, "mall.face_sheet.template.delete", "mall_face_sheet_template", template_id, after=result)
    return ok(result)


@router.post("/face-sheet/generate")
async def admin_generate_face_sheet(payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.generate_face_sheet(str(payload.get("order_id") or ""), sender_id=str(payload.get("sender_id") or ""), request_id=str(payload.get("request_id") or ""), operator_id=account.id)
    await audit(account.id, account.primary_role, "mall.face_sheet.generate", "mall_order", str(payload.get("order_id") or ""), after={"mock": result.get("mock"), "provider": result.get("provider")})
    return ok(result)


@router.get("/printers")
async def admin_printers(account: Account = Depends(require_permission("mall:print.manage"))):
    return ok({"items": await printing.list_printers()})


@router.post("/printers")
async def admin_create_printer(payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.save_printer(payload)
    await audit(account.id, account.primary_role, "mall.printer.create", "mall_printer", result["id"], after=result)
    return ok(result)


@router.patch("/printers/{printer_id}")
async def admin_update_printer(printer_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.save_printer(payload, printer_id)
    await audit(account.id, account.primary_role, "mall.printer.update", "mall_printer", printer_id, after=result)
    return ok(result)


@router.delete("/printers/{printer_id}")
async def admin_delete_printer(printer_id: str, account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.delete_printer(printer_id)
    await audit(account.id, account.primary_role, "mall.printer.delete", "mall_printer", printer_id, after=result)
    return ok(result)


@router.post("/printers/{printer_id}/print")
async def admin_print_order(printer_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.print_order(printer_id, str(payload.get("order_id") or ""), request_id=str(payload.get("request_id") or ""), operator_id=account.id)
    await audit(account.id, account.primary_role, "mall.print.order", "mall_order", str(payload.get("order_id") or ""), after={"printer_id": printer_id, "idempotent": result.get("idempotent", False)})
    return ok(result)


@router.post("/printers/{printer_id}/batch-print")
async def admin_batch_print(printer_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:print.manage"))):
    order_ids = [str(x) for x in (payload.get("order_ids") or []) if str(x).strip()]
    result = await printing.batch_print(printer_id, order_ids, request_id=str(payload.get("request_id") or ""), operator_id=account.id)
    await audit(account.id, account.primary_role, "mall.print.batch", "mall_printer", printer_id, after={"total": result["total"], "failed": result["failed"]})
    return ok(result)


@router.post("/printers/{printer_id}/test")
async def admin_test_printer(printer_id: str, payload: dict[str, Any] | None = None, account: Account = Depends(require_permission("mall:print.manage"))):
    result = await printing.test_print(printer_id, str((payload or {}).get("content") or ""), account.id)
    await audit(account.id, account.primary_role, "mall.printer.test", "mall_printer", printer_id, after={"status": result["log"]["status"]})
    return ok(result)


@router.get("/print-logs")
async def admin_print_logs(order_id: str = "", printer_id: str = "", status: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:print.manage"))):
    return ok(await printing.list_print_logs(order_id=order_id, printer_id=printer_id, status=status, page=page, page_size=page_size))


# ============================================================================
# 阶段 6 管理端：配置体系、短信、存储、微信/消息、统计/任务/日志/导出
# ============================================================================


@router.get("/settings/groups")
async def admin_setting_groups(account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok({"items": [{"key": g.key, "label": g.label, "description": g.description, "fields": len(g.fields)} for g in mall_settings.CONFIG_GROUPS.values()]})


@router.get("/settings/{group}")
async def admin_get_settings(group: str, account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok(await mall_settings.get_group_settings(group))


@router.put("/settings/{group}")
async def admin_save_settings(group: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:settings.manage"))):
    values = payload.get("values") if isinstance(payload.get("values"), dict) else {k: v for k, v in payload.items() if k != "values"}
    result = await mall_settings.save_group_settings(group, values, actor_id=account.id, actor_role=account.primary_role)
    return ok(result)


@router.get("/sms/config")
async def admin_sms_config(account: Account = Depends(require_permission("mall:sms.manage"))):
    return ok(await sms.admin_config())


@router.put("/sms/config")
async def admin_save_sms_config(payload: dict[str, Any], account: Account = Depends(require_permission("mall:sms.manage"))):
    values = payload.get("values") if isinstance(payload.get("values"), dict) else {k: v for k, v in payload.items() if k != "values"}
    # 兼容直接传 sms.* 完整键或短键
    normalized = {k if k.startswith("sms.") else f"sms.{k}": v for k, v in values.items()}
    return ok(await mall_settings.save_group_settings("sms", normalized, actor_id=account.id, actor_role=account.primary_role))


@router.post("/sms/test-send")
async def admin_sms_test_send(payload: dict[str, Any], account: Account = Depends(require_permission("mall:sms.manage"))):
    mobile = str(payload.get("mobile") or "").strip()
    result = await sms.test_send(account.id, mobile)
    await audit(account.id, account.primary_role, "mall.sms.test_send", "mall_sms_log", result.get("log_id", ""), after={"provider": result.get("provider")})
    return ok(result)


@router.get("/sms/logs")
async def admin_sms_logs(mobile: str = "", status: str = "", scene: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:sms.manage"))):
    return ok(await sms.list_logs(mobile=mobile, status=status, scene=scene, page=page, page_size=page_size))


@router.get("/storage/config")
async def admin_storage_config(account: Account = Depends(require_permission("mall:storage.manage"))):
    return ok(await mall_settings.get_group_settings("storage"))


@router.put("/storage/config")
async def admin_save_storage_config(payload: dict[str, Any], account: Account = Depends(require_permission("mall:storage.manage"))):
    values = payload.get("values") if isinstance(payload.get("values"), dict) else {k: v for k, v in payload.items() if k != "values"}
    normalized = {k if k.startswith("storage.") else f"storage.{k}": v for k, v in values.items()}
    return ok(await mall_settings.save_group_settings("storage", normalized, actor_id=account.id, actor_role=account.primary_role))


@router.get("/wechat/status")
async def admin_wechat_status(account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok(await wechat.status())


@router.get("/wechat/config")
async def admin_wechat_config(account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok(await mall_settings.get_group_settings("wechat"))


@router.put("/wechat/config")
async def admin_save_wechat_config(payload: dict[str, Any], account: Account = Depends(require_permission("mall:settings.manage"))):
    values = payload.get("values") if isinstance(payload.get("values"), dict) else {k: v for k, v in payload.items() if k != "values"}
    return ok(await mall_settings.save_group_settings("wechat", values, actor_id=account.id, actor_role=account.primary_role))


@router.get("/message-templates")
async def admin_message_templates(account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok({"items": await messaging.list_templates()})


@router.post("/message-templates")
async def admin_save_message_template(payload: dict[str, Any], account: Account = Depends(require_permission("mall:settings.manage"))):
    result = await messaging.save_template(payload)
    await audit(account.id, account.primary_role, "mall.message_template.save", "mall_message_template", result["id"], after={"scene": result["scene"], "channels": result["channels"]})
    return ok(result)


@router.patch("/message-templates/{template_id}")
async def admin_update_message_template(template_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:settings.manage"))):
    result = await messaging.save_template(payload, template_id)
    await audit(account.id, account.primary_role, "mall.message_template.update", "mall_message_template", template_id, after={"scene": result["scene"], "channels": result["channels"]})
    return ok(result)


@router.delete("/message-templates/{template_id}")
async def admin_delete_message_template(template_id: str, account: Account = Depends(require_permission("mall:settings.manage"))):
    result = await messaging.delete_template(template_id)
    await audit(account.id, account.primary_role, "mall.message_template.delete", "mall_message_template", template_id, after=result)
    return ok(result)


@router.get("/notify-logs")
async def admin_notify_logs(scene: str = "", channel: str = "", status: str = "", account_id: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok(await messaging.list_logs(scene=scene, channel=channel, status=status, account_id=account_id, page=page, page_size=page_size))


@router.post("/notify-logs/test")
async def admin_notify_test(payload: dict[str, Any], account: Account = Depends(require_permission("mall:settings.manage"))):
    import uuid as _uuid

    scene = str(payload.get("scene") or "order_shipped")
    target_account = str(payload.get("account_id") or account.id)
    channels = payload.get("channels") if isinstance(payload.get("channels"), list) else None
    results = await messaging.send_scene_message(
        scene, target_account, payload.get("params") if isinstance(payload.get("params"), dict) else {},
        idempotency_key=f"admin-notify-test:{_uuid.uuid4().hex}", channels=channels,
    )
    await audit(account.id, account.primary_role, "mall.notify.test", "mall_notify_log", target_account, after={"scene": scene, "channels": channels})
    return ok({"items": results})


@router.get("/stats/overview")
async def admin_stats_overview(days: int = 30, account: Account = Depends(require_permission("mall:stats.read"))):
    return ok(await statistics.overview(days))


@router.get("/logs")
async def admin_mall_logs(action: str = "", actor_id: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:settings.manage"))):
    return ok(await ops.list_mall_logs(action=action, actor_id=actor_id, page=page, page_size=page_size))


@router.get("/logs/export")
async def admin_export_mall_logs(action: str = "", account: Account = Depends(require_permission("mall:settings.manage"))):
    text = await ops.export_mall_logs(action=action)
    await audit(account.id, account.primary_role, "mall.logs.export", "audit_log", "", after={"action": action})
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=mall-audit-logs.csv"})


@router.get("/cron/jobs")
async def admin_cron_jobs(account: Account = Depends(require_permission("mall:cron.manage"))):
    return ok(await ops.list_jobs())


@router.put("/cron/jobs/{key}")
async def admin_save_cron_job(key: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:cron.manage"))):
    result = await ops.save_job(key, payload)
    await audit(account.id, account.primary_role, "mall.cron.save", "mall_cron_job", key, after={"enabled": result["enabled"], "cron": result["cron"]})
    return ok(result)


@router.post("/cron/jobs/{key}/run")
async def admin_run_cron_job(key: str, account: Account = Depends(require_permission("mall:cron.manage"))):
    result = await ops.run_job(key, account.id, account.primary_role)
    await audit(account.id, account.primary_role, "mall.cron.run", "mall_cron_job", key, after={"duration_ms": result.get("duration_ms")})
    return ok(result)


@router.post("/cache/clear")
async def admin_clear_cache(payload: dict[str, Any], account: Account = Depends(require_permission("mall:cron.manage"))):
    result = await ops.clear_cache(str(payload.get("namespace") or ""))
    await audit(account.id, account.primary_role, "mall.cache.clear", "cache", result["namespace"], after={"deleted": result["deleted"], "truncated": result["truncated"]})
    return ok(result)


@router.get("/exports/orders")
async def admin_export_orders_alias(status: str = "", order_type: str = "", keyword: str = "", account: Account = Depends(require_permission("mall:order.manage"))):
    text = await ops.export_orders({"status": status, "order_type": order_type, "keyword": keyword})
    await audit(account.id, account.primary_role, "mall.order.export", "mall_order", "", after={"status": status, "order_type": order_type})
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=mall-orders.csv"})


@router.get("/exports/members")
async def admin_export_members(keyword: str = "", account: Account = Depends(require_permission("mall:member.manage"))):
    text = await ops.export_members(keyword)
    await audit(account.id, account.primary_role, "mall.member.export", "account", "", after={"keyword": keyword})
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=mall-members.csv"})


@router.get("/exports/products")
async def admin_export_products(account: Account = Depends(require_permission("mall:product.manage"))):
    text = await ops.export_products()
    await audit(account.id, account.primary_role, "mall.product.export", "product", "", after={})
    return PlainTextResponse(text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=mall-products.csv"})
