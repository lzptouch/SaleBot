"""商品目录读模型：商品列表、详情与类目聚合。

商城是独立业务域 —— 本模块只服务商城自身的商品浏览，
不与客服域 / 销售域的对话链路联动。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import func, or_, select, update

from app.bootstrap.models import Product
from app.modules.mall.models import ProductSku
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.serialization import model_dict

# 商品状态：draft 草稿不可见 / on 在售 / off 下架（已售商品仍可见但不可购买）
STATUS_DRAFT = "draft"
STATUS_ON = "on"
STATUS_OFF = "off"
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
    price_min: float | None = None,
    price_max: float | None = None,
    delivery_type: str = "",
    sort: str = "default",
    page: int = 1,
    page_size: int = 20,
    include_off: bool = False,
) -> dict[str, Any]:
    """商品列表：分类（支持二级类目树）/ 价格区间 / 关键字搜索 / 排序 / 分页。"""
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(Product)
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
    }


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
