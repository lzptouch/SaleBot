"""商品评价：创建（按订单明细）、列表、有用数、商家回复与管理端审核。

规则：
- 只有「已完成」订单的明细可评价，且一条明细一条评价（唯一约束兜底幂等）；
- 评价内容过规则合规层，命中拦截进 ``pending`` 待人工审核，否则直接 ``visible``；
- 评分聚合回写 SPU（``avg_rating / review_count``），详情页与列表直接读列，不实时聚合。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import Order, OrderItem, Product
from app.modules.mall import content_security, states
from app.modules.mall.models import MallContentSecurityCheck, MallReview, MallReviewImage
from app.platform import compliance as compliance_engine
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import json_value, model_dict

REVIEW_VISIBLE = "visible"
REVIEW_PENDING = "pending"
REVIEW_HIDDEN = "hidden"


async def _sync_product_rating(db, product_id: str) -> None:
    """把 visible 评价的评分聚合回写 SPU 列。"""
    product = await db.get(Product, product_id)
    if not product:
        return
    row = (
        await db.execute(
            select(func.avg(MallReview.rating), func.count(MallReview.id))
            .where(MallReview.product_id == product_id, MallReview.status == REVIEW_VISIBLE)
        )
    ).first()
    avg, count = row or (None, 0)
    product.avg_rating = round(float(avg or 0), 2)
    product.review_count = int(count or 0)


async def _validate_review_target(db, account_id: str, order_id: str, order_item_id: str) -> tuple[Order, OrderItem]:
    order = await db.get(Order, order_id)
    if not order or order.account_id != account_id:
        raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
    if order.status != states.ORDER_COMPLETED:
        raise DomainError("MALL_ORDER_NOT_REVIEWABLE", "订单完成后才能评价", 409)
    item = await db.get(OrderItem, order_item_id)
    if not item or item.order_id != order.id:
        raise DomainError("VALIDATION_ERROR", "订单明细不存在", 404)
    return order, item


async def create_review(account_id: str, order_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    """对已完成订单的指定明细创建评价。"""
    order_item_id = str(payload.get("order_item_id") or "").strip()
    rating = int(payload.get("rating", 5))
    content = str(payload.get("content") or "").strip()
    images = payload.get("images") if isinstance(payload.get("images"), list) else None
    clean_images = [
        str(image).strip()[:1024]
        for image in (images or [])
        if str(image or "").strip()
    ][:9]
    if not order_item_id:
        raise DomainError("VALIDATION_ERROR", "缺少订单明细", 422)
    if not 1 <= rating <= 5:
        raise DomainError("VALIDATION_ERROR", "评分必须在 1~5 之间", 422)
    if not content:
        raise DomainError("VALIDATION_ERROR", "评价内容不能为空", 422)
    if len(content) > 1000:
        raise DomainError("VALIDATION_ERROR", "评价内容不能超过 1000 字", 422)

    review_id = gen_id("rev")
    report = compliance_engine.classify(content)
    security_enabled = await content_security.enabled()
    text_result: dict[str, Any] | None = None
    text_ok = True
    local_ok = not report.get("blocked")

    # 先校验归属/订单状态，避免为无效请求调用微信接口。
    async with SessionLocal() as db:
        await _validate_review_target(db, account_id, order_id, order_item_id)

    if security_enabled and local_ok:
        text_result = await content_security.check_text(
            account_id,
            content,
            business_type="review",
            business_id=review_id,
            scene=2,
            local_rules=False,
        )
        if text_result["suggestion"] == "risky":
            raise DomainError(
                "WECHAT_CONTENT_REJECTED",
                "评价内容未通过安全校验，请修改后重试；如有疑问请联系客服",
                422,
                {"check_id": text_result.get("check_id", "")},
            )
        text_ok = text_result["suggestion"] == "pass"
    elif security_enabled and not local_ok:
        # 保留既有语义：本地规则命中拦截的评价进入待人工复核，而不是直接拒绝。
        text_ok = False

    if security_enabled and clean_images:
        try:
            for image_url in clean_images:
                await content_security.submit_image_check(
                    account_id,
                    image_url,
                    business_type="review_image",
                    business_id=review_id,
                    scene=2,
                    context={
                        "review_id": review_id,
                        "text_ok": text_ok,
                        "local_ok": local_ok,
                        "text_suggestion": (text_result or {}).get("suggestion", ""),
                    },
                )
        except Exception:
            await content_security.discard_checks("review_image", review_id)
            raise

    try:
        async with SessionLocal() as db:
            async with db.begin():
                order, item = await _validate_review_target(db, account_id, order_id, order_item_id)
                if security_enabled:
                    if clean_images:
                        rows = list(
                            (
                                await db.execute(
                                    select(MallContentSecurityCheck)
                                    .where(
                                        MallContentSecurityCheck.business_type == "review_image",
                                        MallContentSecurityCheck.business_id == review_id,
                                    )
                                    .order_by(
                                        MallContentSecurityCheck.created_at,
                                        MallContentSecurityCheck.id,
                                    )
                                )
                            )
                            .scalars()
                            .all()
                        )
                        status = content_security.review_status_from_checks(rows)
                    else:
                        status = REVIEW_PENDING if (not text_ok or not local_ok) else REVIEW_VISIBLE
                    if status == REVIEW_HIDDEN:
                        raise DomainError(
                            "WECHAT_CONTENT_REJECTED",
                            "评价图片未通过安全校验，请更换后重试；如有疑问请联系客服",
                            422,
                        )
                else:
                    status = REVIEW_PENDING if report.get("blocked") else REVIEW_VISIBLE
                review = MallReview(
                    id=review_id,
                    order_id=order.id,
                    order_item_id=item.id,
                    product_id=item.product_id,
                    sku_id=item.sku_id or "",
                    account_id=account_id,
                    rating=rating,
                    content=content,
                    images=json_value(clean_images) if clean_images else None,
                    status=status,
                )
                db.add(review)
                try:
                    await db.flush()
                except IntegrityError:
                    raise DomainError("MALL_REVIEW_DUPLICATE", "该商品已评价过", 409) from None
                for index, image_url in enumerate(clean_images):
                    db.add(
                        MallReviewImage(
                            review_id=review.id,
                            url=image_url,
                            sort_order=index,
                        )
                    )
                await _sync_product_rating(db, item.product_id)
                data = model_dict(review)
    except Exception:
        if security_enabled and clean_images:
            await content_security.discard_checks("review_image", review_id)
        raise
    if security_enabled and clean_images:
        await content_security.resolve_review_status(review_id)
    return data


async def list_product_reviews(product_id: str, *, page: int = 1, page_size: int = 10) -> dict[str, Any]:
    """商品评价列表（仅 visible）+ 评分分布。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        total = await db.scalar(
            select(func.count(MallReview.id)).where(MallReview.product_id == product_id, MallReview.status == REVIEW_VISIBLE)
        )
        rows = (
            await db.execute(
                select(MallReview)
                .where(MallReview.product_id == product_id, MallReview.status == REVIEW_VISIBLE)
                .order_by(MallReview.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        distribution = {str(n): 0 for n in range(5, 0, -1)}
        dist_rows = (
            await db.execute(
                select(MallReview.rating, func.count(MallReview.id))
                .where(MallReview.product_id == product_id, MallReview.status == REVIEW_VISIBLE)
                .group_by(MallReview.rating)
            )
        ).all()
        for rating, count in dist_rows:
            distribution[str(rating)] = int(count)
        product = await db.get(Product, product_id)
        summary = {
            "avg_rating": float(product.avg_rating or 0) if product else 0.0,
            "review_count": int(product.review_count or 0) if product else 0,
            "distribution": distribution,
        }
        items = []
        for row in rows:
            data = model_dict(row)
            images = (
                await db.execute(
                    select(MallReviewImage)
                    .where(MallReviewImage.review_id == row.id)
                    .order_by(MallReviewImage.sort_order)
                )
            ).scalars().all()
            data["images"] = [image.url for image in images] or list(row.images or [])
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size, "summary": summary}


async def mark_helpful(review_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            result = await db.execute(
                update(MallReview).where(MallReview.id == review_id, MallReview.status == REVIEW_VISIBLE).values(helpful_count=MallReview.helpful_count + 1)
            )
            if result.rowcount == 0:
                raise DomainError("MALL_REVIEW_NOT_FOUND", "评价不存在", 404)
            review = await db.get(MallReview, review_id)
            return {"review_id": review_id, "helpful_count": int(review.helpful_count or 0)}


async def list_reviews_admin(*, status: str = "", product_id: str = "", page: int = 1, page_size: int = 20) -> dict[str, Any]:
    async with SessionLocal() as db:
        stmt = select(MallReview)
        if status:
            stmt = stmt.where(MallReview.status == status)
        if product_id:
            stmt = stmt.where(MallReview.product_id == product_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(stmt.order_by(MallReview.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
        ).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            images = (
                await db.execute(
                    select(MallReviewImage)
                    .where(MallReviewImage.review_id == row.id)
                    .order_by(MallReviewImage.sort_order)
                )
            ).scalars().all()
            data["images"] = [image.url for image in images] or list(row.images or [])
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def moderate_review(review_id: str, action: str, reply: str = "") -> dict[str, Any]:
    """管理端审核：approve（pending → visible）/ hide / show；reply 为商家回复。"""
    if action not in {"approve", "hide", "show"}:
        raise DomainError("VALIDATION_ERROR", "action 只能是 approve / hide / show", 422)
    async with SessionLocal() as db:
        async with db.begin():
            review = await db.get(MallReview, review_id)
            if not review:
                raise DomainError("MALL_REVIEW_NOT_FOUND", "评价不存在", 404)
            if action == "approve":
                review.status = REVIEW_VISIBLE
            elif action == "hide":
                review.status = REVIEW_HIDDEN
            else:
                review.status = REVIEW_VISIBLE
            if reply.strip():
                review.reply = reply.strip()[:1000]
                review.replied_at = utcnow()
            await _sync_product_rating(db, review.product_id)
            return model_dict(review)


__all__ = [
    "REVIEW_VISIBLE",
    "REVIEW_PENDING",
    "REVIEW_HIDDEN",
    "create_review",
    "list_product_reviews",
    "mark_helpful",
    "list_reviews_admin",
    "moderate_review",
]
