"""商城内容运营：品牌、供应商、文章、政策、装修、活动专区与热搜。

用户端只读已发布/生效内容；管理端负责 CRUD。关联均应用层维护，不建外键；
装修/活动专区的子项采用“整体替换”更新，避免局部排序产生重复数据。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select

from app.bootstrap.models import Product
from app.modules.mall.models import (
    MallActivityArea,
    MallActivityAreaItem,
    MallAd,
    MallAdPosition,
    MallArticle,
    MallBrand,
    MallDecoration,
    MallDecorationItem,
    MallHotSearch,
    MallPolicy,
    MallSupplier,
)
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client
from app.shared.serialization import model_dict

ARTICLE_STATUSES = {"draft", "published", "offline"}
POLICY_TYPES = {"service", "privacy", "after_sale"}
DECORATION_ITEM_TYPES = {"banner", "navigation", "product", "activity", "article", "image", "notice"}
ACTIVITY_PRODUCT_STATUSES = {"on", "off"}
SEARCH_HISTORY_PREFIX = "mall:search_history:"


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise DomainError("VALIDATION_ERROR", "时间格式不正确", 422) from exc
    return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed


def _in_window(starts_at: datetime | None, ends_at: datetime | None, now: datetime) -> bool:
    if starts_at and starts_at > now:
        return False
    return not (ends_at and ends_at <= now)


def _page(page: int, page_size: int) -> tuple[int, int]:
    return max(1, page), max(1, min(page_size, 50))


# ---------- 品牌与供应商 ----------


async def list_brands(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallBrand)
        if not admin:
            stmt = stmt.where(MallBrand.status == "on")
        rows = (await db.execute(stmt.order_by(MallBrand.sort_order, MallBrand.name))).scalars().all()
        return [model_dict(row) for row in rows]


async def save_brand(payload: dict[str, Any], brand_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallBrand, brand_id) if brand_id else None
            if brand_id and row is None:
                raise DomainError("MALL_BRAND_NOT_FOUND", "品牌不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "品牌名称不能为空", 422)
            duplicate = await db.scalar(
                select(MallBrand.id).where(MallBrand.name == name, MallBrand.id != (row.id if row else ""))
            )
            if duplicate:
                raise DomainError("MALL_BRAND_DUPLICATE", "品牌名称已存在", 409)
            if row is None:
                row = MallBrand(name=name)
                db.add(row)
            row.name = name[:64]
            row.logo = str(payload.get("logo") or (row.logo if row else ""))[:512]
            row.description = str(payload.get("description") or (row.description if row else ""))
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_brand(brand_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallBrand, brand_id)
            if row is None:
                raise DomainError("MALL_BRAND_NOT_FOUND", "品牌不存在", 404)
            used = await db.scalar(select(func.count()).select_from(Product).where(Product.brand_id == brand_id))
            if int(used or 0) > 0:
                raise DomainError("MALL_BRAND_IN_USE", "品牌已绑定商品，请先解绑或停用", 409)
            await db.delete(row)
            return {"id": brand_id, "deleted": True}


async def list_suppliers(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallSupplier)
        if not admin:
            stmt = stmt.where(MallSupplier.status == "on")
        rows = (await db.execute(stmt.order_by(MallSupplier.name))).scalars().all()
        return [model_dict(row) for row in rows]


async def save_supplier(payload: dict[str, Any], supplier_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSupplier, supplier_id) if supplier_id else None
            if supplier_id and row is None:
                raise DomainError("MALL_SUPPLIER_NOT_FOUND", "供应商不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "供应商名称不能为空", 422)
            if row is None:
                row = MallSupplier(name=name)
                db.add(row)
            row.name = name[:128]
            for field in ("contact", "phone", "address", "remark"):
                if field in payload or row is None:
                    setattr(row, field, str(payload.get(field) or "")[:255])
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_supplier(supplier_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallSupplier, supplier_id)
            if row is None:
                raise DomainError("MALL_SUPPLIER_NOT_FOUND", "供应商不存在", 404)
            used = await db.scalar(select(func.count()).select_from(Product).where(Product.supplier_id == supplier_id))
            if int(used or 0) > 0:
                raise DomainError("MALL_SUPPLIER_IN_USE", "供应商已绑定商品，请先解绑或停用", 409)
            await db.delete(row)
            return {"id": supplier_id, "deleted": True}


# ---------- 文章 ----------


async def list_articles(
    *, admin: bool = False, category: str = "", page: int = 1, page_size: int = 20
) -> dict[str, Any]:
    page, page_size = _page(page, page_size)
    now = utcnow()
    async with SessionLocal() as db:
        stmt = select(MallArticle)
        if not admin:
            stmt = stmt.where(
                MallArticle.status == "published",
                (MallArticle.published_at.is_(None)) | (MallArticle.published_at <= now),
            )
        if category:
            stmt = stmt.where(MallArticle.category == category)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallArticle.sort_order, MallArticle.published_at.desc(), MallArticle.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return {"items": [model_dict(row) for row in rows], "total": int(total or 0), "page": page, "page_size": page_size}


async def get_article(article_id: str, *, admin: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(MallArticle, article_id)
        if row is None:
            raise DomainError("MALL_ARTICLE_NOT_FOUND", "文章不存在", 404)
        if not admin and (
            row.status != "published" or (row.published_at and row.published_at > utcnow())
        ):
            raise DomainError("MALL_ARTICLE_NOT_FOUND", "文章不存在", 404)
        return model_dict(row)


async def save_article(payload: dict[str, Any], article_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallArticle, article_id) if article_id else None
            if article_id and row is None:
                raise DomainError("MALL_ARTICLE_NOT_FOUND", "文章不存在", 404)
            title = str(payload.get("title") or (row.title if row else "")).strip()
            if not title:
                raise DomainError("VALIDATION_ERROR", "文章标题不能为空", 422)
            if row is None:
                row = MallArticle(title=title)
                db.add(row)
            row.title = title[:128]
            row.category = str(payload.get("category") or (row.category if row else "news"))[:32]
            row.cover_url = str(payload.get("cover_url") or (row.cover_url if row else ""))[:512]
            row.summary = str(payload.get("summary") or (row.summary if row else ""))[:500]
            row.content = str(payload.get("content") or (row.content if row else ""))
            status = str(payload.get("status") or row.status or "draft")
            if status not in ARTICLE_STATUSES:
                raise DomainError("VALIDATION_ERROR", "文章状态只能是 draft / published / offline", 422)
            row.status = status
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            if "published_at" in payload:
                row.published_at = _parse_dt(payload.get("published_at"))
            if row.status == "published" and row.published_at is None:
                row.published_at = utcnow()
            await db.flush()
            return model_dict(row)


async def delete_article(article_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallArticle, article_id)
            if row is None:
                raise DomainError("MALL_ARTICLE_NOT_FOUND", "文章不存在", 404)
            await db.delete(row)
            return {"id": article_id, "deleted": True}


# ---------- 政策 ----------


async def list_policies(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallPolicy)
        if not admin:
            stmt = stmt.where(MallPolicy.status == "on")
        rows = (await db.execute(stmt.order_by(MallPolicy.type))).scalars().all()
        return [model_dict(row) for row in rows]


async def get_policy(policy_type: str, *, admin: bool = False) -> dict[str, Any]:
    if policy_type not in POLICY_TYPES:
        raise DomainError("VALIDATION_ERROR", "政策类型不支持", 422)
    async with SessionLocal() as db:
        row = await db.scalar(select(MallPolicy).where(MallPolicy.type == policy_type))
        if row is None or (not admin and row.status != "on"):
            raise DomainError("MALL_POLICY_NOT_FOUND", "政策不存在", 404)
        return model_dict(row)


async def save_policy(payload: dict[str, Any], policy_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallPolicy, policy_id) if policy_id else None
            if policy_id and row is None:
                raise DomainError("MALL_POLICY_NOT_FOUND", "政策不存在", 404)
            policy_type = str(payload.get("type") or (row.type if row else "service"))
            if policy_type not in POLICY_TYPES:
                raise DomainError("VALIDATION_ERROR", "政策类型不支持", 422)
            if row is None:
                existing = await db.scalar(select(MallPolicy).where(MallPolicy.type == policy_type))
                row = existing or MallPolicy(type=policy_type, title="")
                if existing is None:
                    db.add(row)
            row.type = policy_type
            row.title = str(payload.get("title") or (row.title if row else policy_type))[:128]
            row.content = str(payload.get("content") or (row.content if row else ""))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


# ---------- 装修 ----------


async def list_decorations(*, admin: bool = False, scene: str = "") -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallDecoration)
        if not admin:
            stmt = stmt.where(MallDecoration.status == "on")
        if scene:
            stmt = stmt.where(MallDecoration.scene == scene)
        rows = (await db.execute(stmt.order_by(MallDecoration.sort_order, MallDecoration.created_at))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            child_rows = (
                await db.execute(
                    select(MallDecorationItem)
                    .where(MallDecorationItem.decoration_id == row.id)
                    .order_by(MallDecorationItem.sort_order, MallDecorationItem.created_at)
                )
            ).scalars().all()
            data["items"] = [
                model_dict(child)
                for child in child_rows
                if admin or child.status == "on"
            ]
            items.append(data)
        return items


async def save_decoration(payload: dict[str, Any], decoration_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallDecoration, decoration_id) if decoration_id else None
            if decoration_id and row is None:
                raise DomainError("MALL_DECORATION_NOT_FOUND", "装修配置不存在", 404)
            scene = str(payload.get("scene") or (row.scene if row else "home"))
            title = str(payload.get("title") or (row.title if row else "")).strip()
            if not title:
                raise DomainError("VALIDATION_ERROR", "装修标题不能为空", 422)
            if row is None:
                row = MallDecoration(scene=scene, title=title)
                db.add(row)
            row.scene = scene[:32]
            row.title = title[:128]
            row.status = str(payload.get("status") or row.status or "on")
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            await db.flush()
            if "items" in payload:
                items = payload.get("items")
                if not isinstance(items, list):
                    raise DomainError("VALIDATION_ERROR", "items 必须为数组", 422)
                await db.execute(
                    delete(MallDecorationItem).where(MallDecorationItem.decoration_id == row.id)
                )
                for index, item in enumerate(items[:100]):
                    if not isinstance(item, dict):
                        raise DomainError("VALIDATION_ERROR", "装修模块格式不正确", 422)
                    item_type = str(item.get("type") or "banner")
                    if item_type not in DECORATION_ITEM_TYPES:
                        raise DomainError("VALIDATION_ERROR", f"不支持的装修模块：{item_type}", 422)
                    config = item.get("config")
                    if config is not None and not isinstance(config, dict):
                        raise DomainError("VALIDATION_ERROR", "装修 config 必须为对象", 422)
                    db.add(
                        MallDecorationItem(
                            decoration_id=row.id,
                            type=item_type,
                            title=str(item.get("title") or "")[:128],
                            image_url=str(item.get("image_url") or "")[:512],
                            link_type=str(item.get("link_type") or "")[:32],
                            link_value=str(item.get("link_value") or "")[:255],
                            config=config,
                            sort_order=int(item.get("sort_order", index)),
                            status=str(item.get("status") or "on"),
                        )
                    )
                await db.flush()
            return {"id": row.id, "scene": row.scene, "title": row.title, "status": row.status, "sort_order": row.sort_order}


async def delete_decoration(decoration_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallDecoration, decoration_id)
            if row is None:
                raise DomainError("MALL_DECORATION_NOT_FOUND", "装修配置不存在", 404)
            await db.execute(
                delete(MallDecorationItem).where(MallDecorationItem.decoration_id == row.id)
            )
            await db.delete(row)
            return {"id": decoration_id, "deleted": True}


# ---------- 活动专区 ----------


async def list_activity_areas(
    *, admin: bool = False, only_active: bool = False
) -> list[dict[str, Any]]:
    now = utcnow()
    async with SessionLocal() as db:
        stmt = select(MallActivityArea)
        if not admin:
            stmt = stmt.where(MallActivityArea.status == "on")
        if only_active:
            stmt = stmt.where(
                (MallActivityArea.starts_at.is_(None)) | (MallActivityArea.starts_at <= now),
                (MallActivityArea.ends_at.is_(None)) | (MallActivityArea.ends_at > now),
            )
        rows = (await db.execute(stmt.order_by(MallActivityArea.sort_order, MallActivityArea.created_at))).scalars().all()
        result = []
        for row in rows:
            data = model_dict(row)
            data["active"] = row.status == "on" and _in_window(row.starts_at, row.ends_at, now)
            item_rows = (
                await db.execute(
                    select(MallActivityAreaItem)
                    .where(MallActivityAreaItem.area_id == row.id)
                    .order_by(MallActivityAreaItem.sort_order)
                )
            ).scalars().all()
            products = []
            for item in item_rows:
                if not admin and item.status != "on":
                    continue
                product = await db.get(Product, item.product_id)
                if product is None:
                    continue
                if not admin and product.status == "draft":
                    continue
                products.append(
                    {
                        "id": product.id,
                        "title": product.title,
                        "image_url": product.image_url,
                        "price": float(product.min_price or product.price or 0),
                        "status": product.status,
                        "sort_order": item.sort_order,
                    }
                )
            data["products"] = products
            result.append(data)
        return result


async def save_activity_area(payload: dict[str, Any], area_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallActivityArea, area_id) if area_id else None
            if area_id and row is None:
                raise DomainError("MALL_ACTIVITY_AREA_NOT_FOUND", "活动专区不存在", 404)
            title = str(payload.get("title") or (row.title if row else "")).strip()
            if not title:
                raise DomainError("VALIDATION_ERROR", "活动专区标题不能为空", 422)
            starts_at = _parse_dt(payload.get("starts_at")) if "starts_at" in payload else (row.starts_at if row else None)
            ends_at = _parse_dt(payload.get("ends_at")) if "ends_at" in payload else (row.ends_at if row else None)
            if starts_at and ends_at and ends_at <= starts_at:
                raise DomainError("VALIDATION_ERROR", "活动结束时间必须晚于开始时间", 422)
            if row is None:
                row = MallActivityArea(title=title)
                db.add(row)
            row.title = title[:128]
            row.subtitle = str(payload.get("subtitle") or (row.subtitle if row else ""))[:255]
            row.image_url = str(payload.get("image_url") or (row.image_url if row else ""))[:512]
            row.starts_at = starts_at
            row.ends_at = ends_at
            row.status = str(payload.get("status") or row.status or "on")
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            if "config" in payload:
                config = payload.get("config")
                if config is not None and not isinstance(config, dict):
                    raise DomainError("VALIDATION_ERROR", "活动专区 config 必须为对象", 422)
                row.config = config
            await db.flush()
            if "product_ids" in payload:
                product_ids = payload.get("product_ids")
                if not isinstance(product_ids, list):
                    raise DomainError("VALIDATION_ERROR", "product_ids 必须为数组", 422)
                await db.execute(delete(MallActivityAreaItem).where(MallActivityAreaItem.area_id == row.id))
                seen: set[str] = set()
                for index, product_id in enumerate(product_ids[:200]):
                    pid = str(product_id or "")
                    if not pid or pid in seen:
                        continue
                    if await db.get(Product, pid) is None:
                        raise DomainError("MALL_PRODUCT_NOT_FOUND", "活动包含不存在的商品", 422)
                    seen.add(pid)
                    db.add(
                        MallActivityAreaItem(
                            area_id=row.id,
                            product_id=pid,
                            sort_order=index,
                        )
                    )
                await db.flush()
            return {"id": row.id, "title": row.title, "status": row.status}


async def delete_activity_area(area_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallActivityArea, area_id)
            if row is None:
                raise DomainError("MALL_ACTIVITY_AREA_NOT_FOUND", "活动专区不存在", 404)
            await db.execute(delete(MallActivityAreaItem).where(MallActivityAreaItem.area_id == area_id))
            await db.delete(row)
            return {"id": area_id, "deleted": True}


async def get_activity_area(area_id: str) -> dict[str, Any]:
    """用户端活动专区详情：专区商品 + 配置的优惠券 + 接入的营销活动。"""
    from app.modules.mall import bargain, seckill, team
    from app.modules.mall.models import MallCoupon

    areas = await list_activity_areas()
    data = next((item for item in areas if item["id"] == area_id), None)
    if data is None or not data.get("active"):
        raise DomainError("MALL_ACTIVITY_AREA_NOT_FOUND", "活动专区不存在或未生效", 404)
    config = data.get("config") or {}
    now = utcnow()
    coupons: list[dict[str, Any]] = []
    async with SessionLocal() as db:
        for coupon_id in config.get("coupon_ids") or []:
            coupon = await db.get(MallCoupon, coupon_id)
            if not coupon or coupon.status != "on":
                continue
            if not _in_window(coupon.starts_at, coupon.ends_at, now):
                continue
            coupons.append(
                {
                    "id": coupon.id,
                    "title": coupon.title,
                    "type": coupon.type,
                    "threshold_amount": float(coupon.threshold_amount or 0),
                    "discount_amount": float(coupon.discount_amount or 0),
                    "discount_rate": float(coupon.discount_rate or 1),
                    "get_type": coupon.get_type,
                }
            )
    marketing_items: list[dict[str, Any]] = []
    for ref in config.get("marketing") or []:
        if not isinstance(ref, dict):
            continue
        kind = str(ref.get("type") or "")
        ref_id = str(ref.get("id") or "")
        try:
            if kind == "team":
                marketing_items.append({"type": "team", "item": await team.get_activity(ref_id)})
            elif kind == "bargain":
                marketing_items.append({"type": "bargain", "item": await bargain.get_bargain(ref_id)})
            elif kind == "seckill":
                sessions = await seckill.list_sessions()
                found = next((s for s in sessions["items"] if s["id"] == ref_id), None)
                if found:
                    marketing_items.append({"type": "seckill", "item": found})
        except DomainError:
            continue
    data["coupons"] = coupons
    data["marketing_items"] = marketing_items
    return data


# ---------- 热搜 ----------


async def list_hot_searches(*, admin: bool = False, limit: int = 10) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallHotSearch)
        if not admin:
            stmt = stmt.where(MallHotSearch.status == "on")
        rows = (
            await db.execute(
                stmt.order_by(MallHotSearch.sort_order, MallHotSearch.hit_count.desc())
                .limit(max(1, min(limit, 50)))
            )
        ).scalars().all()
        return [model_dict(row) for row in rows]


async def record_hot_search(keyword: str) -> None:
    text = (keyword or "").strip()[:64]
    if not text:
        return
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.scalar(select(MallHotSearch).where(MallHotSearch.keyword == text))
            if row is None:
                row = MallHotSearch(keyword=text, status="off", hit_count=1)
                db.add(row)
            else:
                row.hit_count = int(row.hit_count or 0) + 1
            await db.flush()


async def save_hot_search(payload: dict[str, Any], hot_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallHotSearch, hot_id) if hot_id else None
            if hot_id and row is None:
                raise DomainError("MALL_HOT_SEARCH_NOT_FOUND", "热搜词不存在", 404)
            keyword = str(payload.get("keyword") or (row.keyword if row else "")).strip()
            if not keyword:
                raise DomainError("VALIDATION_ERROR", "热搜词不能为空", 422)
            duplicate = await db.scalar(
                select(MallHotSearch.id).where(
                    MallHotSearch.keyword == keyword, MallHotSearch.id != (row.id if row else "")
                )
            )
            if duplicate:
                raise DomainError("MALL_HOT_SEARCH_DUPLICATE", "热搜词已存在", 409)
            if row is None:
                row = MallHotSearch(keyword=keyword)
                db.add(row)
            row.keyword = keyword[:64]
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_hot_search(hot_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallHotSearch, hot_id)
            if row is None:
                raise DomainError("MALL_HOT_SEARCH_NOT_FOUND", "热搜词不存在", 404)
            await db.delete(row)
            return {"id": hot_id, "deleted": True}


async def list_ad_positions(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallAdPosition)
        if not admin:
            stmt = stmt.where(MallAdPosition.status == "on")
        rows = (
            await db.execute(
                stmt.order_by(MallAdPosition.sort_order, MallAdPosition.created_at)
            )
        ).scalars().all()
        return [model_dict(row) for row in rows]


async def save_ad_position(payload: dict[str, Any], position_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallAdPosition, position_id) if position_id else None
            if position_id and row is None:
                raise DomainError("MALL_AD_POSITION_NOT_FOUND", "广告位不存在", 404)
            code = str(payload.get("code") or (row.code if row else "")).strip()
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not code or not name:
                raise DomainError("VALIDATION_ERROR", "广告位编码与名称不能为空", 422)
            duplicate = await db.scalar(
                select(MallAdPosition.id).where(
                    MallAdPosition.code == code,
                    MallAdPosition.id != (row.id if row else ""),
                )
            )
            if duplicate:
                raise DomainError("MALL_AD_POSITION_DUPLICATE", "广告位编码已存在", 409)
            if row is None:
                row = MallAdPosition(code=code, name=name)
                db.add(row)
            row.code = code[:64]
            row.name = name[:128]
            row.scene = str(payload.get("scene") or (row.scene if row else "home"))[:32]
            row.width = int(payload.get("width", row.width or 0))
            row.height = int(payload.get("height", row.height or 0))
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_ad_position(position_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallAdPosition, position_id)
            if row is None:
                raise DomainError("MALL_AD_POSITION_NOT_FOUND", "广告位不存在", 404)
            used = await db.scalar(
                select(func.count()).select_from(MallAd).where(MallAd.position_id == position_id)
            )
            if int(used or 0) > 0:
                raise DomainError("MALL_AD_POSITION_IN_USE", "广告位下仍有广告，请先删除", 409)
            await db.delete(row)
            return {"id": position_id, "deleted": True}


async def list_ads(position_code: str = "", *, admin: bool = False) -> list[dict[str, Any]]:
    now = utcnow()
    async with SessionLocal() as db:
        positions = {
            row.id: row
            for row in (
                await db.execute(select(MallAdPosition))
            ).scalars().all()
        }
        if position_code:
            position = next((row for row in positions.values() if row.code == position_code), None)
            if position is None or (not admin and position.status != "on"):
                return []
            position_ids = [position.id]
        else:
            position_ids = [row.id for row in positions.values() if admin or row.status == "on"]
        if not position_ids:
            return []
        stmt = select(MallAd).where(MallAd.position_id.in_(position_ids))
        if not admin:
            stmt = stmt.where(
                MallAd.status == "on",
                (MallAd.starts_at.is_(None)) | (MallAd.starts_at <= now),
                (MallAd.ends_at.is_(None)) | (MallAd.ends_at > now),
            )
        rows = (
            await db.execute(stmt.order_by(MallAd.sort_order, MallAd.created_at))
        ).scalars().all()
        result = []
        for row in rows:
            data = model_dict(row)
            position = positions.get(row.position_id)
            data["position_code"] = position.code if position else ""
            data["position_name"] = position.name if position else ""
            result.append(data)
        return result


async def save_ad(payload: dict[str, Any], ad_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallAd, ad_id) if ad_id else None
            if ad_id and row is None:
                raise DomainError("MALL_AD_NOT_FOUND", "广告不存在", 404)
            position_id = str(
                payload.get("position_id") or (row.position_id if row else "")
            ).strip()
            if not position_id or await db.get(MallAdPosition, position_id) is None:
                raise DomainError("MALL_AD_POSITION_NOT_FOUND", "广告位不存在", 422)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            image_url = str(payload.get("image_url") or (row.image_url if row else "")).strip()
            if not name or not image_url:
                raise DomainError("VALIDATION_ERROR", "广告名称与图片不能为空", 422)
            starts_at = _parse_dt(payload.get("starts_at")) if "starts_at" in payload else (row.starts_at if row else None)
            ends_at = _parse_dt(payload.get("ends_at")) if "ends_at" in payload else (row.ends_at if row else None)
            if starts_at and ends_at and ends_at <= starts_at:
                raise DomainError("VALIDATION_ERROR", "广告结束时间必须晚于开始时间", 422)
            if row is None:
                row = MallAd(position_id=position_id, name=name)
                db.add(row)
            row.position_id = position_id
            row.name = name[:128]
            row.image_url = image_url[:512]
            row.link_type = str(payload.get("link_type") or (row.link_type if row else ""))[:32]
            row.link_value = str(payload.get("link_value") or (row.link_value if row else ""))[:255]
            row.starts_at = starts_at
            row.ends_at = ends_at
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_ad(ad_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallAd, ad_id)
            if row is None:
                raise DomainError("MALL_AD_NOT_FOUND", "广告不存在", 404)
            await db.delete(row)
            return {"id": ad_id, "deleted": True}


async def record_search_history(account_id: str, keyword: str) -> None:
    """用户搜索历史（Redis List，保留最近 10 条）；匿名或不填关键词不记录。"""
    text = (keyword or "").strip()[:50]
    if not account_id or not text:
        return
    key = f"{SEARCH_HISTORY_PREFIX}{account_id}"
    try:
        await redis_client.lrem(key, 0, text)
        await redis_client.lpush(key, text)
        await redis_client.ltrim(key, 0, 9)
        await redis_client.expire(key, 30 * 24 * 3600)
    except Exception:  # noqa: BLE001 —— Redis 故障不能影响搜索
        return


async def list_search_history(account_id: str, limit: int = 10) -> list[str]:
    if not account_id:
        return []
    try:
        values = await redis_client.lrange(
            f"{SEARCH_HISTORY_PREFIX}{account_id}", 0, max(1, min(limit, 50)) - 1
        )
        return [str(value) for value in values]
    except Exception:  # noqa: BLE001
        return []


async def clear_search_history(account_id: str) -> dict[str, Any]:
    if not account_id:
        return {"cleared": 0}
    try:
        key = f"{SEARCH_HISTORY_PREFIX}{account_id}"
        count = int(await redis_client.llen(key))
        await redis_client.delete(key)
        return {"cleared": count}
    except Exception:  # noqa: BLE001
        return {"cleared": 0}


__all__ = [
    "SEARCH_HISTORY_PREFIX",
    "ARTICLE_STATUSES",
    "DECORATION_ITEM_TYPES",
    "POLICY_TYPES",
    "delete_activity_area",
    "get_activity_area",
    "delete_ad",
    "delete_ad_position",
    "delete_article",
    "delete_brand",
    "delete_decoration",
    "delete_hot_search",
    "delete_supplier",
    "get_article",
    "get_policy",
    "list_activity_areas",
    "list_ads",
    "list_ad_positions",
    "list_articles",
    "list_brands",
    "list_decorations",
    "list_hot_searches",
    "list_policies",
    "list_suppliers",
    "list_search_history",
    "clear_search_history",
    "record_hot_search",
    "record_search_history",
    "save_activity_area",
    "save_ad",
    "save_ad_position",
    "save_article",
    "save_brand",
    "save_decoration",
    "save_hot_search",
    "save_policy",
    "save_supplier",
]
