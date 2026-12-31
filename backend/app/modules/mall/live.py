"""直播房间与直播商品。

微信小程序直播依赖商户资质；未配置时本模块只维护本地直播间资料与降级展示，
不伪造外部微信接口结果。
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select

from app.bootstrap.models import Product
from app.modules.mall.models import MallLiveGoods, MallLiveRoom
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.serialization import model_dict


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError as exc:
        raise DomainError("VALIDATION_ERROR", "直播时间格式不正确", 422) from exc
    return parsed.astimezone(UTC).replace(tzinfo=None) if parsed.tzinfo else parsed


async def list_rooms(*, admin: bool = False, limit: int = 20) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallLiveRoom)
        if not admin:
            stmt = stmt.where(MallLiveRoom.status == "on")
        rows = (
            await db.execute(
                stmt.order_by(MallLiveRoom.sort_order, MallLiveRoom.created_at.desc())
                .limit(max(1, min(limit, 100)))
            )
        ).scalars().all()
        result = []
        for row in rows:
            data = model_dict(row)
            goods_rows = (
                await db.execute(
                    select(MallLiveGoods)
                    .where(MallLiveGoods.room_id == row.id, MallLiveGoods.status == "on")
                    .order_by(MallLiveGoods.sort_order)
                )
            ).scalars().all()
            products = []
            for good in goods_rows:
                product = await db.get(Product, good.product_id)
                if product is None or (not admin and product.status == "draft"):
                    continue
                if not admin and product.status == "recycled":
                    continue
                products.append(
                    {
                        "id": product.id,
                        "title": product.title,
                        "image_url": product.image_url,
                        "price": float(product.min_price or product.price or 0),
                        "status": product.status,
                        "sort_order": good.sort_order,
                    }
                )
            data["products"] = products
            result.append(data)
        return result


async def get_room(room_id: str, *, admin: bool = False) -> dict[str, Any]:
    rooms = await list_rooms(admin=admin, limit=100)
    for room in rooms:
        if room["id"] == room_id:
            if not admin and room["status"] != "on":
                break
            return room
    raise DomainError("MALL_LIVE_ROOM_NOT_FOUND", "直播间不存在", 404)


async def save_room(payload: dict[str, Any], room_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallLiveRoom, room_id) if room_id else None
            if room_id and row is None:
                raise DomainError("MALL_LIVE_ROOM_NOT_FOUND", "直播间不存在", 404)
            title = str(payload.get("title") or (row.title if row else "")).strip()
            if not title:
                raise DomainError("VALIDATION_ERROR", "直播标题不能为空", 422)
            starts_at = _parse_dt(payload.get("starts_at")) if "starts_at" in payload else (row.starts_at if row else None)
            ends_at = _parse_dt(payload.get("ends_at")) if "ends_at" in payload else (row.ends_at if row else None)
            if starts_at and ends_at and ends_at <= starts_at:
                raise DomainError("VALIDATION_ERROR", "直播结束时间必须晚于开始时间", 422)
            if row is None:
                row = MallLiveRoom(title=title)
                db.add(row)
            row.title = title[:128]
            row.cover_url = str(payload.get("cover_url") or (row.cover_url if row else ""))[:512]
            row.room_id = str(payload.get("room_id") or (row.room_id if row else ""))[:128]
            row.room_url = str(payload.get("room_url") or (row.room_url if row else ""))[:512]
            row.anchor_name = str(payload.get("anchor_name") or (row.anchor_name if row else ""))[:64]
            row.starts_at = starts_at
            row.ends_at = ends_at
            row.status = str(payload.get("status") or row.status or "on")
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            await db.flush()
            if "product_ids" in payload:
                product_ids = payload.get("product_ids")
                if not isinstance(product_ids, list):
                    raise DomainError("VALIDATION_ERROR", "product_ids 必须为数组", 422)
                await db.execute(delete(MallLiveGoods).where(MallLiveGoods.room_id == row.id))
                seen: set[str] = set()
                for index, product_id in enumerate(product_ids[:100]):
                    pid = str(product_id or "")
                    if not pid or pid in seen:
                        continue
                    if await db.get(Product, pid) is None:
                        raise DomainError("MALL_PRODUCT_NOT_FOUND", "直播包含不存在的商品", 422)
                    seen.add(pid)
                    db.add(
                        MallLiveGoods(
                            room_id=row.id,
                            product_id=pid,
                            sort_order=index,
                        )
                    )
                await db.flush()
            return {"id": row.id, "title": row.title, "status": row.status}


async def delete_room(room_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallLiveRoom, room_id)
            if row is None:
                raise DomainError("MALL_LIVE_ROOM_NOT_FOUND", "直播间不存在", 404)
            await db.execute(delete(MallLiveGoods).where(MallLiveGoods.room_id == room_id))
            await db.delete(row)
            return {"id": room_id, "deleted": True}


__all__ = [
    "delete_room",
    "get_room",
    "list_rooms",
    "save_room",
]
