"""P0 商城×AI 双域联动集成测试：检索式推荐、客服订单工具、对话式下单、商品评价。

跑真实 MySQL + Redis + MongoDB；用例自造数据并自清理。
覆盖契约：
- modules/mall/search：关键字命中 + float 价格统一商品卡；
- modules/service/mall_tools：只读归属校验（他人订单查不到）、JSON 可序列化；
- sales.quick_order：越权 403、幂等、订单卡回写销售会话（Mongo）；
- modules/mall/review：完成订单可评、重复评价 409、评分聚合回写 SPU、审核流转。
"""

from __future__ import annotations

import json
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Account, Order, OrderItem, Product
from app.modules.mall import review, states
from app.modules.mall.models import MallReview, ProductSku
from app.modules.mall.search import product_card, search_products
from app.modules.sales import service as sales_service
from app.modules.service import mall_tools
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"AI-{uuid.uuid4().hex[:10].upper()}"


async def _make_account(tag: str, username: str = "u") -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"ai_{username}_{tag}_{uuid.uuid4().hex[:6]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name=f"AI联动测试-{username}",
            )
            db.add(account)
            await db.flush()
            return account


async def _make_product(tag: str, title: str, price: str = "199.00", stock: int = 5) -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=f"SKU-{tag}-{uuid.uuid4().hex[:6]}",
                title=title,
                subtitle=f"{title}副标题",
                price=Decimal(price),
                min_price=Decimal(price),
                stock=stock,
                status="on",
                delivery_type="virtual",
                description=f"{title}的详细描述",
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(product_id=product.id, code=f"CODE-{tag}-{uuid.uuid4().hex[:6]}", spec_text="标准版", price=Decimal(price), stock=stock)
            db.add(sku)
            await db.flush()
            return product.id, sku.id


async def _make_completed_order(account_id: str, product_id: str, sku_id: str) -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            order = Order(
                order_no=f"SO{uuid.uuid4().hex[:12].upper()}",
                account_id=account_id,
                status=states.ORDER_COMPLETED,
                total_amount=Decimal("199.00"),
                pay_amount=Decimal("199.00"),
                pay_method="mock",
                paid_at=utcnow(),
                completed_at=utcnow(),
            )
            db.add(order)
            await db.flush()
            item = OrderItem(order_id=order.id, product_id=product_id, sku_id=sku_id, title="P", price=Decimal("199.00"), quantity=1, subtotal=Decimal("199.00"))
            db.add(item)
            await db.flush()
            return order.id, item.id


async def _cleanup(*account_ids: str, product_ids: list[str] | None = None):
    async with SessionLocal() as db:
        for account_id in account_ids:
            orders = (await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all()
            if orders:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(orders)))
                await db.execute(delete(MallReview).where(MallReview.order_id.in_(orders)))
                await db.execute(delete(Order).where(Order.id.in_(orders)))
        if product_ids:
            await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(product_ids)))
            await db.execute(delete(Product).where(Product.id.in_(product_ids)))
        await db.commit()


class TestSearchProducts:
    async def test_keyword_hit_returns_float_card(self) -> None:
        tag = _tag()
        pid, _sku = await _make_product(tag, f"降噪耳机{tag}")
        try:
            cards = await search_products(f"降噪耳机{tag}", limit=4)
            assert cards and cards[0]["id"] == pid
            assert cards[0]["kind"] == "product"
            assert isinstance(cards[0]["price"], float)
            assert cards[0]["product_url"].endswith(pid)
            json.dumps(cards)  # 卡片必须直接可 JSON 序列化（防 Decimal 回归）
        finally:
            await _cleanup(product_ids=[pid])

    async def test_no_match_returns_empty(self) -> None:
        cards = await search_products(f"不存在的商品关键字{_tag()}", limit=4)
        assert cards == []

    def test_product_card_float_price(self) -> None:
        class _P:
            id = "p1"
            title = "t"
            subtitle = ""
            min_price = Decimal("12.50")
            price = Decimal("12.50")
            stock = 3
            sales = 1
            image_url = ""
            delivery_type = "virtual"

        card = product_card(_P())
        assert card["price"] == 12.5 and isinstance(card["price"], float)


class TestMallTools:
    async def test_order_card_scoped_to_owner(self) -> None:
        tag = _tag()
        owner = await _make_account(tag, "owner")
        other = await _make_account(tag, "other")
        pid, sku_id = await _make_product(tag, f"工具订单商品{tag}")
        order_id, _item = await _make_completed_order(owner.id, pid, sku_id)
        try:
            card = await mall_tools.order_status_card(owner.id)
            assert card and card["order_no"]
            assert card["status"] == "completed"
            assert card["status_label"] == "已完成"
            json.dumps(card)
            # 他人视角查不到任何订单
            assert await mall_tools.order_status_card(other.id) is None
        finally:
            await _cleanup(owner.id, other.id, product_ids=[pid])

    async def test_refund_card_only_when_refunded(self) -> None:
        tag = _tag()
        owner = await _make_account(tag, "refund")
        pid, sku_id = await _make_product(tag, f"退款商品{tag}")
        order_id, _item = await _make_completed_order(owner.id, pid, sku_id)
        try:
            assert await mall_tools.refund_progress_card(owner.id) is None
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)
                order.status = states.ORDER_REFUNDED
                await db.commit()
            card = await mall_tools.refund_progress_card(owner.id)
            assert card and card["kind"] == "refund"
            json.dumps(card)
        finally:
            await _cleanup(owner.id, product_ids=[pid])

    def test_wants_order_lookup(self) -> None:
        assert mall_tools.wants_order_lookup("我的订单到哪了", "general")
        assert mall_tools.wants_order_lookup("退款什么时候到账", "refund")
        assert not mall_tools.wants_order_lookup("有什么新品推荐", "product")


class TestQuickOrder:
    async def test_quick_order_writes_order_card_to_thread(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"会话下单商品{tag}", price="88.00", stock=3)
        thread_id = f"customer:{account.id}"
        try:
            result = await sales_service.quick_order(account, thread_id, {"sku_id": sku_id, "quantity": 2, "request_id": f"qko-{tag}"})
            assert result["order"]["status"] in {"paid", "created", "completed"}
            assert result["order"]["source"] == "sales_chat"
            message = result["message"]
            assert message["type"] == "system" and message["thread_id"] == thread_id
            card = message["cards"][0]
            assert card["kind"] == "order" and card["order_no"] == result["order"]["order_no"]
            assert card["pay_url"].endswith(result["order"]["id"])
            json.dumps(message)
            # 库存已按数量扣减
            async with SessionLocal() as db:
                sku = await db.get(ProductSku, sku_id)
                assert sku.stock == 1
            # 幂等：同一 request_id 重放不产生第二张订单
            replay = await sales_service.quick_order(account, thread_id, {"sku_id": sku_id, "quantity": 2, "request_id": f"qko-{tag}"})
            assert replay["idempotent"] is True
            async with SessionLocal() as db:
                sku = await db.get(ProductSku, sku_id)
                assert sku.stock == 1
        finally:
            from app.shared.mongo import collection

            await collection("sales_messages").delete_many({"thread_id": thread_id})
            await collection("conversations").delete_many({"thread_id": thread_id})
            await _cleanup(account.id, product_ids=[pid])

    async def test_quick_order_forbidden_on_other_thread(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        other = await _make_account(tag, "other")
        try:
            with pytest.raises(DomainError) as exc:
                await sales_service.quick_order(account, f"customer:{other.id}", {"product_id": "x"})
            assert exc.value.status == 403
        finally:
            await _cleanup(account.id, other.id)


class TestReview:
    async def test_create_review_and_aggregate(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"评价商品{tag}")
        order_id, item_id = await _make_completed_order(account.id, pid, sku_id)
        try:
            data = await review.create_review(account.id, order_id, {"order_item_id": item_id, "rating": 4, "content": "质量不错，客服响应快"})
            assert data["status"] == "visible"
            listing = await review.list_product_reviews(pid)
            assert listing["total"] == 1
            assert listing["summary"]["avg_rating"] == 4.0
            assert listing["summary"]["review_count"] == 1
            assert listing["summary"]["distribution"]["4"] == 1
            # 重复评价 409
            with pytest.raises(DomainError) as exc:
                await review.create_review(account.id, order_id, {"order_item_id": item_id, "rating": 5, "content": "再次评价"})
            assert exc.value.code == "MALL_REVIEW_DUPLICATE" and exc.value.status == 409
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_review_requires_completed_order(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"未成交商品{tag}")
        order_id, item_id = await _make_completed_order(account.id, pid, sku_id)
        try:
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)
                order.status = states.ORDER_PAID
                await db.commit()
            with pytest.raises(DomainError) as exc:
                await review.create_review(account.id, order_id, {"order_item_id": item_id, "rating": 5, "content": "x"})
            assert exc.value.code == "MALL_ORDER_NOT_REVIEWABLE"
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_moderate_review_flow(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"审核商品{tag}")
        order_id, item_id = await _make_completed_order(account.id, pid, sku_id)
        try:
            data = await review.create_review(account.id, order_id, {"order_item_id": item_id, "rating": 5, "content": "非常好"})
            rid = data["id"]
            hidden = await review.moderate_review(rid, "hide")
            assert hidden["status"] == "hidden"
            listing = await review.list_product_reviews(pid)
            assert listing["total"] == 0 and listing["summary"]["review_count"] == 0
            shown = await review.moderate_review(rid, "show", reply="感谢支持")
            assert shown["status"] == "visible" and shown["reply"] == "感谢支持"
            listing = await review.list_product_reviews(pid)
            assert listing["total"] == 1 and listing["summary"]["review_count"] == 1
            with pytest.raises(DomainError):
                await review.moderate_review(rid, "invalid_action")
        finally:
            await _cleanup(account.id, product_ids=[pid])
