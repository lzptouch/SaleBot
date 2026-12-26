"""P1 迭代一集成测试：商品收藏/浏览足迹 + 秒杀场次（独立活动库存）。

跑真实 MySQL + Redis + MongoDB；用例自造数据并自清理。
覆盖契约：
- favorite：幂等收藏（重复不报错）、SPU 收藏数回写、取消收藏、足迹去重与排序；
- seckill：场次时间窗校验、活动库存条件 UPDATE（库存 1 并发 10 单恰 1 单成功）、
  秒杀订单不扣日常 SKU 库存、取消回补活动库存、优惠券互斥 422。
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Account, Order, OrderItem, Product
from app.modules.mall import checkout, favorite, seckill, states
from app.modules.mall.models import MallFavorite, MallSeckillItem, ProductSku
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"P1-{uuid.uuid4().hex[:10].upper()}"


async def _make_account(tag: str, username: str = "u") -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"p1_{username}_{tag}_{uuid.uuid4().hex[:6]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name=f"P1测试-{username}",
            )
            db.add(account)
            await db.flush()
            return account


async def _make_product(tag: str, title: str, price: str = "199.00", stock: int = 5, delivery_type: str = "virtual") -> tuple[str, str]:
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
                delivery_type=delivery_type,
                description=f"{title}描述",
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(product_id=product.id, code=f"CODE-{tag}-{uuid.uuid4().hex[:6]}", spec_text="标准版", price=Decimal(price), stock=stock)
            db.add(sku)
            await db.flush()
            return product.id, sku.id


async def _cleanup(*account_ids: str, product_ids: list[str] | None = None):
    async with SessionLocal() as db:
        for account_id in account_ids:
            orders = (await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all()
            if orders:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(orders)))
                await db.execute(delete(Order).where(Order.id.in_(orders)))
            await db.execute(delete(MallFavorite).where(MallFavorite.account_id == account_id))
        if product_ids:
            await db.execute(delete(MallSeckillItem).where(MallSeckillItem.sku_id.in_(
                (await db.execute(select(ProductSku.id).where(ProductSku.product_id.in_(product_ids)))).scalars().all()
            )))
            await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(product_ids)))
            await db.execute(delete(MallFavorite).where(MallFavorite.product_id.in_(product_ids)))
            await db.execute(delete(Product).where(Product.id.in_(product_ids)))
        await db.commit()


class TestFavorite:
    async def test_add_idempotent_and_count(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, _sku = await _make_product(tag, f"收藏商品{tag}")
        try:
            first = await favorite.add_favorite(account.id, pid)
            assert first["favorited"] is True and first["favorite_count"] == 1
            # 重复收藏幂等，不报错也不加计数
            second = await favorite.add_favorite(account.id, pid)
            assert second["favorite_count"] == 1
            flags = await favorite.favorited_set(account.id, [pid, "prd_missing"])
            assert flags == {pid}
            listing = await favorite.list_favorites(account.id)
            assert listing["total"] == 1 and listing["items"][0]["id"] == pid
            # SPU 收藏数回写
            async with SessionLocal() as db:
                product = await db.get(Product, pid)
                assert product.favorite_count == 1
            removed = await favorite.remove_favorite(account.id, pid)
            assert removed["favorited"] is False and removed["favorite_count"] == 0
            async with SessionLocal() as db:
                product = await db.get(Product, pid)
                assert product.favorite_count == 0
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_favorite_requires_visible_product(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, _sku = await _make_product(tag, f"下架收藏{tag}")
        try:
            async with SessionLocal() as db:
                product = await db.get(Product, pid)
                product.status = "draft"
                await db.commit()
            with pytest.raises(DomainError) as exc:
                await favorite.add_favorite(account.id, pid)
            assert exc.value.status == 404
        finally:
            await _cleanup(account.id, product_ids=[pid])


class TestBrowseHistory:
    async def test_record_order_and_dedupe(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        p1, _s1 = await _make_product(tag, f"足迹商品A{tag}")
        p2, _s2 = await _make_product(tag, f"足迹商品B{tag}")
        try:
            await favorite.record_browse(account.id, p1)
            await asyncio.sleep(0.05)
            await favorite.record_browse(account.id, p2)
            await asyncio.sleep(0.05)
            # 重复浏览 p1：zset member 去重，p1 排到最前
            await favorite.record_browse(account.id, p1)
            history = await favorite.browse_history(account.id)
            ids = [item["id"] for item in history["items"]]
            assert ids[0] == p1 and ids[1] == p2 and len(ids) == 2
        finally:
            from app.shared.redis_client import redis_client

            await redis_client.delete(f"mall:browse:{account.id}")
            await _cleanup(account.id, product_ids=[p1, p2])


class TestSeckill:
    async def _make_live_session(self, tag: str, sku_id: str, price: str = "9.90", stock: int = 5) -> tuple[str, str]:
        now = utcnow()
        session = await seckill.save_session({
            "title": f"秒杀场次{tag}",
            "starts_at": (now - timedelta(minutes=5)).isoformat(),
            "ends_at": (now + timedelta(hours=1)).isoformat(),
        })
        item = await seckill.add_item(session["id"], {"sku_id": sku_id, "seckill_price": price, "activity_stock": stock})
        return session["id"], item["id"]

    async def test_session_crud_and_window_validation(self) -> None:
        tag = _tag()
        with pytest.raises(DomainError) as exc:
            await seckill.save_session({"title": "x", "starts_at": "2026-12-24T10:00:00", "ends_at": "2026-12-24T09:00:00"})
        assert exc.value.status == 422
        pid, sku_id = await _make_product(tag, f"秒杀校验{tag}")
        try:
            with pytest.raises(DomainError) as exc:
                await seckill.add_item("seck_missing", {"sku_id": sku_id, "seckill_price": "1.00", "activity_stock": 1})
            assert exc.value.status == 404
            session_id, item_id = await self._make_live_session(tag, sku_id)
            with pytest.raises(DomainError) as exc:
                await seckill.add_item(session_id, {"sku_id": sku_id, "seckill_price": "1.00", "activity_stock": 1})
            assert exc.value.code == "MALL_SECKILL_ITEM_DUPLICATE" and exc.value.status == 409
            # 用户端列表含进行中场次
            listing = await seckill.list_sessions()
            assert any(s["id"] == session_id and s["live"] for s in listing["items"])
            # 有成交后不能移除
            account = await _make_account(tag, "buyer")
            try:
                await seckill.create_seckill_order(account.id, item_id=item_id, quantity=1, request_id=f"rk-{tag}")
                with pytest.raises(DomainError) as exc:
                    await seckill.remove_item(item_id)
                assert exc.value.status == 409
            finally:
                await _cleanup(account.id)
        finally:
            await _cleanup(product_ids=[pid])

    async def test_seckill_order_deducts_activity_stock_only(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"秒杀下单{tag}", price="199.00", stock=5)
        try:
            _session_id, item_id = await self._make_live_session(tag, sku_id, price="9.90", stock=5)
            result = await seckill.create_seckill_order(account.id, item_id=item_id, quantity=2, request_id=f"so-{tag}")
            order = result["order"]
            assert order["source"] == "seckill" and order["activity_id"]
            assert float(order["pay_amount"]) == 19.80  # 秒杀价，不是 SKU 价
            assert order["status"] == states.ORDER_CREATED
            # 活动库存扣了 2，日常 SKU 库存不动
            async with SessionLocal() as db:
                item = await db.get(MallSeckillItem, item_id)
                assert item.activity_stock == 3 and item.sold == 2
                sku = await db.get(ProductSku, sku_id)
                assert sku.stock == 5
            # 优惠券互斥
            with pytest.raises(DomainError) as exc:
                await seckill.create_seckill_order(account.id, item_id=item_id, quantity=1, user_coupon_id="cpn_x")
            assert exc.value.code == "MALL_SECKILL_NO_COUPON"
            # 取消回补活动库存（不影响 SKU 库存）
            await checkout.cancel_order(account.id, order["id"])
            async with SessionLocal() as db:
                item = await db.get(MallSeckillItem, item_id)
                assert item.activity_stock == 5 and item.sold == 0
                sku = await db.get(ProductSku, sku_id)
                assert sku.stock == 5
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_concurrency_stock_one_exactly_one_winner(self) -> None:
        tag = _tag()
        pid, sku_id = await _make_product(tag, f"秒杀并发{tag}", price="99.00", stock=10)
        buyers = [await _make_account(tag, f"b{i}") for i in range(10)]
        try:
            _session_id, item_id = await self._make_live_session(tag, sku_id, price="1.00", stock=1)

            async def attempt(i: int):
                try:
                    return await seckill.create_seckill_order(buyers[i].id, item_id=item_id, quantity=1, request_id=f"cc-{tag}-{i}")
                except DomainError as exc:
                    return exc

            results = await asyncio.gather(*[attempt(i) for i in range(10)])
            winners = [r for r in results if isinstance(r, dict)]
            losers = [r for r in results if isinstance(r, DomainError)]
            assert len(winners) == 1, f"winners={len(winners)}"
            assert all(e.code == "MALL_OUT_OF_STOCK" for e in losers)
            async with SessionLocal() as db:
                item = await db.get(MallSeckillItem, item_id)
                assert item.activity_stock == 0 and item.sold == 1
                sku = await db.get(ProductSku, sku_id)
                assert sku.stock == 10  # 日常库存全程未动
        finally:
            await _cleanup(*[b.id for b in buyers], product_ids=[pid])

    async def test_not_live_session_rejected(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"未开场{tag}")
        try:
            now = utcnow()
            session = await seckill.save_session({
                "title": f"未开始{tag}",
                "starts_at": (now + timedelta(hours=1)).isoformat(),
                "ends_at": (now + timedelta(hours=2)).isoformat(),
            })
            item = await seckill.add_item(session["id"], {"sku_id": sku_id, "seckill_price": "1.00", "activity_stock": 5})
            with pytest.raises(DomainError) as exc:
                await seckill.create_seckill_order(account.id, item_id=item["id"], quantity=1)
            assert exc.value.code == "MALL_SECKILL_NOT_LIVE"
            # 用户端列表能看到预告（live=false）但不能下单
            listing = await seckill.list_sessions()
            upcoming = next((s for s in listing["items"] if s["id"] == session["id"]), None)
            assert upcoming is not None and upcoming["live"] is False
        finally:
            await _cleanup(account.id, product_ids=[pid])
