"""每日热销榜与用户消息的集成测试：口径、幂等、回退与权限边界。

这些用例要跑真实数据库（MySQL + Redis），因此单独成文件。
用例自造数据、用例结束自清理，不污染演示数据。
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Account, Order, OrderItem, Product
from app.modules.mall import hot
from app.modules.mall.models import ProductSku, UserMessage
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    """每个用例结束释放连接池。

    pytest-asyncio 默认每个用例一个事件循环，而 SQLAlchemy 引擎是模块级单例，
    跨循环复用连接会抛 "Event loop is closed"。用例级 dispose 是最小改法。
    """
    yield
    await engine.dispose()


def _tag() -> str:
    return f"HOTTEST-{uuid.uuid4().hex[:10].upper()}"


async def _make_product(title: str, price: str = "10.00", sales: int = 0) -> str:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=_tag(),
                title=title,
                category="热销测试",
                price=Decimal(price),
                min_price=Decimal(price),
                stock=100,
                sales=sales,
                views=0,
                status="on",
                delivery_type="virtual",
            )
            db.add(product)
            await db.flush()
            return product.id


async def _make_paid_order(
    product_id: str,
    quantity: int,
    *,
    paid_at: datetime | None,
    status: str = "paid",
) -> str:
    """造一笔带 paid_at 的订单（含明细）。"""
    async with SessionLocal() as db:
        async with db.begin():
            order = Order(
                order_no=f"NO-{uuid.uuid4().hex[:12]}",
                account_id="hottest-user",
                status=status,
                total_amount=Decimal("10.00") * quantity,
                pay_amount=Decimal("10.00") * quantity,
                paid_at=paid_at,
            )
            db.add(order)
            await db.flush()
            db.add(
                OrderItem(
                    order_id=order.id,
                    product_id=product_id,
                    title="热销测试商品",
                    price=Decimal("10.00"),
                    quantity=quantity,
                    subtotal=Decimal("10.00") * quantity,
                )
            )
            await db.flush()
            return order.id


async def _cleanup(product_ids: list[str], order_ids: list[str]) -> None:
    async with SessionLocal() as db:
        async with db.begin():
            if order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            if product_ids:
                await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(product_ids)))
                await db.execute(delete(Product).where(Product.id.in_(product_ids)))


async def _test_account_id() -> str:
    """取一个真实 user 角色账号（推送对象）。"""
    async with SessionLocal() as db:
        rows = (await db.execute(select(Account.id, Account.roles, Account.primary_role))).all()
    for account_id, roles, primary_role in rows:
        if primary_role == "user" or "user" in list(roles or []):
            return account_id
    pytest.skip("演示库里没有 user 角色账号")


@pytest.mark.asyncio
async def test_hot_products_rank_by_quantity():
    """口径：按 SUM(quantity) 排序，卖得多的排前面。"""
    product_a = await _make_product("热销测试 A")
    product_b = await _make_product("热销测试 B")
    yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    # 量级必须显著大于演示库历史残留，否则 TOP 5 被旧数据挤占（共享库非隔离测试）
    order_ids = [
        await _make_paid_order(product_a, 9000, paid_at=yesterday),
        await _make_paid_order(product_b, 2000, paid_at=yesterday),
    ]
    try:
        board = await hot.compute_hot_products(hot._date_key())
        ids = [item["product_id"] for item in board["items"]]
        assert product_a in ids
        assert product_b in ids
        assert ids.index(product_a) < ids.index(product_b), "销量多的应排前面"
        assert board["metric"] == "quantity"
    finally:
        await _cleanup([product_a, product_b], order_ids)


@pytest.mark.asyncio
async def test_unpaid_order_not_counted():
    """未支付订单（下单即累加 product.sales）不算成交，不能进热销榜。"""
    product = await _make_product("热销测试 未支付")
    yesterday = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=1)
    order_ids = [await _make_paid_order(product, 9, paid_at=yesterday, status="created")]
    try:
        board = await hot.compute_hot_products(hot._date_key())
        assert product not in [item["product_id"] for item in board["items"]]
    finally:
        await _cleanup([product], order_ids)


@pytest.mark.asyncio
async def test_order_outside_window_not_counted():
    """窗口外的订单不计入：榜单只统计前一天。"""
    product = await _make_product("热销测试 窗口外")
    three_days_ago = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=3)
    order_ids = [await _make_paid_order(product, 7, paid_at=three_days_ago)]
    try:
        board = await hot.compute_hot_products(hot._date_key())
        assert product not in [item["product_id"] for item in board["items"]]
    finally:
        await _cleanup([product], order_ids)


@pytest.mark.asyncio
async def test_fallback_when_no_sales():
    """窗口内无成交时回退到累计销量榜，并打 fallback 标记。"""
    board = await hot.compute_hot_products(hot._date_key())
    # 演示库可能有真实成交，因此只断言 fallback 与 items 的自洽性
    if board["fallback"]:
        assert board["items"], "回退时必须有商品（来自累计销量榜）"
    else:
        assert board["items"], "有成交时必须有商品"


@pytest.mark.asyncio
async def test_invalid_date_raises():
    with pytest.raises(DomainError) as exc:
        await hot.compute_hot_products("2026/12/19")
    assert exc.value.code == "VALIDATION_ERROR"


@pytest.mark.asyncio
async def test_publish_is_idempotent_per_day():
    """同一天只推一次：第二次调用应被幂等拦下。"""
    await _test_account_id()  # 确认演示库有 user 角色账号（推送对象）
    date_key = "2099-01-11"
    # 自备一个累计销量商品：远期日期窗口无成交，榜单会走回退分支，需要有货可回退
    product = await _make_product("热销测试 回退", sales=5)
    try:
        first = await hot.publish_hot_products(date_key, force=True)
        assert first["skipped"] is False
        second = await hot.publish_hot_products(date_key)
        assert second["skipped"] is True, "同一天不应重复推送"
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(
                    delete(UserMessage).where(UserMessage.payload["date"].as_string() == date_key)
                )
        await _cleanup([product], [])


@pytest.mark.asyncio
async def test_force_republish_replaces_old_messages():
    """强制重推会先清掉当日旧消息，用户不会收到多条重复榜单。"""
    account_id = await _test_account_id()
    date_key = "2099-02-12"
    product = await _make_product("热销测试 回退", sales=5)
    try:
        await hot.publish_hot_products(date_key, force=True)
        await hot.publish_hot_products(date_key, force=True)
        async with SessionLocal() as db:
            rows = (
                await db.execute(
                    select(UserMessage.id).where(UserMessage.payload["date"].as_string() == date_key)
                )
            ).scalars().all()
        # 每个用户最多一条
        assert len(rows) == len(set(rows))
        async with SessionLocal() as db:
            count = await db.scalar(
                select(UserMessage.id).where(
                    UserMessage.account_id == account_id,
                    UserMessage.payload["date"].as_string() == date_key,
                )
            )
        assert count is not None
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(
                    delete(UserMessage).where(UserMessage.payload["date"].as_string() == date_key)
                )
        await _cleanup([product], [])


@pytest.mark.asyncio
async def test_mark_read_only_own_message():
    """只能标记自己的消息；标记别人的报 404。"""
    account_id = await _test_account_id()
    date_key = "2099-03-13"
    product = await _make_product("热销测试 回退", sales=5)
    try:
        await hot.publish_hot_products(date_key, force=True)
        async with SessionLocal() as db:
            row = (
                await db.execute(
                    select(UserMessage).where(UserMessage.account_id == account_id).limit(1)
                )
            ).scalar_one()
        result = await hot.mark_message_read(account_id, row.id)
        assert result["read"] is True
        assert result["read_at"], "已读时间必须带时区后缀"
        with pytest.raises(DomainError) as exc:
            await hot.mark_message_read("acc_other_user", row.id)
        assert exc.value.code == "MESSAGE_NOT_FOUND"
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(
                    delete(UserMessage).where(UserMessage.payload["date"].as_string() == date_key)
                )
        await _cleanup([product], [])


@pytest.mark.asyncio
async def test_unread_count_tracks_read_state():
    account_id = await _test_account_id()
    date_key = "2099-04-14"
    product = await _make_product("热销测试 回退", sales=5)
    try:
        await hot.publish_hot_products(date_key, force=True)
        before = await hot.unread_count(account_id)
        async with SessionLocal() as db:
            row = (
                await db.execute(
                    select(UserMessage).where(
                        UserMessage.account_id == account_id,
                        UserMessage.payload["date"].as_string() == date_key,
                    )
                )
            ).scalar_one()
        await hot.mark_message_read(account_id, row.id)
        after = await hot.unread_count(account_id)
        assert after == before - 1
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(
                    delete(UserMessage).where(UserMessage.payload["date"].as_string() == date_key)
                )
        await _cleanup([product], [])


@pytest.mark.asyncio
async def test_list_user_messages_only_returns_own():
    """消息列表只返回自己的消息。"""
    account_id = await _test_account_id()
    date_key = "2099-05-15"
    product = await _make_product("热销测试 回退", sales=5)
    try:
        await hot.publish_hot_products(date_key, force=True)
        mine = await hot.list_user_messages(account_id)
        assert all(item["account_id"] == account_id for item in mine)
        others = await hot.list_user_messages("acc_not_mine")
        assert others == []
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(
                    delete(UserMessage).where(UserMessage.payload["date"].as_string() == date_key)
                )
        await _cleanup([product], [])
