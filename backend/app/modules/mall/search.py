"""商城商品检索：面向 AI 双域与销售/客服工具的统一商品卡查询。

后端实现为 SQL 关键字匹配（标题/副标题/描述），按销量与浏览量排序；
后续接入 ES / 向量检索时只替换本模块实现，调用方（销售图、客服图）契约不变。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import or_, select

from app.bootstrap.models import Product
from app.modules.mall import catalog
from app.shared.db import SessionLocal


def product_card(product: Product) -> dict[str, Any]:
    """统一商品卡结构：AI 回答里引用与前端渲染共用同一形状。"""
    return {
        "kind": "product",
        "id": product.id,
        "title": product.title,
        "subtitle": product.subtitle or "",
        "price": float(product.min_price or product.price or 0),
        "stock": int(product.stock or 0),
        "sales": int(product.sales or 0),
        "image_url": product.image_url or "",
        "product_url": f"/mall/products/{product.id}",
        "delivery_type": product.delivery_type or "virtual",
    }


async def recall(query: str, *, category_id: str = "", limit: int = 4) -> list[dict[str, Any]]:
    """召回阶段：候选商品卡（多路合一，默认 SQL 关键字匹配，ES 开关保持原降级语义）。

    W3-2：从 ``search_products`` 拆出的第一阶段；后续接入向量/学习召回只改这里，
    ``rank`` 与调用方契约不变。
    """
    limit = max(1, min(limit, 10))
    from app.shared.config import settings

    if settings.mall_search_backend == "es" and settings.mall_search_es_url:
        cards = await _search_es(query, limit=limit)
        if cards is not None:
            return cards
    return await _search_sql(query, category_id=category_id, limit=limit)


async def rank(query: str, cards: list[dict[str, Any]], *, limit: int = 4) -> list[dict[str, Any]]:
    """排序阶段：默认保持召回顺序（SQL 已按销量/浏览排序）。

    为后续两阶段推荐（学习排序）预留的接缝：替换本实现即可，上游契约不变。
    """
    limit = max(1, min(limit, 10))
    return cards[:limit]


async def search_products(query: str, *, category_id: str = "", limit: int = 4) -> list[dict[str, Any]]:
    """按关键字检索在售商品，返回统一商品卡列表（召回 → 排序 两阶段）。

    无关键字时退化为按销量排序的热销推荐（供 AI 兜底推荐场景使用）。
    """
    candidates = await recall(query, category_id=category_id, limit=limit)
    return await rank(query, candidates, limit=limit)


async def _search_es(query: str, *, limit: int) -> list[dict[str, Any]] | None:
    """外部 ES / 检索服务适配：契约 = POST {q, limit} → {items: [product_id...]}。

    任何失败返回 None，调用方降级 SQL 实现。
    """
    from app.shared.config import settings

    try:
        import httpx

        resp = await httpx.AsyncClient(timeout=5).post(
            settings.mall_search_es_url, json={"q": query, "limit": limit}
        )
        data = resp.json()
        ids = [str(x) for x in (data.get("items") or [])][:limit]
        if not ids:
            return []
        async with SessionLocal() as db:
            rows = (
                await db.execute(select(Product).where(Product.id.in_(ids), Product.status == catalog.STATUS_ON))
            ).scalars().all()
            order = {pid: index for index, pid in enumerate(ids)}
            return [product_card(row) for row in sorted(rows, key=lambda r: order.get(r.id, 999))]
    except Exception:  # noqa: BLE001
        return None


async def _search_sql(query: str, *, category_id: str = "", limit: int = 4) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(Product).where(Product.status == catalog.STATUS_ON)
        if category_id:
            from app.bootstrap.models import MallCategory

            child_ids = (
                await db.execute(select(MallCategory.id).where(MallCategory.parent_id == category_id))
            ).scalars().all()
            stmt = stmt.where(Product.category_id.in_([category_id, *child_ids]))
        text = (query or "").strip()
        if text:
            like = f"%{text[:50]}%"
            stmt = stmt.where(
                or_(
                    Product.title.like(like),
                    Product.subtitle.like(like),
                    Product.description.like(like),
                    Product.sku.like(like),
                )
            )
        # 相关度近似：命中关键字的商品里优先看销量，其次浏览量；无关键字直接热销。
        stmt = stmt.order_by(Product.sales.desc(), Product.views.desc(), Product.created_at.desc()).limit(limit)
        rows = (await db.execute(stmt)).scalars().all()
        return [product_card(row) for row in rows]
