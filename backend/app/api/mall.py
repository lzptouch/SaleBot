"""用户端商城路由：目录浏览、购物车、下单、支付、订单管理与余额。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Request, UploadFile
from fastapi.responses import PlainTextResponse

from app.bootstrap.models import Account
from app.modules.mall import (
    after_sale,
    bargain,
    catalog,
    checkout,
    content,
    distribution,
    favorite,
    files,
    live,
    logistics,
    luckdraw,
    marketing,
    member,
    pickup,
    points,
    promotion,
    recharge,
    refund,
    review,
    seckill,
    service,
    sms,
    stock_hold,
    team,
    wallet,
    wechat,
    withdraw,
)
from app.modules.mall import settings as mall_settings
from app.modules.mall import sign as sign_service
from app.modules.mall.payments import PAY_METHODS, get_channel
from app.platform.identity.auth import require_permission
from app.shared.config import settings
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/mall", tags=["商城"])


@router.get("/search")
async def search_products(
    keyword: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    if keyword.strip():
        await content.record_search_history(account.id, keyword)
        await content.record_hot_search(keyword)
    return ok(
        await catalog.list_products(
            q=keyword, page=page, page_size=page_size, sort="sales"
        )
    )


@router.get("/search/history")
async def search_history(
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok({"items": await content.list_search_history(account.id)})


@router.delete("/search/history")
async def clear_search_history(
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await content.clear_search_history(account.id))


@router.get("/products")
async def list_products(
    q: str = "",
    category: str = "",
    category_id: str = "",
    brand_id: str = "",
    is_new: bool | None = None,
    is_best: bool | None = None,
    is_like: bool | None = None,
    tag: str = "",
    price_min: float | None = None,
    price_max: float | None = None,
    delivery_type: str = "",
    sort: str = "default",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    if q.strip():
        await content.record_hot_search(q)
        await content.record_search_history(account.id, q)
    return ok(
        await catalog.list_products(
            q=q,
            category=category,
            category_id=category_id,
            brand_id=brand_id,
            is_new=is_new,
            is_best=is_best,
            is_like=is_like,
            tag=tag,
            price_min=price_min,
            price_max=price_max,
            delivery_type=delivery_type,
            sort=sort,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/products/best")
async def best_products(
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await catalog.list_products(is_best=True, sort="sales", page=page, page_size=page_size))


@router.get("/products/host")
async def host_products(
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await catalog.list_products(is_like=True, sort="sales", page=page, page_size=page_size))


@router.get("/products/{product_id}")
async def product_detail(
    product_id: str,
    view_token: str = "",
    account: Account = Depends(require_permission("mall:product.read")),
):
    """商品详情。

    `view_token` 是浏览量幂等令牌：同一 token 只计一次浏览，
    前端开发模式的 StrictMode 会把请求跑两遍，没有去重浏览量会翻倍。
    """
    data = await catalog.product_detail(product_id, view_token=view_token)
    # 收藏状态与足迹是用户维度增强：失败不影响详情主链路
    try:
        favorited = await favorite.favorited_set(account.id, [product_id])
        data["favorited"] = product_id in favorited
        await favorite.record_browse(account.id, product_id)
    except Exception:  # noqa: BLE001
        data.setdefault("favorited", False)
    return ok(data)


@router.get("/products/{product_id}/share")
async def product_share(
    product_id: str,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await catalog.share_product(product_id))


@router.get("/categories")
async def categories(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await catalog.list_categories()})


@router.get("/categories/tree")
async def categories_tree(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await promotion.category_tree()})


@router.get("/banners")
async def banners(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await promotion.list_banners(), "interval_seconds": settings.mall_banner_interval_seconds})


@router.get("/recommends")
async def recommends(pool: str = "featured", account: Account = Depends(require_permission("mall:product.read"))):
    return ok(await promotion.list_recommends(pool=pool))


@router.get("/brands")
async def brands(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await content.list_brands()})


@router.get("/suppliers")
async def suppliers(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await content.list_suppliers()})


@router.get("/articles")
async def articles(
    category: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(
        await content.list_articles(category=category, page=page, page_size=page_size)
    )


@router.get("/articles/{article_id}")
async def article_detail(
    article_id: str, account: Account = Depends(require_permission("mall:product.read"))
):
    return ok(await content.get_article(article_id))


@router.get("/policies/{policy_type}")
async def policy_detail(
    policy_type: str, account: Account = Depends(require_permission("mall:product.read"))
):
    return ok(await content.get_policy(policy_type))


@router.get("/activity-areas")
async def activity_areas(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await content.list_activity_areas(only_active=True)})


@router.get("/hot-searches")
async def hot_searches(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await content.list_hot_searches()})


@router.get("/ads")
async def ads(
    position: str = "",
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok({"items": await content.list_ads(position)})


@router.get("/ad-positions")
async def ad_positions(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await content.list_ad_positions()})


@router.get("/content/home")
async def content_home(account: Account = Depends(require_permission("mall:product.read"))):
    """首页装修聚合：装修模块、生效活动专区、热搜与最新文章。"""
    article_page = await content.list_articles(page=1, page_size=5)
    return ok(
        {
            "decorations": await content.list_decorations(scene="home"),
            "activity_areas": await content.list_activity_areas(only_active=True),
            "hot_searches": await content.list_hot_searches(),
            "articles": article_page["items"],
        }
    )


@router.get("/live/rooms")
async def live_rooms(account: Account = Depends(require_permission("mall:product.read"))):
    return ok({"items": await live.list_rooms()})


@router.get("/live/rooms/{room_id}")
async def live_room_detail(
    room_id: str, account: Account = Depends(require_permission("mall:product.read"))
):
    return ok(await live.get_room(room_id))


@router.get("/coupons")
async def available_coupons(account: Account = Depends(require_permission("mall:coupon.read"))):
    return ok({"items": await promotion.list_available_coupons(account.id)})


@router.get("/coupons/mine")
async def my_coupons(status: str = "", account: Account = Depends(require_permission("mall:coupon.read"))):
    return ok({"items": await promotion.list_my_coupons(account.id, status=status)})


@router.post("/coupons/{coupon_id}/claim")
async def claim_coupon(coupon_id: str, account: Account = Depends(require_permission("mall:coupon.claim"))):
    return ok(await promotion.claim_coupon(account.id, coupon_id))


@router.post("/checkout/preview")
async def checkout_preview(payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.create"))):
    raw_items = payload.get("items") or []
    return ok(
        await checkout.preview_checkout(
            account.id,
            raw_items,
            user_coupon_id=str(payload.get("user_coupon_id") or "").strip(),
            points_to_use=int(payload.get("points_to_use") or 0),
            address_id=str(payload.get("address_id") or "").strip(),
            receiver_address=str(payload.get("receiver_address") or "").strip(),
            delivery_type=str(payload.get("delivery_type") or "").strip(),
            selffetch_shop_id=str(payload.get("selffetch_shop_id") or "").strip(),
        )
    )


@router.get("/addresses")
async def list_addresses(account: Account = Depends(require_permission("mall:address.read"))):
    return ok({"items": await promotion.list_addresses(account.id)})


@router.post("/addresses")
async def create_address(payload: dict[str, Any], account: Account = Depends(require_permission("mall:address.write"))):
    return ok(await promotion.save_address(account.id, payload))


@router.patch("/addresses/{address_id}")
async def update_address(address_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:address.write"))):
    return ok(await promotion.save_address(account.id, payload, address_id=address_id))


@router.delete("/addresses/{address_id}")
async def delete_address(address_id: str, account: Account = Depends(require_permission("mall:address.write"))):
    return ok(await promotion.delete_address(account.id, address_id))


@router.get("/cart")
async def get_cart(account: Account = Depends(require_permission("mall:cart.write"))):
    return ok(await service.list_cart(account.id))


@router.post("/cart/select-all")
async def select_all_cart(payload: dict[str, Any], account: Account = Depends(require_permission("mall:cart.write"))):
    return ok(await service.set_cart_selected_all(account.id, bool(payload.get("selected", True))))


@router.delete("/cart/invalid")
async def clear_invalid_cart(account: Account = Depends(require_permission("mall:cart.write"))):
    return ok(await service.remove_invalid_cart_items(account.id))


@router.post("/cart")
async def add_cart(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:cart.write")),
):
    sku_id = str(payload.get("sku_id") or "").strip()
    if not sku_id:
        raise DomainError("VALIDATION_ERROR", "缺少商品规格 sku_id", 422)
    return ok(await service.add_to_cart(account.id, sku_id, int(payload.get("quantity", 1))))


@router.patch("/cart/{item_id}")
async def update_cart(
    item_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:cart.write")),
):
    return ok(await service.update_cart_item(account.id, item_id, payload))


@router.delete("/cart/{item_id}")
async def delete_cart(item_id: str, account: Account = Depends(require_permission("mall:cart.write"))):
    return ok(await service.remove_cart_item(account.id, item_id))


@router.post("/orders")
async def create_order(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.create")),
):
    raw_items = payload.get("items") or []
    result = await checkout.create_order(
        account.id,
        raw_items,
        request_id=str(payload.get("request_id") or "").strip(),
        receiver_name=str(payload.get("receiver_name") or "").strip(),
        receiver_phone=str(payload.get("receiver_phone") or "").strip(),
        receiver_address=str(payload.get("receiver_address") or "").strip(),
        remark=str(payload.get("remark") or ""),
        user_coupon_id=str(payload.get("user_coupon_id") or "").strip(),
        address_id=str(payload.get("address_id") or "").strip(),
        points_to_use=int(payload.get("points_to_use") or 0),
        order_source=str(payload.get("order_source") or payload.get("source") or "h5").strip(),
        delivery_type=str(payload.get("delivery_type") or "").strip(),
        selffetch_shop_id=str(payload.get("selffetch_shop_id") or "").strip(),
    )
    sku_ids = [str(item.get("sku_id") or "") for item in (payload.get("items") or [])]
    if sku_ids:
        await checkout.clear_cart_after_order(account.id, [s for s in sku_ids if s])
    return ok(result)


@router.get("/orders")
async def list_orders(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:order.read.own")),
):
    return ok(await service.list_orders(account.id, status=status, page=page, page_size=page_size))


@router.get("/orders/{order_id}")
async def order_detail(order_id: str, account: Account = Depends(require_permission("mall:order.read.own"))):
    return ok(await service.get_order_detail(order_id, account.id))


@router.post("/orders/{order_id}/pay")
async def pay_order(
    order_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.pay")),
):
    method = str(payload.get("method") or "").strip()
    if method not in PAY_METHODS:
        raise DomainError("VALIDATION_ERROR", f"不支持的支付方式：{method}", 422)
    if method == "wechat_pay":
        raise DomainError("MALL_WECHAT_PAY_CHANNEL_REQUIRED", "微信小程序支付请使用小程序支付接口", 409)
    return ok(
        await checkout.pay_order(
            account.id,
            order_id,
            method=method,
            request_id=str(payload.get("request_id") or "").strip(),
        )
    )


@router.post("/orders/{order_id}/cancel")
async def cancel_order(
    order_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.cancel")),
):
    reason = str(payload.get("reason") or "用户取消")
    return ok(await checkout.cancel_order(account.id, order_id, reason))


@router.post("/orders/{order_id}/confirm")
async def confirm_order(
    order_id: str,
    account: Account = Depends(require_permission("mall:order.confirm")),
):
    return ok(await service.confirm_order(order_id, account.id))


@router.post("/orders/{order_id}/reviews")
async def create_review(
    order_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:review.write")),
):
    """对已完成订单的明细创建评价（一条明细一条，重复评价 409）。"""
    return ok(await review.create_review(account.id, order_id, payload))


@router.post("/review-images/upload")
async def upload_review_image(
    file: UploadFile = File(...),
    account: Account = Depends(require_permission("mall:review.write")),
):
    """用户评价图片上传：仅接受图片后缀，复用通用文件白名单与签名 URL。"""
    filename = file.filename or ""
    suffix = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""
    if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif"}:
        raise DomainError("VALIDATION_ERROR", "仅支持 PNG / JPEG / WebP / GIF 图片", 422)
    data = await file.read()
    return ok(
        await files.save_upload(
            data,
            filename=filename,
            content_type=file.content_type or "",
            uploader_id=account.id,
        )
    )


@router.get("/products/{product_id}/reviews")
async def product_reviews(
    product_id: str,
    page: int = 1,
    page_size: int = 10,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await review.list_product_reviews(product_id, page=page, page_size=page_size))


@router.post("/reviews/{review_id}/helpful")
async def review_helpful(
    review_id: str,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await review.mark_helpful(review_id))


@router.post("/products/{product_id}/favorite")
async def add_favorite(
    product_id: str,
    account: Account = Depends(require_permission("mall:favorite.write")),
):
    return ok(await favorite.add_favorite(account.id, product_id))


@router.delete("/products/{product_id}/favorite")
async def remove_favorite(
    product_id: str,
    account: Account = Depends(require_permission("mall:favorite.write")),
):
    return ok(await favorite.remove_favorite(account.id, product_id))


@router.get("/favorites")
async def list_favorites(
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await favorite.list_favorites(account.id, page=page, page_size=page_size))


@router.get("/browse-history")
async def browse_history(
    limit: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await favorite.browse_history(account.id, limit=limit))


@router.get("/seckill/sessions")
async def seckill_sessions(account: Account = Depends(require_permission("mall:product.read"))):
    """进行中与 24 小时内即将开始的秒杀场次（含商品快照）。"""
    return ok(await seckill.list_sessions())


@router.post("/seckill/orders")
async def create_seckill_order(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.create")),
):
    """秒杀下单：扣活动库存，不支持优惠券叠加。"""
    return ok(
        await seckill.create_seckill_order(
            account.id,
            item_id=str(payload.get("item_id") or ""),
            quantity=int(payload.get("quantity", 1) or 1),
            address_id=str(payload.get("address_id") or ""),
            request_id=str(payload.get("request_id") or ""),
            user_coupon_id=str(payload.get("user_coupon_id") or ""),
        )
    )


@router.get("/orders/{order_id}/logistics")
async def order_logistics(order_id: str, account: Account = Depends(require_permission("mall:order.read.own"))):
    """物流轨迹：mock 确定性轨迹，配置快递 100 后走实时查询（失败自动降级 mock）。"""
    return ok(await logistics.track_order(order_id, account.id))


@router.post("/orders/{order_id}/refund-requests")
async def create_refund_request(order_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:refund.write"))):
    """发起售后：仅退款 / 退货退款（按订单明细行，金额不超可退余额）。"""
    return ok(await refund.create_request(account.id, order_id, payload))


@router.get("/refund-requests")
async def my_refund_requests(order_id: str = "", account: Account = Depends(require_permission("mall:order.read.own"))):
    return ok(await refund.my_requests(account.id, order_id=order_id))


@router.post("/refund-requests/{request_id}/cancel")
async def cancel_refund_request(request_id: str, account: Account = Depends(require_permission("mall:refund.write"))):
    return ok(await refund.cancel_request(account.id, request_id))


@router.get("/points")
async def my_points(account: Account = Depends(require_permission("mall:product.read"))):
    return ok(await points.get_account(account.id))


@router.get("/points/flows")
async def my_point_flows(page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("mall:product.read"))):
    return ok(await points.list_flows(account.id, page=page, page_size=page_size))


@router.post("/stock-hold")
async def create_stock_hold(payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.create"))):
    """结算页库存预占（体验层，15 分钟 TTL；Redis 不可用静默降级）。"""
    sku_id = str(payload.get("sku_id") or "")
    token = str(payload.get("token") or "")[:64]
    quantity = max(1, min(99, int(payload.get("quantity", 1) or 1)))
    await stock_hold.hold(sku_id, token or f"anon-{account.id}", quantity)
    held = await stock_hold.held_quantity(sku_id)
    return ok({"sku_id": sku_id, "held": held})


@router.get("/balance")
async def get_balance(account: Account = Depends(require_permission("mall:balance.read"))):
    return ok(await checkout.get_balance(account.id))


@router.post("/balance/recharge")
async def recharge_balance(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:balance.recharge")),
):
    if settings.env == "prod":
        raise DomainError("FORBIDDEN", "生产环境不允许演示充值", 403)
    return ok(await checkout.recharge_balance(account.id, payload.get("amount", 0)))


@router.get("/member/profile")
async def member_profile(account: Account = Depends(require_permission("mall:member.read"))):
    return ok(await member.get_profile(account.id))


@router.get("/member/levels")
async def member_levels(account: Account = Depends(require_permission("mall:member.read"))):
    return ok({"items": await member.get_levels()})


@router.post("/member/pay-password")
async def set_pay_password(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:member.write")),
):
    return ok(
        await member.set_pay_password(
            account.id,
            str(payload.get("password") or ""),
            str(payload.get("current_password") or ""),
        )
    )


@router.post("/member/pay-password/verify")
async def verify_pay_password(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:member.write")),
):
    await member.verify_pay_password(account.id, str(payload.get("password") or ""))
    return ok({"verified": True})


@router.get("/wallet/logs")
async def wallet_logs(
    asset_type: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:balance.read")),
):
    return ok(
        await wallet.list_logs(
            account.id, asset_type=asset_type, page=page, page_size=page_size
        )
    )


@router.get("/pay-methods")
async def pay_methods(
    scene: str = "order",
    account: Account = Depends(require_permission("mall:product.read")),
):
    if scene not in {"order", "recharge"}:
        raise DomainError("VALIDATION_ERROR", "scene 只能是 order / recharge", 422)
    items = await mall_settings.get_pay_methods(scene=scene, enabled_only=True)
    if settings.env == "prod":
        items = [item for item in items if item.get("code") not in {"mock", "wechat", "alipay"}]
    return ok({"items": [item for item in items if item.get("code") != "wechat_pay"]})


@router.get("/recharge/templates")
async def recharge_templates(account: Account = Depends(require_permission("mall:balance.read"))):
    return ok({"items": await recharge.list_templates()})


@router.post("/recharge/orders")
async def create_recharge_order(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:balance.recharge")),
):
    return ok(
        await recharge.create_order(
            account.id,
            str(payload.get("template_id") or ""),
            str(payload.get("request_id") or "").strip(),
        )
    )


@router.get("/recharge/orders")
async def my_recharge_orders(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:balance.read")),
):
    return ok(
        await recharge.list_orders(
            account.id, status=status, page=page, page_size=page_size
        )
    )


@router.post("/recharge/orders/{recharge_id}/pay")
async def pay_recharge_order(
    recharge_id: str,
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:balance.recharge")),
):
    return ok(
        await recharge.pay_order(
            account.id, recharge_id, str(payload.get("method") or "").strip()
        )
    )


@router.post("/recharge/orders/{recharge_id}/cancel")
async def cancel_recharge_order(
    recharge_id: str,
    account: Account = Depends(require_permission("mall:balance.recharge")),
):
    return ok(await recharge.cancel_order(account.id, recharge_id))


@router.get("/withdrawals")
async def my_withdrawals(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:withdraw.write")),
):
    return ok(
        await withdraw.list_requests(
            account.id, status=status, page=page, page_size=page_size
        )
    )


@router.post("/withdrawals")
async def apply_withdrawal(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:withdraw.write")),
):
    return ok(
        await withdraw.apply(
            account.id,
            payload.get("amount", 0),
            pay_password=str(payload.get("pay_password") or ""),
            channel=str(payload.get("channel") or "manual"),
            account_info=str(payload.get("account_info") or ""),
            request_id=str(payload.get("request_id") or "").strip(),
            withdraw_account_id=str(payload.get("withdraw_account_id") or "").strip(),
        )
    )


@router.post("/withdrawals/{request_id}/cancel")
async def cancel_withdrawal(
    request_id: str,
    account: Account = Depends(require_permission("mall:withdraw.write")),
):
    return ok(await withdraw.cancel(account.id, request_id))


@router.post("/payments/callback")
async def payment_callback(payload: dict[str, Any]):
    """支付网关异步回调（免登录，验签准入）：pending 流水验签后推进订单支付。

    签名：HMAC-SHA256(method|order_no|txn_id|amount, MALL_GATEWAY_SECRET)。
    """
    method = str(payload.get("method") or "")
    channel = get_channel(method)
    if not channel.verify_callback(payload, str(payload.get("sign") or "")):
        raise DomainError("MALL_PAYMENT_SIGN_INVALID", "回调验签失败", 403)
    order_no = str(payload.get("order_no") or "")
    if order_no.startswith("RC"):
        result = await recharge.settle_payment(
            order_no,
            method,
            str(payload.get("txn_id") or ""),
            amount=payload.get("amount"),
        )
    else:
        result = await checkout.settle_gateway_callback(
            order_no,
            method,
            str(payload.get("txn_id") or ""),
            amount=payload.get("amount"),
        )
    return ok(result)


# ---------- 阶段 3：营销增长玩法 ----------


@router.get("/order-coupons")
async def order_coupons(
    total: float | None = None,
    account: Account = Depends(require_permission("mall:coupon.read")),
):
    """下单可用券：默认返回未使用券；传 total 时按门槛/适用范围做一次可用性预筛。"""
    items = await promotion.list_my_coupons(account.id, status="unused")
    if total is not None:
        for item in items:
            coupon = item.get("coupon") or {}
            item["applicable"] = float(total) >= float(coupon.get("threshold_amount") or 0)
    return ok({"items": items})


@router.get("/activity-areas/{area_id}")
async def activity_area_detail(
    area_id: str,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(await content.get_activity_area(area_id))


@router.get("/team/activities")
async def team_activities(account: Account = Depends(require_permission("mall:team.read"))):
    return ok(await team.list_activities())


@router.get("/team/activities/{activity_id}")
async def team_activity_detail(
    activity_id: str, account: Account = Depends(require_permission("mall:team.read"))
):
    return ok(await team.get_activity(activity_id))


@router.post("/team/orders")
async def create_team_order(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:team.join")),
):
    return ok(await team.create_team_order(account.id, payload))


@router.get("/team/found/{found_id}")
async def team_found_detail(found_id: str, account: Account = Depends(require_permission("mall:team.read"))):
    return ok(await team.get_found(found_id))


@router.get("/team/my")
async def my_team_founds(
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:team.read")),
):
    return ok(await team.my_founds(account.id, page=page, page_size=page_size))


@router.get("/bargain/activities")
async def bargain_activities(account: Account = Depends(require_permission("mall:bargain.read"))):
    return ok(await bargain.list_bargains())


@router.get("/bargain/activities/{bargain_id}")
async def bargain_activity_detail(
    bargain_id: str, account: Account = Depends(require_permission("mall:bargain.read"))
):
    return ok(await bargain.get_bargain(bargain_id))


@router.post("/bargain/sponsor")
async def sponsor_bargain(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:bargain.write")),
):
    return ok(
        await bargain.sponsor(
            account.id,
            str(payload.get("activity_id") or payload.get("bargain_id") or "").strip(),
            request_id=str(payload.get("request_id") or "").strip(),
        )
    )


@router.post("/bargain/launch/{launch_id}/knife")
async def knife_bargain_launch(
    launch_id: str,
    account: Account = Depends(require_permission("mall:bargain.write")),
):
    return ok(await bargain.knife(launch_id, account.id))


@router.get("/bargain/launch/{launch_id}")
async def bargain_launch_detail(
    launch_id: str, account: Account = Depends(require_permission("mall:bargain.read"))
):
    return ok(await bargain.get_launch(launch_id))


@router.post("/bargain/launch/{launch_id}/close")
async def close_bargain_launch(
    launch_id: str, account: Account = Depends(require_permission("mall:bargain.write"))
):
    return ok(await bargain.close_launch(account.id, launch_id))


@router.get("/bargain/my")
async def my_bargain_launches(
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:bargain.read")),
):
    return ok(await bargain.my_launches(account.id, page=page, page_size=page_size))


@router.post("/bargain/orders")
async def create_bargain_order(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:order.create")),
):
    return ok(
        await bargain.create_bargain_order(
            account.id,
            launch_id=str(payload.get("launch_id") or "").strip(),
            address_id=str(payload.get("address_id") or "").strip(),
            request_id=str(payload.get("request_id") or "").strip(),
        )
    )


@router.post("/sign")
async def sign_in(account: Account = Depends(require_permission("mall:sign.write"))):
    return ok(await sign_service.sign(account.id))


@router.get("/sign/calendar")
async def sign_calendar(
    month: str = "",
    account: Account = Depends(require_permission("mall:sign.read")),
):
    return ok(await sign_service.calendar(account.id, month=month))


@router.get("/sign/rules")
async def sign_rules(account: Account = Depends(require_permission("mall:sign.read"))):
    return ok({"items": await sign_service.list_rules()})


@router.get("/luckdraw/prizes")
async def luckdraw_prizes(account: Account = Depends(require_permission("mall:luckdraw.read"))):
    return ok({"items": await luckdraw.list_prizes(), "config": await luckdraw.get_config()})


@router.get("/luckdraw/config")
async def luckdraw_config(account: Account = Depends(require_permission("mall:luckdraw.read"))):
    return ok(await luckdraw.get_config())


@router.post("/luckdraw/draw")
async def luckdraw_draw(
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("mall:luckdraw.use")),
):
    request_id = str((payload or {}).get("request_id") or "").strip()
    return ok(await luckdraw.draw(account.id, request_id=request_id))


@router.get("/luckdraw/records")
async def luckdraw_records(
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:luckdraw.read")),
):
    return ok(await luckdraw.list_records(account.id, page=page, page_size=page_size))


@router.get("/luckdraw/winners")
async def luckdraw_winners(
    limit: int = 20,
    account: Account = Depends(require_permission("mall:luckdraw.read")),
):
    return ok(await luckdraw.winners(limit=limit))


@router.get("/marketing/config")
async def marketing_config(account: Account = Depends(require_permission("mall:marketing.read"))):
    return ok(await marketing.public_reward_overview(account.id))


@router.get("/marketing/mine")
async def marketing_mine(account: Account = Depends(require_permission("mall:marketing.read"))):
    return ok(await marketing.mine_invite(account.id))


@router.post("/marketing/invite")
async def bind_marketing_invite(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:marketing.read")),
):
    return ok(await marketing.bind_invite(account.id, str(payload.get("inviter_id") or "").strip()))


# ---------- 阶段 4：分销与提现 ----------


@router.get("/distribution/status")
async def distribution_status(account: Account = Depends(require_permission("mall:distribution.read"))):
    return ok(await distribution.my_status(account.id))


@router.get("/distribution/overview")
async def distribution_overview(account: Account = Depends(require_permission("mall:distribution.read"))):
    return ok(await distribution.overview(account.id))


@router.post("/distribution/apply")
async def distribution_apply(
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("mall:distribution.write")),
):
    return ok(await distribution.apply(account.id, note=str((payload or {}).get("note") or "")))


@router.post("/distribution/bind")
async def distribution_bind(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:distribution.write")),
):
    return ok(
        await distribution.bind_invite(
            account.id,
            invite_code=str(payload.get("invite_code") or "").strip(),
            inviter_id=str(payload.get("inviter_id") or "").strip(),
        )
    )


@router.get("/distribution/code")
async def distribution_code(account: Account = Depends(require_permission("mall:distribution.read"))):
    return ok(await distribution.poster(account.id))


@router.get("/distribution/levels")
async def distribution_levels(account: Account = Depends(require_permission("mall:distribution.read"))):
    return ok({"items": await distribution.list_levels()})


@router.get("/distribution/goods")
async def distribution_goods(account: Account = Depends(require_permission("mall:distribution.read"))):
    return ok(await distribution.list_goods())


@router.get("/distribution/team")
async def distribution_team(
    depth: int = 0,
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:distribution.read")),
):
    return ok(await distribution.team(account.id, depth=depth, page=page, page_size=page_size))


@router.get("/distribution/orders")
async def distribution_orders(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:distribution.read")),
):
    return ok(
        await distribution.list_commissions(
            account_id=account.id, status=status, page=page, page_size=page_size
        )
    )


@router.get("/distribution/commissions")
async def distribution_commissions(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:distribution.read")),
):
    return ok(
        await distribution.list_commissions(
            account_id=account.id, status=status, page=page, page_size=page_size
        )
    )


@router.get("/distribution/month-bill")
async def distribution_month_bill(
    account: Account = Depends(require_permission("mall:distribution.read")),
):
    return ok(await distribution.month_bill(account.id))


@router.get("/distribution/month-bill/{month}")
async def distribution_month_bill_detail(
    month: str,
    account: Account = Depends(require_permission("mall:distribution.read")),
):
    return ok(await distribution.month_bill(account.id, month=month))


@router.get("/distribution/poster")
async def distribution_poster(account: Account = Depends(require_permission("mall:distribution.read"))):
    return ok(await distribution.poster(account.id))


@router.get("/withdraw/config")
async def withdraw_config(account: Account = Depends(require_permission("mall:withdraw.read"))):
    return ok(await withdraw.get_config())


@router.get("/withdraw/accounts")
async def withdraw_accounts(account: Account = Depends(require_permission("mall:withdraw.read"))):
    return ok({"items": await withdraw.list_accounts(account.id)})


@router.post("/withdraw/accounts")
async def save_withdraw_account(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:withdraw.write")),
):
    return ok(await withdraw.save_account(account.id, payload))


@router.delete("/withdraw/accounts/{account_row_id}")
async def delete_withdraw_account(
    account_row_id: str,
    account: Account = Depends(require_permission("mall:withdraw.write")),
):
    return ok(await withdraw.delete_account(account.id, account_row_id))


@router.post("/withdraw/apply")
async def apply_withdraw_alias(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("mall:withdraw.write")),
):
    return ok(
        await withdraw.apply(
            account.id,
            payload.get("amount", 0),
            pay_password=str(payload.get("pay_password") or ""),
            channel=str(payload.get("channel") or "manual"),
            account_info=str(payload.get("account_info") or ""),
            request_id=str(payload.get("request_id") or "").strip(),
            withdraw_account_id=str(payload.get("withdraw_account_id") or "").strip(),
        )
    )


@router.get("/withdraw/records")
async def withdraw_records_alias(
    status: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:withdraw.read")),
):
    return ok(
        await withdraw.list_requests(
            account.id, status=status, page=page, page_size=page_size
        )
    )


@router.get("/withdrawals/{request_id}")
async def withdraw_request_detail(
    request_id: str,
    account: Account = Depends(require_permission("mall:withdraw.read")),
):
    return ok(await withdraw.get_request(account.id, request_id))


# ============================================================================
# 阶段 5/6 用户端：站点配置、自提、售后增强、短信与微信绑定
# ============================================================================


@router.get("/site-config")
async def site_config(account: Account = Depends(require_permission("mall:product.read"))):
    """站点/客服/地图/功能开关（用户端展示，不含任何密钥）。"""
    return ok(await mall_settings.get_public_settings())


@router.get("/selffetch/shops")
async def selffetch_shops(account: Account = Depends(require_permission("mall:selffetch.read"))):
    enabled = await mall_settings.feature_enabled("selffetch")
    return ok({"enabled": enabled, "items": await pickup.list_shops() if enabled else []})


@router.get("/selffetch/orders/{order_id}/code")
async def selffetch_order_code(order_id: str, account: Account = Depends(require_permission("mall:selffetch.read"))):
    """自提码：仅订单归属用户可见，已核销/过期/取消时不返回明文码。"""
    return ok(await pickup.user_order_code(order_id, account.id))


@router.get("/refund-requests/{request_id}")
async def my_refund_detail(request_id: str, account: Account = Depends(require_permission("mall:refund.write"))):
    return ok(await after_sale.get_request_detail(request_id, account_id=account.id))


@router.post("/refund-requests/{request_id}/return-logistics")
async def submit_return_logistics(request_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:refund.write"))):
    return ok(await after_sale.submit_return_logistics(account.id, request_id, payload))


@router.post("/refund-requests/{request_id}/reapply")
async def reapply_refund(request_id: str, account: Account = Depends(require_permission("mall:refund.write"))):
    return ok(await after_sale.reapply_request(account.id, request_id))


@router.post("/sms/send")
async def send_sms_code(payload: dict[str, Any], request: Request, account: Account = Depends(require_permission("mall:sms.send"))):
    """发送验证码：手机号默认取账号绑定手机；按手机号冷却与每日上限限流。"""
    purpose = str(payload.get("purpose") or "bind").strip()
    mobile = str(payload.get("mobile") or account.phone or "").strip()
    ip = request.client.host if request.client else ""
    return ok(await sms.send_code(account.id, purpose, mobile, ip=ip))


@router.get("/wechat/mini/binding")
async def my_wechat_binding(account: Account = Depends(require_permission("mall:wechat.bind"))):
    return ok({"binding": await wechat.mini_binding(account.id), "status": await wechat.status()})


@router.post("/wechat/mini/bind")
async def bind_wechat_mini(payload: dict[str, Any], account: Account = Depends(require_permission("mall:wechat.bind"))):
    return ok(await wechat.bind_mini(account.id, str(payload.get("code") or "")))


@router.delete("/wechat/mini/bind")
async def unbind_wechat_mini(account: Account = Depends(require_permission("mall:wechat.bind"))):
    return ok(await wechat.unbind_mini(account.id))


@router.get("/wechat/oa/callback")
async def oa_callback_verify(signature: str = "", timestamp: str = "", nonce: str = "", echostr: str = ""):
    """公众号服务器配置校验（公开端点，验签失败返回 403）。"""
    cfg = await mall_settings.get_group_settings("wechat")
    token = str(cfg["values"].get("wechat.token") or "")
    if not token and not cfg["values"].get("wechat.mock"):
        raise DomainError("WECHAT_OA_NOT_CONFIGURED", "公众号 Token 未配置", 503)
    if token and wechat.oa_signature(token, timestamp, nonce) != signature:
        raise DomainError("WECHAT_OA_SIGNATURE_INVALID", "公众号回调签名校验失败", 403)
    return PlainTextResponse(echostr or "")


@router.post("/wechat/oa/callback")
async def oa_callback_message(request: Request, signature: str = "", timestamp: str = "", nonce: str = ""):
    """公众号消息回调：关键词自动回复（明文模式）。"""
    body = (await request.body()).decode("utf-8", "replace")
    result = await wechat.oa_handle(body, signature=signature, timestamp=timestamp, nonce=nonce)
    return PlainTextResponse(result.get("xml") or "")
