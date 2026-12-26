"""P1 商品收藏与浏览足迹。

收藏：MySQL `mall_favorite` 一人一品一条（唯一约束兜底幂等），收藏数回写 SPU `favorite_count` 列。
足迹：Redis zset（score=时间戳，保留最近 50 条，TTL 30 天），Redis 不可用时静默降级——
足迹是体验增强，不能影响商品详情主链路。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.mysql import insert as mysql_insert

from app.bootstrap.models import Product
from app.modules.mall import catalog
from app.modules.mall.models import MallFavorite
from app.shared.db import SessionLocal, gen_id
from app.shared.redis_client import redis_client

BROWSE_KEY_PREFIX = "mall:browse:"
BROWSE_MAX_ITEMS = 50
BROWSE_TTL_SECONDS = 30 * 86400


async def _sync_favorite_count(db, product_id: str) -> None:
    count = await db.scalar(
        select(func.count(MallFavorite.id)).where(MallFavorite.product_id == product_id)
    )
    await db.execute(
        update(Product).where(Product.id == product_id).values(favorite_count=int(count or 0))
    )


async def add_favorite(account_id: str, product_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            product = await db.get(Product, product_id)
            if not product or product.status not in catalog.VISIBLE_STATUSES:
                raise _not_found()
            # ON DUPLICATE KEY UPDATE 幂等：重复收藏变成空更新，唯一约束仍是并发兜底
            stmt = mysql_insert(MallFavorite).values(id=gen_id("fav"), account_id=account_id, product_id=product_id)
            await db.execute(stmt.on_duplicate_key_update(id=stmt.inserted.id))
            await _sync_favorite_count(db, product_id)
            count = await db.scalar(select(func.count(MallFavorite.id)).where(MallFavorite.product_id == product_id))
            return {"product_id": product_id, "favorited": True, "favorite_count": int(count or 0)}


async def remove_favorite(account_id: str, product_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            await db.execute(
                delete(MallFavorite).where(MallFavorite.account_id == account_id, MallFavorite.product_id == product_id)
            )
            await _sync_favorite_count(db, product_id)
            count = await db.scalar(select(func.count(MallFavorite.id)).where(MallFavorite.product_id == product_id))
            return {"product_id": product_id, "favorited": False, "favorite_count": int(count or 0)}


async def favorited_set(account_id: str, product_ids: list[str]) -> set[str]:
    """批量判断收藏状态（商品详情/列表用）。"""
    if not account_id or not product_ids:
        return set()
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(MallFavorite.product_id).where(
                    MallFavorite.account_id == account_id,
                    MallFavorite.product_id.in_(product_ids[:100]),
                )
            )
        ).scalars().all()
        return set(rows)


def _product_snapshot(row: Product) -> dict[str, Any]:
    return {
        "id": row.id,
        "title": row.title,
        "subtitle": row.subtitle or "",
        "image_url": row.image_url or "",
        "price": float(row.min_price or row.price or 0),
        "stock": int(row.stock or 0),
        "sales": int(row.sales or 0),
        "favorite_count": int(row.favorite_count or 0),
        "product_url": f"/mall/products/{row.id}",
    }


async def list_favorites(account_id: str, *, page: int = 1, page_size: int = 20) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = (
            select(MallFavorite, Product)
            .join(Product, Product.id == MallFavorite.product_id)
            .where(MallFavorite.account_id == account_id, Product.status.in_(catalog.VISIBLE_STATUSES))
        )
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(stmt.order_by(MallFavorite.created_at.desc()).offset((page - 1) * page_size).limit(page_size))
        ).all()
        items = []
        for fav, product in rows:
            items.append({**_product_snapshot(product), "favorited_at": fav.created_at})
        return {"items": items, "total": int(total or 0), "page": page, "page_size": page_size}


async def record_browse(account_id: str, product_id: str) -> None:
    """记录浏览足迹（Redis zset，静默降级）。"""
    if not account_id:
        return
    key = f"{BROWSE_KEY_PREFIX}{account_id}"
    try:
        import time

        await redis_client.zadd(key, {product_id: time.time()})
        # 只保留最近 N 条
        await redis_client.zremrangebyrank(key, 0, -(BROWSE_MAX_ITEMS + 1))
        await redis_client.expire(key, BROWSE_TTL_SECONDS)
    except Exception:  # noqa: BLE001 —— 足迹不可用时静默跳过，不影响详情主链路
        return


async def browse_history(account_id: str, *, limit: int = 20) -> dict[str, Any]:
    """最近浏览（新的在前），商品已下架/删除的自动过滤。"""
    key = f"{BROWSE_KEY_PREFIX}{account_id}"
    try:
        ids = await redis_client.zrevrange(key, 0, max(1, min(limit, BROWSE_MAX_ITEMS)) - 1)
    except Exception:  # noqa: BLE001
        ids = []
    items = []
    if ids:
        async with SessionLocal() as db:
            rows = (
                await db.execute(
                    select(Product).where(Product.id.in_(list(ids)), Product.status.in_(catalog.VISIBLE_STATUSES))
                )
            ).scalars().all()
            snapshots = {row.id: _product_snapshot(row) for row in rows}
            items = [snapshots[pid] for pid in ids if pid in snapshots]
    return {"items": items, "total": len(items)}


def _not_found():
    from app.shared.errors import DomainError

    return DomainError("MALL_PRODUCT_NOT_FOUND", "商品不存在", 404)


__all__ = [
    "add_favorite",
    "remove_favorite",
    "favorited_set",
    "list_favorites",
    "record_browse",
    "browse_history",
]
