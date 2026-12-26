"""商城管理端集成测试：商品浏览量、商品删除守卫、SKU 增删改。

这些用例要跑真实数据库（MySQL），因此单独成文件，与 `test_mall.py` 的纯逻辑单测分开：
纯逻辑单测保证「秒级反馈」，本文件保证「数据库语义没跑偏」。

用例自造数据、用例结束自清理，不会污染演示数据。
"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import CartItem, Order, OrderItem, Product
from app.modules.mall import catalog, service
from app.modules.mall.models import ProductSku
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    """每个用例结束就释放连接池。

    pytest-asyncio 默认每个用例一个事件循环，而 SQLAlchemy 引擎是模块级单例，
    跨循环复用连接会抛 "Event loop is closed"。用例级 dispose 是最小改法。
    """
    yield
    await engine.dispose()


def _tag() -> str:
    return f"MALLTEST-{uuid.uuid4().hex[:10].upper()}"


async def _make_product(*, with_sku: bool = True) -> tuple[str, str]:
    """造一个测试商品，返回 (product_id, sku_id)。"""
    tag = _tag()
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=tag,
                title=f"商城管理端测试商品 {tag}",
                category="测试",
                price=Decimal("12.00"),
                min_price=Decimal("12.00"),
                stock=0,
                sales=0,
                views=0,
                status="draft",
                delivery_type="virtual",
            )
            db.add(product)
            await db.flush()
            sku_id = ""
            if with_sku:
                sku = ProductSku(
                    product_id=product.id,
                    code=f"{tag}-S1",
                    spec_text="标准",
                    price=Decimal("12.00"),
                    stock=3,
                    sold=0,
                    status="on",
                    sort_order=1,
                )
                db.add(sku)
                await db.flush()
                sku_id = sku.id
            product_id = product.id
    return product_id, sku_id


async def _cleanup(*, product_ids: list[str] | None = None, order_ids: list[str] | None = None) -> None:
    """清理测试造出来的数据。"""
    async with SessionLocal() as db:
        async with db.begin():
            if order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            if product_ids:
                await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(product_ids)))
                await db.execute(delete(CartItem).where(CartItem.product_id.in_(product_ids)))
                await db.execute(delete(Product).where(Product.id.in_(product_ids)))


@pytest.mark.asyncio
async def test_product_detail_increments_views():
    """用户端商品详情每次访问浏览量 +1。"""
    product_id, _ = await _make_product()
    try:
        first = await catalog.product_detail(product_id)
        second = await catalog.product_detail(product_id)
        assert first["views"] == 1
        assert second["views"] == 2
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_view_token_deduplicates_views():
    """同一 view_token 只计一次浏览（前端 StrictMode 会把请求跑两遍）。"""
    product_id, _ = await _make_product()
    token = f"tok-{uuid.uuid4().hex[:12]}"
    try:
        first = await catalog.product_detail(product_id, view_token=token)
        second = await catalog.product_detail(product_id, view_token=token)
        assert first["views"] == 1
        assert second["views"] == 1
        third = await catalog.product_detail(product_id, view_token=f"{token}-b")
        assert third["views"] == 2
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_admin_detail_does_not_count_views():
    """管理端看详情不计数，否则运营自己刷新就把数据刷脏。"""
    product_id, _ = await _make_product()
    try:
        detail = await catalog.admin_product_detail(product_id)
        assert detail["views"] == 0
        again = await catalog.admin_product_detail(product_id)
        assert again["views"] == 0
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_admin_detail_returns_all_status_skus():
    """管理端详情要能看到下架/草稿状态的规格，用户端只看得到在售。"""
    product_id, _ = await _make_product()
    try:
        async with SessionLocal() as db:
            async with db.begin():
                db.add(
                    ProductSku(
                        product_id=product_id,
                        code=f"{_tag()}-OFF",
                        spec_text="下架规格",
                        price=Decimal("20.00"),
                        stock=1,
                        sold=0,
                        status="off",
                        sort_order=2,
                    )
                )
        admin = await catalog.admin_product_detail(product_id)
        assert len(admin["skus"]) == 2
        user = await catalog.product_detail(product_id)
        assert len(user["skus"]) == 1
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_delete_product_removes_skus_and_cart_rows():
    """无成交记录的商品可以物理删除，规格与购物车行一并清掉。"""
    product_id, sku_id = await _make_product()
    try:
        async with SessionLocal() as db:
            async with db.begin():
                db.add(
                    CartItem(
                        account_id="malltest-user",
                        product_id=product_id,
                        sku_id=sku_id,
                        quantity=1,
                        selected=True,
                        added_price=Decimal("12.00"),
                    )
                )
        result = await service.delete_product(product_id)
        assert result["removed"] is True
        async with SessionLocal() as db:
            assert await db.get(Product, product_id) is None
            assert await db.get(ProductSku, sku_id) is None
            cart_rows = (
                await db.execute(select(CartItem.id).where(CartItem.product_id == product_id))
            ).scalars().all()
            assert cart_rows == []
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_delete_product_with_orders_is_rejected():
    """有成交记录的商品不能删，返回 409 提示改用下架。"""
    product_id, sku_id = await _make_product()
    order_id = f"ord-{uuid.uuid4().hex[:12]}"
    try:
        async with SessionLocal() as db:
            async with db.begin():
                db.add(
                    Order(
                        order_no=f"NO-{uuid.uuid4().hex[:12]}",
                        account_id="malltest-user",
                        status="paid",
                        total_amount=Decimal("12.00"),
                        pay_amount=Decimal("12.00"),
                    )
                )
                await db.flush()
                db.add(
                    OrderItem(
                        order_id=order_id,
                        product_id=product_id,
                        sku_id=sku_id,
                        title="商城管理端测试商品",
                        price=Decimal("12.00"),
                        quantity=1,
                        subtotal=Decimal("12.00"),
                    )
                )
        with pytest.raises(DomainError) as exc:
            await service.delete_product(product_id)
        assert exc.value.code == "MALL_PRODUCT_HAS_ORDERS"
        assert exc.value.status == 409
        async with SessionLocal() as db:
            assert await db.get(Product, product_id) is not None
    finally:
        await _cleanup(product_ids=[product_id], order_ids=[order_id])


@pytest.mark.asyncio
async def test_delete_missing_product_raises_not_found():
    with pytest.raises(DomainError) as exc:
        await service.delete_product("prd-not-exist")
    assert exc.value.code == "MALL_PRODUCT_NOT_FOUND"


@pytest.mark.asyncio
async def test_create_sku_syncs_product_aggregate():
    """新增规格后 SPU 的最低价与汇总库存要跟着变，否则列表页展示价是旧的。"""
    product_id, _ = await _make_product(with_sku=False)
    try:
        sku = await service.create_sku(
            product_id,
            {"code": _tag(), "spec_text": "大杯", "price": 25.5, "stock": 7},
        )
        assert sku["price"] == 25.5
        assert sku["stock"] == 7
        detail = await catalog.admin_product_detail(product_id)
        assert detail["min_price"] == 25.5
        assert detail["stock"] == 7
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_create_sku_rejects_duplicated_code():
    product_id, sku_id = await _make_product()
    try:
        async with SessionLocal() as db:
            row = await db.get(ProductSku, sku_id)
            code = row.code
        with pytest.raises(DomainError) as exc:
            await service.create_sku(product_id, {"code": code, "price": 1, "stock": 1})
        assert exc.value.code == "MALL_SKU_CODE_DUPLICATED"
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_update_sku_changes_price_and_stock():
    product_id, sku_id = await _make_product()
    try:
        updated = await service.update_sku(sku_id, {"price": 30.0, "stock": 9, "spec_text": "加大"})
        assert updated["price"] == 30.0
        assert updated["stock"] == 9
        assert updated["spec_text"] == "加大"
        detail = await catalog.admin_product_detail(product_id)
        assert detail["min_price"] == 30.0
        assert detail["stock"] == 9
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_update_sku_rejects_empty_code():
    _, sku_id = await _make_product()
    try:
        with pytest.raises(DomainError) as exc:
            await service.update_sku(sku_id, {"code": "  "})
        assert exc.value.code == "VALIDATION_ERROR"
    finally:
        await _cleanup()


@pytest.mark.asyncio
async def test_delete_sku_with_sales_is_rejected():
    """有成交的规格不能删，历史订单要对得上账，只能下架。"""
    product_id, sku_id = await _make_product()
    try:
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(ProductSku, sku_id)
                row.sold = 3
        with pytest.raises(DomainError) as exc:
            await service.delete_sku(sku_id)
        assert exc.value.code == "MALL_SKU_HAS_SALES"
        assert exc.value.status == 409
        async with SessionLocal() as db:
            assert await db.get(ProductSku, sku_id) is not None
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_delete_sku_removes_row_and_resyncs_aggregate():
    product_id, sku_id = await _make_product()
    try:
        result = await service.delete_sku(sku_id)
        assert result["removed"] is True
        async with SessionLocal() as db:
            assert await db.get(ProductSku, sku_id) is None
        detail = await catalog.admin_product_detail(product_id)
        assert detail["skus"] == []
        assert detail["stock"] == 0
    finally:
        await _cleanup(product_ids=[product_id])


@pytest.mark.asyncio
async def test_list_products_supports_views_sort():
    """列表支持按浏览量排序，运营才能找出「高浏览低购买」的商品。"""
    product_id, _ = await _make_product()
    try:
        await catalog.product_detail(product_id)
        await catalog.product_detail(product_id)
        result = await catalog.list_products(sort="views", include_off=True, page_size=50)
        ids = [item["id"] for item in result["items"]]
        assert product_id in ids
        assert result["items"][0]["views"] >= 2
    finally:
        await _cleanup(product_ids=[product_id])
