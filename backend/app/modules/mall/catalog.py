"""商品目录读模型：商品列表、详情与类目聚合。

商城是独立业务域 —— 本模块只服务商城自身的商品浏览，
不与客服域 / 销售域的对话链路联动。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, or_, select, update

from app.bootstrap.models import Product
from app.modules.mall.models import (
    MallProductSpec,
    MallProductSpecValue,
    ProductSku,
)
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

# 商品状态：draft 草稿不可见 / on 在售 / off 下架（已售商品仍可见但不可购买）
STATUS_DRAFT = "draft"
STATUS_ON = "on"
STATUS_OFF = "off"
STATUS_RECYCLED = "recycled"
VISIBLE_STATUSES = (STATUS_ON, STATUS_OFF)

# 浏览量幂等令牌在 Redis 的存活时间：一小时内同一 token 只计一次浏览。
VIEW_TOKEN_TTL_SECONDS = 3600


async def list_skus(product_id: str) -> list[ProductSku]:
    """取商品的在售规格，按排序号与创建序排列。"""
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(ProductSku)
                .where(ProductSku.product_id == product_id, ProductSku.status == STATUS_ON)
                .order_by(ProductSku.sort_order, ProductSku.created_at)
            )
        ).scalars().all()
        return list(rows)


async def _get_product(db, product_id: str) -> Product:
    """按主键或 SPU 编码取商品；取不到抛 404。"""
    product = await db.get(Product, product_id)
    if not product:
        product = await db.scalar(select(Product).where(Product.sku == product_id))
    if not product:
        raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
    return product


async def list_products(
    *,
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
    include_off: bool = False,
    include_recycled: bool = False,
) -> dict[str, Any]:
    """商品列表：分类（支持二级类目树）/ 价格区间 / 关键字搜索 / 排序 / 分页。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(Product)
        if not include_recycled:
            stmt = stmt.where(Product.deleted_at.is_(None), Product.status != STATUS_RECYCLED)
        if not include_off:
            # 用户端只看在售与已下架；草稿不对外可见。
            stmt = stmt.where(Product.status.in_(VISIBLE_STATUSES))
        if category_id:
            from app.bootstrap.models import MallCategory

            child_ids = (
                await db.execute(select(MallCategory.id).where(MallCategory.parent_id == category_id))
            ).scalars().all()
            stmt = stmt.where(Product.category_id.in_([category_id, *child_ids]))
        elif category:
            stmt = stmt.where((Product.category == category) | (Product.category_id == category))
        if brand_id:
            stmt = stmt.where(Product.brand_id == brand_id)
        for field, value in (("is_new", is_new), ("is_best", is_best), ("is_like", is_like)):
            if value is not None:
                stmt = stmt.where(getattr(Product, field) == value)
        if tag:
            # `tags` 是 JSON，MySQL 用 JSON_CONTAINS 过滤；跨库降级由应用层兜底。
            stmt = stmt.where(func.json_contains(Product.tags, f'"{tag}"'))
        if price_min is not None:
            stmt = stmt.where(Product.price >= price_min)
        if price_max is not None:
            stmt = stmt.where(Product.price <= price_max)
        if delivery_type:
            stmt = stmt.where(Product.delivery_type == delivery_type)
        if q:
            like = f"%{q}%"
            stmt = stmt.where(
                or_(Product.title.like(like), Product.description.like(like), Product.sku.like(like))
            )
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        if sort == "price_asc":
            stmt = stmt.order_by(Product.price.asc())
        elif sort == "price_desc":
            stmt = stmt.order_by(Product.price.desc())
        elif sort == "sales":
            stmt = stmt.order_by(Product.sales.desc())
        elif sort == "views":
            stmt = stmt.order_by(Product.views.desc())
        elif sort == "newest":
            stmt = stmt.order_by(Product.published_at.desc(), Product.created_at.desc())
        else:
            stmt = stmt.order_by(Product.created_at.desc())
        rows = (await db.execute(stmt.offset((page - 1) * page_size).limit(page_size))).scalars().all()
        items = []
        for row in rows:
            data = model_dict(row)
            data["price"] = float(row.price or 0)
            data["min_price"] = float(row.min_price or 0)
            data["skus"] = await _sku_summaries(db, row.id)
            items.append(data)
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def _sku_summaries(db, product_id: str) -> list[dict[str, Any]]:
    """商品列表项附带的规格摘要：列表页「加入购物车」需要拿到可下单的 sku_id。"""
    rows = (
        await db.execute(
            select(ProductSku)
            .where(ProductSku.product_id == product_id, ProductSku.status == STATUS_ON)
            .order_by(ProductSku.sort_order, ProductSku.created_at)
        )
    ).scalars().all()
    return [
        {
            "id": sku.id,
            "code": sku.code,
            "spec_text": sku.spec_text,
            "price": float(sku.price or 0),
            "stock": sku.stock or 0,
            "image_url": sku.image_url or "",
            "spec_value_ids": list(sku.spec_value_ids or []),
            "spec_value_text": sku.spec_value_text or "",
        }
        for sku in rows
    ]


def _sku_dict(sku: ProductSku) -> dict[str, Any]:
    return {
        "id": sku.id,
        "code": sku.code,
        "spec_text": sku.spec_text,
        "price": float(sku.price or 0),
        "stock": sku.stock or 0,
        "sold": sku.sold or 0,
        "status": sku.status,
        "sort_order": sku.sort_order,
        "image_url": sku.image_url or "",
        "spec_value_ids": list(sku.spec_value_ids or []),
        "spec_value_text": sku.spec_value_text or "",
    }


async def _product_specs(db, product_id: str) -> list[dict[str, Any]]:
    specs = (
        await db.execute(
            select(MallProductSpec)
            .where(MallProductSpec.product_id == product_id, MallProductSpec.status == "on")
            .order_by(MallProductSpec.sort_order, MallProductSpec.created_at)
        )
    ).scalars().all()
    result = []
    for spec in specs:
        values = (
            await db.execute(
                select(MallProductSpecValue)
                .where(
                    MallProductSpecValue.spec_id == spec.id,
                    MallProductSpecValue.status == "on",
                )
                .order_by(MallProductSpecValue.sort_order, MallProductSpecValue.created_at)
            )
        ).scalars().all()
        result.append(
            {
                "id": spec.id,
                "name": spec.name,
                "sort_order": spec.sort_order,
                "values": [
                    {"id": value.id, "value": value.value, "sort_order": value.sort_order}
                    for value in values
                ],
            }
        )
    return result


async def _count_view(product_id: str, view_token: str = "") -> bool:
    """判断本次访问是否要计浏览量。

    前端每次进入详情页会带一个一次性 view_token（同一渲染周期内保持不变），
    用 Redis SETNX 做幂等：同一 token 只计一次。
    没有 token（老客户端或内部调用）时按访问计。

    为什么要去重：前端开发模式 React StrictMode 会把 effect 跑两遍，
    不去重会让浏览量翻倍，数据不可信。Redis 不可用时降级为直接计数。
    """
    if not view_token:
        return True
    key = f"mall:view:{product_id}:{view_token}"
    try:
        from app.shared.redis_client import redis_client

        return bool(await redis_client.set(key, "1", ex=VIEW_TOKEN_TTL_SECONDS, nx=True))
    except Exception:  # noqa: BLE001 —— Redis 挂掉不能影响商品详情可读
        return True


async def product_detail(product_id: str, view_token: str = "") -> dict[str, Any]:
    """商品详情（用户端）：含在售规格列表，并给浏览量 +1。

    浏览量只在用户端计数，管理端看详情不计数，避免运营自己刷新把数据刷脏。
    """
    count = await _count_view(product_id, view_token)
    async with SessionLocal() as db:
        async with db.begin():
            product = await _get_product(db, product_id)
            if product.deleted_at is not None or product.status == STATUS_RECYCLED:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在或已回收", 404)
            if count:
                await db.execute(
                    update(Product).where(Product.id == product.id).values(views=Product.views + 1)
                )
                await db.flush()
                await db.refresh(product)
            skus = (
                await db.execute(
                    select(ProductSku)
                    .where(
                        ProductSku.product_id == product.id,
                        ProductSku.status == STATUS_ON,
                    )
                    .order_by(ProductSku.sort_order, ProductSku.created_at)
                )
            ).scalars().all()
            data = model_dict(product)
            data["price"] = float(product.price or 0)
            data["min_price"] = float(product.min_price or 0)
            data["skus"] = [_sku_dict(sku) for sku in skus]
            data["specs"] = await _product_specs(db, product.id)
            return data


async def admin_product_detail(product_id: str) -> dict[str, Any]:
    """商品详情（管理端）：不计数，返回全部状态的规格明细。"""
    async with SessionLocal() as db:
        product = await _get_product(db, product_id)
        skus = (
            await db.execute(
                select(ProductSku)
                .where(ProductSku.product_id == product.id)
                .order_by(ProductSku.sort_order, ProductSku.created_at)
            )
        ).scalars().all()
        data = model_dict(product)
        data["price"] = float(product.price or 0)
        data["min_price"] = float(product.min_price or 0)
        data["skus"] = [_sku_dict(sku) for sku in skus]
        data["specs"] = await _product_specs(db, product.id)
        return data


async def list_categories() -> list[dict[str, Any]]:
    """类目列表：按在售商品的类目聚合。"""
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(Product.category, func.count(Product.id))
                .where(Product.status.in_(VISIBLE_STATUSES), Product.category != "")
                .group_by(Product.category)
                .order_by(func.count(Product.id).desc())
            )
        ).all()
        return [{"category": category, "count": int(count)} for category, count in rows]


async def sync_product_aggregate(db, product_id: str) -> None:
    """把 SPU 层的展示基准价 / 最低价 / 汇总库存 / 汇总销量同步到规格明细。

    所有 SKU 增删改与库存变动都必须走这个函数，避免出现两个价格口径。
    """
    rows = (
        await db.execute(
            select(ProductSku).where(ProductSku.product_id == product_id, ProductSku.status == STATUS_ON)
        )
    ).scalars().all()
    product = await db.get(Product, product_id)
    if not product:
        return
    if rows:
        product.min_price = min(sku.price for sku in rows)
        product.price = min(sku.price for sku in rows)
        product.stock = sum(sku.stock for sku in rows)
        product.sales = sum(sku.sold for sku in rows)
    else:
        product.min_price = product.price


async def _spec_with_values(db, spec: MallProductSpec) -> dict[str, Any]:
    values = (
        await db.execute(
            select(MallProductSpecValue)
            .where(MallProductSpecValue.spec_id == spec.id)
            .order_by(MallProductSpecValue.sort_order, MallProductSpecValue.created_at)
        )
    ).scalars().all()
    return {
        "id": spec.id,
        "product_id": spec.product_id,
        "name": spec.name,
        "sort_order": spec.sort_order,
        "status": spec.status,
        "values": [
            {
                "id": value.id,
                "value": value.value,
                "sort_order": value.sort_order,
                "status": value.status,
            }
            for value in values
        ],
    }


async def list_product_specs(product_id: str, *, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallProductSpec).where(MallProductSpec.product_id == product_id)
        if not admin:
            stmt = stmt.where(MallProductSpec.status == "on")
        rows = (
            await db.execute(
                stmt.order_by(MallProductSpec.sort_order, MallProductSpec.created_at)
            )
        ).scalars().all()
        return [await _spec_with_values(db, row) for row in rows]


async def save_product_spec(
    product_id: str, payload: dict[str, Any], spec_id: str = ""
) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if product is None:
                raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)
            row = await db.get(MallProductSpec, spec_id) if spec_id else None
            if spec_id and (row is None or row.product_id != product_id):
                raise DomainError("MALL_SPEC_NOT_FOUND", "商品规格不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "规格名称不能为空", 422)
            duplicate = await db.scalar(
                select(MallProductSpec.id).where(
                    MallProductSpec.product_id == product_id,
                    MallProductSpec.name == name,
                    MallProductSpec.id != (row.id if row else ""),
                )
            )
            if duplicate:
                raise DomainError("MALL_SPEC_DUPLICATE", "商品规格名称已存在", 409)
            if row is None:
                row = MallProductSpec(product_id=product_id, name=name)
                db.add(row)
            row.name = name[:64]
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            if "values" in payload:
                values = payload.get("values")
                if not isinstance(values, list):
                    raise DomainError("VALIDATION_ERROR", "values 必须为数组", 422)
                existing_values = {
                    value.id: value
                    for value in (
                        await db.execute(
                            select(MallProductSpecValue).where(
                                MallProductSpecValue.spec_id == row.id
                            )
                        )
                    ).scalars().all()
                }
                for index, item in enumerate(values[:100]):
                    if isinstance(item, dict):
                        value_text = str(item.get("value") or "").strip()
                        value_id = str(item.get("id") or "")
                        value_sort = int(item.get("sort_order", index))
                        value_status = str(item.get("status") or "on")
                    else:
                        value_text = str(item or "").strip()
                        value_id = ""
                        value_sort = index
                        value_status = "on"
                    if not value_text:
                        continue
                    value_row = existing_values.get(value_id) if value_id else None
                    if value_id and value_row is None:
                        raise DomainError("MALL_SPEC_VALUE_NOT_FOUND", "规格值不存在", 404)
                    duplicate_value = await db.scalar(
                        select(MallProductSpecValue.id).where(
                            MallProductSpecValue.spec_id == row.id,
                            MallProductSpecValue.value == value_text,
                            MallProductSpecValue.id != (value_row.id if value_row else ""),
                        )
                    )
                    if duplicate_value:
                        raise DomainError("MALL_SPEC_VALUE_DUPLICATE", "规格值已存在", 409)
                    if value_row is None:
                        value_row = MallProductSpecValue(
                            spec_id=row.id,
                            product_id=product_id,
                            value=value_text[:128],
                        )
                        db.add(value_row)
                    value_row.value = value_text[:128]
                    value_row.sort_order = value_sort
                    value_row.status = value_status
                await db.flush()
            return await _spec_with_values(db, row)


async def delete_product_spec(product_id: str, spec_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            spec = await db.get(MallProductSpec, spec_id)
            if spec is None or spec.product_id != product_id:
                raise DomainError("MALL_SPEC_NOT_FOUND", "商品规格不存在", 404)
            value_ids = set(
                (
                    await db.execute(
                        select(MallProductSpecValue.id).where(
                            MallProductSpecValue.spec_id == spec_id
                        )
                    )
                ).scalars().all()
            )
            skus = (
                await db.execute(
                    select(ProductSku).where(ProductSku.product_id == product_id)
                )
            ).scalars().all()
            if any(value_ids.intersection(set(sku.spec_value_ids or [])) for sku in skus):
                raise DomainError("MALL_SPEC_IN_USE", "规格值已被 SKU 使用，请先调整 SKU", 409)
            await db.execute(
                delete(MallProductSpecValue).where(MallProductSpecValue.spec_id == spec_id)
            )
            await db.delete(spec)
            return {"id": spec_id, "deleted": True}


async def resolve_sku_spec_values(
    db, product_id: str, spec_value_ids: list[Any] | None
) -> tuple[list[str], str]:
    ids = [str(value_id) for value_id in (spec_value_ids or []) if str(value_id or "")]
    if not ids:
        return [], ""
    rows = (
        await db.execute(
            select(MallProductSpecValue).where(MallProductSpecValue.id.in_(set(ids)))
        )
    ).scalars().all()
    by_id = {row.id: row for row in rows}
    if len(by_id) != len(set(ids)) or any(
        row.product_id != product_id or row.status != "on" for row in rows
    ):
        raise DomainError("MALL_SPEC_VALUE_NOT_FOUND", "SKU 包含不存在或已停用的规格值", 422)
    if len({row.spec_id for row in rows}) != len(rows):
        raise DomainError("MALL_SPEC_VALUE_INVALID", "同一规格组只能选择一个规格值", 422)
    ordered: list[str] = []
    text_parts: list[str] = []
    for value_id in ids:
        row = by_id[value_id]
        if value_id not in ordered:
            ordered.append(value_id)
            text_parts.append(row.value)
    return ordered, " / ".join(text_parts)[:255]


async def ensure_unique_sku_combo(
    db,
    product_id: str,
    spec_value_ids: list[str],
    *,
    exclude_sku_id: str = "",
) -> None:
    target = sorted(spec_value_ids)
    if not target:
        return
    rows = (
        await db.execute(select(ProductSku).where(ProductSku.product_id == product_id))
    ).scalars().all()
    for sku in rows:
        if sku.id == exclude_sku_id:
            continue
        if sorted(str(value) for value in (sku.spec_value_ids or [])) == target:
            raise DomainError("MALL_SKU_SPEC_DUPLICATE", "相同规格组合的 SKU 已存在", 409)


async def recycle_product(product_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            product = await _get_product(db, product_id)
            if product.status != STATUS_RECYCLED:
                product.status = STATUS_RECYCLED
                product.deleted_at = utcnow()
            await db.flush()
            return {"id": product.id, "status": product.status, "deleted_at": product.deleted_at.isoformat() if product.deleted_at else ""}


async def restore_product(product_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            product = await _get_product(db, product_id)
            product.status = STATUS_DRAFT
            product.deleted_at = None
            await db.flush()
            return {"id": product.id, "status": product.status}


async def share_product(product_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        product = await _get_product(db, product_id)
        if product.deleted_at is not None or product.status == STATUS_RECYCLED:
            raise DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在或已回收", 404)
        path = f"/mall/products/{product.id}"
        return {
            "product_id": product.id,
            "title": product.title,
            "subtitle": product.subtitle,
            "image_url": product.image_url,
            "path": path,
            "url": path,
            "copy_text": f"{product.title} {product.subtitle} ¥{float(product.min_price or product.price or 0):.2f}",
        }


__all__ = [
    "STATUS_DRAFT",
    "STATUS_OFF",
    "STATUS_ON",
    "STATUS_RECYCLED",
    "VISIBLE_STATUSES",
    "admin_product_detail",
    "delete_product_spec",
    "ensure_unique_sku_combo",
    "list_product_specs",
    "list_products",
    "product_detail",
    "recycle_product",
    "restore_product",
    "resolve_sku_spec_values",
    "save_product_spec",
    "share_product",
    "sync_product_aggregate",
]
