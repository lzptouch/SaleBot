"""用户端商城路由：目录浏览、购物车、下单、支付、订单管理与余额。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.bootstrap.models import Account
from app.modules.mall import (
    catalog,
    checkout,
    favorite,
    logistics,
    points,
    promotion,
    refund,
    review,
    seckill,
    service,
    stock_hold,
)
from app.modules.mall.payments import PAY_METHODS, get_channel
from app.platform.identity.auth import require_permission
from app.shared.config import settings
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/mall", tags=["商城"])


@router.get("/products")
async def list_products(
    q: str = "",
    category: str = "",
    category_id: str = "",
    price_min: float | None = None,
    price_max: float | None = None,
    delivery_type: str = "",
    sort: str = "default",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("mall:product.read")),
):
    return ok(
        await catalog.list_products(
            q=q,
            category=category,
            category_id=category_id,
            price_min=price_min,
            price_max=price_max,
            delivery_type=delivery_type,
            sort=sort,
            page=page,
            page_size=page_size,
        )
    )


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


@router.post("/payments/callback")
async def payment_callback(payload: dict[str, Any]):
    """支付网关异步回调（免登录，验签准入）：pending 流水验签后推进订单支付。

    签名：HMAC-SHA256(method|order_no|txn_id|amount, MALL_GATEWAY_SECRET)。
    """
    method = str(payload.get("method") or "")
    channel = get_channel(method)
    if not channel.verify_callback(payload, str(payload.get("sign") or "")):
        raise DomainError("MALL_PAYMENT_SIGN_INVALID", "回调验签失败", 403)
    result = await checkout.settle_gateway_callback(
        str(payload.get("order_no") or ""),
        method,
        str(payload.get("txn_id") or ""),
    )
    return ok(result)
