"""阶段 2 完成项集成测试：结构化规格、评价图片、直播与回收站。"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Account, Order, OrderItem, Product
from app.modules.mall import catalog, live, review, service
from app.modules.mall.models import (
    MallLiveGoods,
    MallProductSpec,
    MallProductSpecValue,
    MallReview,
    MallReviewImage,
    ProductSku,
)
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"SL-{uuid.uuid4().hex[:8].upper()}"


async def _make_product() -> str:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=_tag(),
                title=f"规格直播测试商品-{_tag()}",
                price=Decimal("59.00"),
                min_price=Decimal("59.00"),
                stock=2,
                status="on",
            )
            db.add(product)
            await db.flush()
            return product.id


async def _make_account() -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"sl_{uuid.uuid4().hex[:12]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name="规格评价测试用户",
            )
            db.add(account)
            await db.flush()
            return account


async def _cleanup_product(product_id: str) -> None:
    async with SessionLocal() as db:
        await db.execute(delete(ProductSku).where(ProductSku.product_id == product_id))
        await db.execute(delete(MallProductSpecValue).where(MallProductSpecValue.product_id == product_id))
        await db.execute(delete(MallProductSpec).where(MallProductSpec.product_id == product_id))
        await db.execute(delete(MallLiveGoods).where(MallLiveGoods.product_id == product_id))
        await db.execute(delete(Product).where(Product.id == product_id))
        await db.commit()


async def test_structured_specs_sku_combo_and_guard() -> None:
    product_id = await _make_product()
    try:
        spec = await catalog.save_product_spec(
            product_id,
            {
                "name": "颜色",
                "values": ["红色", "蓝色"],
            },
        )
        assert len(spec["values"]) == 2
        red = next(item for item in spec["values"] if item["value"] == "红色")
        blue = next(item for item in spec["values"] if item["value"] == "蓝色")
        sku = await service.create_sku(
            product_id,
            {
                "code": f"{_tag()}-R",
                "price": "59.00",
                "stock": 2,
                "spec_text": "红色",
                "spec_value_ids": [red["id"]],
            },
        )
        assert sku["spec_value_ids"] == [red["id"]]
        assert sku["spec_value_text"] == "红色"

        with pytest.raises(DomainError) as duplicate:
            await service.create_sku(
                product_id,
                {
                    "code": f"{_tag()}-R2",
                    "price": "59.00",
                    "stock": 1,
                    "spec_value_ids": [red["id"]],
                },
            )
        assert duplicate.value.code == "MALL_SKU_SPEC_DUPLICATE"

        with pytest.raises(DomainError) as missing:
            await service.create_sku(
                product_id,
                {
                    "code": f"{_tag()}-X",
                    "price": "59.00",
                    "stock": 1,
                    "spec_value_ids": ["mspecv_missing"],
                },
            )
        assert missing.value.code == "MALL_SPEC_VALUE_NOT_FOUND"

        detail = await catalog.product_detail(product_id)
        assert detail["specs"][0]["name"] == "颜色"
        assert detail["specs"][0]["values"][0]["value"] in {"红色", "蓝色"}

        blue_sku = await service.create_sku(
            product_id,
            {
                "code": f"{_tag()}-B",
                "price": "59.00",
                "stock": 1,
                "spec_value_ids": [blue["id"]],
            },
        )
        with pytest.raises(DomainError) as in_use:
            await catalog.delete_product_spec(product_id, spec["id"])
        assert in_use.value.code == "MALL_SPEC_IN_USE"
        await service.delete_sku(sku["id"])
        await service.delete_sku(blue_sku["id"])
        assert (await catalog.delete_product_spec(product_id, spec["id"]))["deleted"] is True
    finally:
        await _cleanup_product(product_id)


async def test_product_recycle_restore_hides_from_user() -> None:
    product_id = await _make_product()
    try:
        await catalog.recycle_product(product_id)
        listing = await catalog.list_products(page_size=50)
        assert all(item["id"] != product_id for item in listing["items"])
        with pytest.raises(DomainError) as hidden:
            await catalog.product_detail(product_id)
        assert hidden.value.status == 404
        admin = await catalog.list_products(include_off=True, include_recycled=True, page_size=50)
        assert any(item["id"] == product_id for item in admin["items"])
        restored = await catalog.restore_product(product_id)
        assert restored["status"] == "draft"
        assert not any(
            item["id"] == product_id
            for item in (await catalog.list_products(page_size=50))["items"]
        )
    finally:
        await _cleanup_product(product_id)


async def test_review_images_are_persisted_and_returned() -> None:
    account = await _make_account()
    product_id = await _make_product()
    order_id = f"ord_{uuid.uuid4().hex[:16]}"
    item_id = f"oi_{uuid.uuid4().hex[:16]}"
    review_id = ""
    try:
        async with SessionLocal() as db:
            async with db.begin():
                db.add(
                    Order(
                        id=order_id,
                        order_no=f"SO{_tag()}",
                        account_id=account.id,
                        status="completed",
                        total_amount=Decimal("59.00"),
                        pay_amount=Decimal("59.00"),
                    )
                )
                await db.flush()
                db.add(
                    OrderItem(
                        id=item_id,
                        order_id=order_id,
                        product_id=product_id,
                        title="规格直播测试商品",
                        price=Decimal("59.00"),
                        quantity=1,
                        subtotal=Decimal("59.00"),
                    )
                )
        created = await review.create_review(
            account.id,
            order_id,
            {
                "order_item_id": item_id,
                "rating": 5,
                "content": "带图片的评价",
                "images": ["/uploads/a.png", "/uploads/b.png"],
            },
        )
        review_id = created["id"]
        listing = await review.list_product_reviews(product_id)
        item = next(row for row in listing["items"] if row["id"] == review_id)
        assert item["images"] == ["/uploads/a.png", "/uploads/b.png"]
        assert listing["summary"]["review_count"] == 1
        async with SessionLocal() as db:
            image_rows = (
                await db.execute(
                    select(MallReviewImage)
                    .where(MallReviewImage.review_id == review_id)
                    .order_by(MallReviewImage.sort_order)
                )
            ).scalars().all()
            assert [row.url for row in image_rows] == ["/uploads/a.png", "/uploads/b.png"]
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(MallReviewImage).where(MallReviewImage.review_id == review_id))
            await db.execute(delete(MallReview).where(MallReview.id == review_id))
            await db.execute(delete(OrderItem).where(OrderItem.id == item_id))
            await db.execute(delete(Order).where(Order.id == order_id))
            await db.execute(delete(Account).where(Account.id == account.id))
            await db.commit()
        await _cleanup_product(product_id)


async def test_live_room_goods_and_offline_visibility() -> None:
    product_id = await _make_product()
    room_id = ""
    try:
        room = await live.save_room(
            {
                "title": f"直播-{_tag()}",
                "anchor_name": "主播A",
                "cover_url": "/live.png",
                "product_ids": [product_id],
            }
        )
        room_id = room["id"]
        detail = await live.get_room(room_id)
        # 未提供的可选字段必须是空字符串，不能因为默认值缺失被序列化成 "None"
        assert detail["cover_url"] == "/live.png"
        assert detail["room_id"] == ""
        assert detail["room_url"] == ""
        public = await live.list_rooms()
        found = next(item for item in public if item["id"] == room_id)
        assert found["products"][0]["id"] == product_id
        assert detail["title"].startswith("直播-")
        await live.save_room({"status": "off"}, room_id)
        with pytest.raises(DomainError):
            await live.get_room(room_id)
        admin = await live.list_rooms(admin=True)
        assert any(item["id"] == room_id for item in admin)
        assert (await live.delete_room(room_id))["deleted"] is True
        room_id = ""
    finally:
        if room_id:
            await live.delete_room(room_id)
        await _cleanup_product(product_id)
