"""每日热销商品榜计算与推送。

口径
----
「前一天销售最好的商品」= 昨日**已支付或已完成**订单的明细，按 `SUM(order_item.quantity)` 聚合取 TOP N。

为什么不能用 `product.sales`：那列在下单时就累加（`checkout.create_order` 扣库存同时加销量），
订单此时还是 `created` 未支付，退款时才回退。直接拿它当日榜会把「下单未付款」算成热销。

回退
----
昨日无成交时（冷启动 / 演示库）榜单为空，此时回退到「累计销量 TOP N」并标记 `fallback: true`，
前端据此显示「暂无昨日成交，以下为热销榜」。

幂等
----
定时任务每 `scheduler_interval` 秒跑一遍，必须自己判「今日是否已生成」。
主判定用 Redis 键 `hot:product:{YYYY-MM-DD}`（TTL 7 天）；Redis 不可用时降级为查数据库。
"""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select, update

from app.bootstrap.models import Order, OrderItem, Product
from app.modules.mall import notify
from app.modules.mall.models import UserMessage
from app.shared.db import SessionLocal, utcnow
from app.shared.errors import DomainError
from app.shared.redis_client import redis_client
from app.shared.serialization import model_dict
from app.shared.ws import manager, ws_event

logger = logging.getLogger("salebot.mall.hot")

# 榜单条数
HOT_LIMIT = 5
# Redis 幂等键存活时间（7 天）
IDEMPOTENT_TTL_SECONDS = 7 * 24 * 3600
# 统计口径标识：按销量
METRIC = "quantity"
# 已支付或已完成才算成交
COUNTED_STATUSES = ("paid", "completed")


def _date_key(moment: datetime | None = None) -> str:
    """榜单归属日期（UTC）。"""
    return (moment or datetime.now(UTC)).strftime("%Y-%m-%d")


def _window(date_key: str) -> tuple[datetime, datetime]:
    """某日的前一日窗口：[00:00, 次日 00:00)，UTC 基准。

    `date_key` 是「被统计的那一天」，窗口统计的是它的前一天。
    """
    try:
        day = datetime.strptime(date_key, "%Y-%m-%d").replace(tzinfo=UTC)
    except ValueError as exc:
        raise DomainError("VALIDATION_ERROR", "日期格式应为 YYYY-MM-DD", 422) from exc
    end = day.replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=1)
    return start.replace(tzinfo=None), end.replace(tzinfo=None)


async def compute_hot_products(date_key: str, limit: int = HOT_LIMIT) -> dict[str, Any]:
    """计算指定日期对应的「前一日热销榜」。

    返回 `{"items": [...], "metric": "quantity", "fallback": bool, "window": {...}}`。
    """
    start, end = _window(date_key)
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(
                    OrderItem.product_id,
                    func.sum(OrderItem.quantity).label("sold"),
                    func.sum(OrderItem.subtotal).label("amount"),
                )
                .join(Order, Order.id == OrderItem.order_id)
                .where(
                    Order.status.in_(COUNTED_STATUSES),
                    Order.paid_at.is_not(None),
                    Order.paid_at >= start,
                    Order.paid_at < end,
                    OrderItem.product_id != "",
                )
                .group_by(OrderItem.product_id)
                .order_by(func.sum(OrderItem.quantity).desc())
                .limit(limit)
            )
        ).all()

        items: list[dict[str, Any]] = []
        for product_id, sold, amount in rows:
            product = await db.get(Product, product_id)
            if not product:
                continue
            items.append(
                {
                    "product_id": product.id,
                    "title": product.title,
                    "price": float(product.price or 0),
                    "image_url": product.image_url or "",
                    "category": product.category or "",
                    "sold": int(sold or 0),
                    "amount": float(amount or 0),
                    "stock": product.stock or 0,
                }
            )

        fallback = False
        if not items:
            # 昨日无成交 → 回退到累计销量榜
            fallback = True
            fallback_rows = (
                await db.execute(
                    select(Product)
                    .where(Product.status == "on", Product.sales > 0)
                    .order_by(Product.sales.desc())
                    .limit(limit)
                )
            ).scalars().all()
            items = [
                {
                    "product_id": row.id,
                    "title": row.title,
                    "price": float(row.price or 0),
                    "image_url": row.image_url or "",
                    "category": row.category or "",
                    "sold": row.sales or 0,
                    "amount": 0.0,
                    "stock": row.stock or 0,
                }
                for row in fallback_rows
            ]

    return {
        "items": items,
        "metric": METRIC,
        "fallback": fallback,
        "date": date_key,
        "window": {"start": start.isoformat(), "end": end.isoformat()},
    }


async def _already_published(date_key: str) -> bool:
    """今日是否已生成过。Redis 优先，不可用时查库。"""
    key = f"hot:product:{date_key}"
    try:
        if await redis_client.exists(key):
            return True
    except Exception as exc:  # noqa: BLE001 —— Redis 挂掉不能阻塞推送，降级查库
        logger.warning("hot product redis check failed: %s", exc)
    async with SessionLocal() as db:
        count = await db.scalar(
            select(func.count())
            .select_from(UserMessage)
            .where(
                UserMessage.kind == "hot_product",
                UserMessage.payload["date"].as_string() == date_key,
            )
        )
    return int(count or 0) > 0


async def _mark_published(date_key: str) -> None:
    try:
        await redis_client.set(f"hot:product:{date_key}", "1", ex=IDEMPOTENT_TTL_SECONDS)
    except Exception as exc:  # noqa: BLE001 —— 幂等主判定有库兜底，Redis 只是加速
        logger.warning("hot product redis mark failed: %s", exc)


async def publish_hot_products(date_key: str = "", *, force: bool = False) -> dict[str, Any]:
    """生成并推送昨日热销榜。

    幂等：同一天只推一次（除非 `force=True`，管理端手动触发用）。
    """
    date_key = date_key or _date_key()
    if not force and await _already_published(date_key):
        return {"date": date_key, "skipped": True, "published": 0}

    board = await compute_hot_products(date_key)
    if not board["items"]:
        return {"date": date_key, "skipped": True, "published": 0, "reason": "no_items"}

    title = "昨日热销榜" if not board["fallback"] else "热销推荐"
    content = (
        f"昨日销量领先的 {len(board['items'])} 件商品，为你精选。"
        if not board["fallback"]
        else "昨日暂无成交记录，先看看累计热销商品。"
    )
    now = utcnow()
    # 先取推送对象再开事务：账号枚举要单独一个会话，不能在写事务里嵌套查询
    account_ids = await notify.user_account_ids()

    published = 0
    async with SessionLocal() as db:
        async with db.begin():
            if force:
                # 强制重推时先清掉当日旧推送，避免同一用户收到多条重复榜单
                await db.execute(
                    delete(UserMessage).where(
                        UserMessage.kind == "hot_product",
                        UserMessage.payload["date"].as_string() == date_key,
                    )
                )
            for account_id in account_ids:
                db.add(
                    UserMessage(
                        account_id=account_id,
                        category="promotion",
                        kind="hot_product",
                        title=title,
                        content=content,
                        payload={**board, "date": date_key},
                        status="published",
                        published_at=now,
                    )
                )
                published += 1
            await db.flush()
            rows = (
                await db.execute(
                    select(UserMessage.id, UserMessage.account_id)
                    .where(
                        UserMessage.kind == "hot_product",
                        UserMessage.payload["date"].as_string() == date_key,
                    )
                )
            ).all()

    await _mark_published(date_key)

    # 定向推送给在线用户（离线用户下次进消息页能拉到）
    for message_id, account_id in rows:
        await manager.send_account(
            account_id,
            ws_event(
                "message.pushed",
                domain="user",
                data={
                    "message_id": message_id,
                    "category": "promotion",
                    "kind": "hot_product",
                    "title": title,
                    "content": content,
                    "payload": board,
                },
            ),
        )

    return {"date": date_key, "skipped": False, "published": published, "items": len(board["items"])}


async def daily_hot_products() -> dict[str, Any]:
    """定时任务入口：每天生成一次昨日热销榜。"""
    today = _date_key()
    result = await publish_hot_products(today)
    # 榜单归属「今天推送昨天」，因此窗口统计的是 date_key 的前一天
    return result


async def current_hot_products() -> dict[str, Any]:
    """当前生效的热销榜（最近一次生成的结果）。

    优先读今天这一批已推送消息的 payload；没有则即时计算一次。
    """
    date_key = _date_key()
    async with SessionLocal() as db:
        row = (
            await db.execute(
                select(UserMessage.payload)
                .where(
                    UserMessage.kind == "hot_product",
                    UserMessage.payload["date"].as_string() == date_key,
                )
                .order_by(UserMessage.published_at.desc())
                .limit(1)
            )
        ).scalar()
    if row:
        return row
    return await compute_hot_products(date_key)


async def list_user_messages(
    account_id: str,
    *,
    limit: int = 20,
    only_unread: bool = False,
    category: str = "",
    before: str = "",
    paged: bool = False,
) -> Any:
    """某个用户的站内消息列表（默认返回列表；paged=True 时返回游标分页结构）。"""
    async with SessionLocal() as db:
        stmt = select(UserMessage).where(UserMessage.account_id == account_id, UserMessage.status == "published")
        if category:
            stmt = stmt.where(UserMessage.category == category)
        if only_unread:
            stmt = stmt.where(UserMessage.read_at.is_(None))
        if before:
            cursor_row = await db.get(UserMessage, before)
            if cursor_row and cursor_row.account_id == account_id and cursor_row.published_at:
                stmt = stmt.where(UserMessage.published_at < cursor_row.published_at)
        rows = (
            await db.execute(
                stmt.order_by(UserMessage.published_at.desc(), UserMessage.created_at.desc()).limit(limit + 1 if paged else limit)
            )
        ).scalars().all()
        if not paged:
            return [{**model_dict(row), "read": row.read_at is not None} for row in rows]
        has_more = len(rows) > limit
        page = rows[:limit]
        return {
            "items": [{**model_dict(row), "read": row.read_at is not None} for row in page],
            "has_more": has_more,
            "next_cursor": page[-1].id if has_more and page else "",
        }


async def mark_category_read(account_id: str, category: str) -> dict[str, Any]:
    """将某类站内消息全部标记为已读。"""
    async with SessionLocal() as db:
        result = await db.execute(
            update(UserMessage)
            .where(
                UserMessage.account_id == account_id,
                UserMessage.category == category,
                UserMessage.status == "published",
                UserMessage.read_at.is_(None),
            )
            .values(read_at=utcnow())
        )
        await db.commit()
        return {"category": category, "updated": int(result.rowcount or 0)}


async def mark_message_read(account_id: str, message_id: str) -> dict[str, Any]:
    """标记某条消息已读（只允许标记自己的消息）。"""
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(UserMessage, message_id)
            if not row or row.account_id != account_id:
                raise DomainError("MESSAGE_NOT_FOUND", "消息不存在", 404)
            if row.read_at is None:
                row.read_at = utcnow()
            await db.flush()
            return {"id": message_id, "read": True, "read_at": model_dict(row)["read_at"]}


async def unread_count(account_id: str) -> int:
    """未读消息数。"""
    async with SessionLocal() as db:
        count = await db.scalar(
            select(func.count())
            .select_from(UserMessage)
            .where(
                UserMessage.account_id == account_id,
                UserMessage.status == "published",
                UserMessage.read_at.is_(None),
            )
        )
    return int(count or 0)


__all__ = [
    "HOT_LIMIT",
    "METRIC",
    "compute_hot_products",
    "current_hot_products",
    "daily_hot_products",
    "list_user_messages",
    "mark_category_read",
    "mark_message_read",
    "publish_hot_products",
    "unread_count",
]
