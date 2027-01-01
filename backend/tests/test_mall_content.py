"""阶段 2 内容运营集成测试：品牌/供应商、文章政策、装修活动、热搜与文件台账。"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Product
from app.modules.mall import catalog, content, files
from app.modules.mall.models import (
    MallActivityArea,
    MallAd,
    MallAdPosition,
    MallBrand,
    MallDecoration,
    MallFile,
    MallFileCategory,
    MallHotSearch,
    MallPolicy,
    MallSupplier,
)
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"CT-{uuid.uuid4().hex[:8].upper()}"


async def _existing_policy(policy_type: str) -> MallPolicy | None:
    async with SessionLocal() as db:
        return await db.scalar(select(MallPolicy).where(MallPolicy.type == policy_type))


async def test_brand_supplier_product_filter_and_guard() -> None:
    brand = await content.save_brand({"name": f"测试品牌-{_tag()}", "logo": "/b.png", "description": "品牌说明"})
    supplier = await content.save_supplier({"name": f"测试供应商-{_tag()}", "contact": "张三", "phone": "13800000000"})
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=_tag(),
                title="品牌筛选商品",
                price=Decimal("99.00"),
                min_price=Decimal("99.00"),
                stock=1,
                status="on",
                brand_id=brand["id"],
                supplier_id=supplier["id"],
                tags=["新品", "会员价"],
                video_url="/demo.mp4",
                is_new=True,
                virtual_sales=10,
            )
            db.add(product)
            await db.flush()
            product_id = product.id
    try:
        listing = await catalog.list_products(brand_id=brand["id"])
        assert listing["total"] == 1
        assert listing["items"][0]["id"] == product_id
        with pytest.raises(DomainError) as exc:
            await content.delete_brand(brand["id"])
        assert exc.value.code == "MALL_BRAND_IN_USE"
        with pytest.raises(DomainError) as exc2:
            await content.delete_supplier(supplier["id"])
        assert exc2.value.code == "MALL_SUPPLIER_IN_USE"
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(Product, product_id)
                row.brand_id = ""
                row.supplier_id = ""
        assert (await content.delete_brand(brand["id"]))["deleted"] is True
        assert (await content.delete_supplier(supplier["id"]))["deleted"] is True
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(Product).where(Product.id == product_id))
            await db.execute(delete(MallBrand).where(MallBrand.id == brand["id"]))
            await db.execute(delete(MallSupplier).where(MallSupplier.id == supplier["id"]))
            await db.commit()


async def test_article_publish_visibility_and_policy() -> None:
    draft = await content.save_article({"title": f"草稿-{_tag()}", "content": "未发布"})
    # 未提供的可选字段保持空字符串，避免移动端把 "None" 当成封面/摘要展示
    assert draft["cover_url"] == ""
    assert draft["summary"] == ""
    published = await content.save_article(
        {
            "title": f"已发布-{_tag()}",
            "content": "正文",
            "category": "news",
            "status": "published",
            "published_at": None,
        }
    )
    old_policy = await _existing_policy("after_sale")
    policy_before = (
        {"title": old_policy.title, "content": old_policy.content, "status": old_policy.status}
        if old_policy
        else None
    )
    try:
        public = await content.list_articles(page_size=50)
        ids = {item["id"] for item in public["items"]}
        assert published["id"] in ids
        assert draft["id"] not in ids
        assert (await content.get_article(published["id"]))["title"].startswith("已发布")
        with pytest.raises(DomainError) as exc:
            await content.get_article(draft["id"])
        assert exc.value.status == 404

        policy = await content.save_policy(
            {"type": "after_sale", "title": "售后政策", "content": "7 天无理由", "status": "on"}
        )
        assert (await content.get_policy("after_sale"))["id"] == policy["id"]
    finally:
        await content.delete_article(draft["id"])
        await content.delete_article(published["id"])
        async with SessionLocal() as db:
            if policy_before is not None and old_policy is not None:
                await db.execute(
                    MallPolicy.__table__.update()
                    .where(MallPolicy.type == "after_sale")
                    .values(policy_before)
                )
            else:
                await db.execute(MallPolicy.__table__.delete().where(MallPolicy.type == "after_sale"))
            await db.commit()


async def test_decoration_items_and_activity_area_window() -> None:
    decoration = await content.save_decoration(
        {
            "scene": "home",
            "title": f"首页装修-{_tag()}",
            "items": [
                {"type": "banner", "title": "上架 Banner", "image_url": "/b.png", "status": "on"},
                {"type": "notice", "title": "隐藏公告", "status": "off"},
            ],
        }
    )
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=_tag(),
                title="活动商品",
                price=Decimal("19.90"),
                min_price=Decimal("19.90"),
                stock=3,
                status="on",
            )
            db.add(product)
            await db.flush()
            product_id = product.id
    area = await content.save_activity_area(
        {"title": f"限时活动-{_tag()}", "starts_at": None, "ends_at": None, "product_ids": [product_id]}
    )
    try:
        public = await content.list_decorations(scene="home")
        found = next(item for item in public if item["id"] == decoration["id"])
        assert [item["title"] for item in found["items"]] == ["上架 Banner"]
        admin = await content.list_decorations(admin=True, scene="home")
        found_admin = next(item for item in admin if item["id"] == decoration["id"])
        assert len(found_admin["items"]) == 2

        active = await content.list_activity_areas(only_active=True)
        area_item = next(item for item in active if item["id"] == area["id"])
        assert area_item["products"][0]["id"] == product_id
        # 未提供的可选字段保持空字符串，避免移动端把 "None" 当成活动图片展示
        assert area_item["subtitle"] == ""
        assert area_item["image_url"] == ""
    finally:
        await content.delete_decoration(decoration["id"])
        await content.delete_activity_area(area["id"])
        async with SessionLocal() as db:
            await db.execute(delete(Product).where(Product.id == product_id))
            await db.execute(delete(MallActivityArea).where(MallActivityArea.id == area["id"]))
            await db.execute(delete(MallDecoration).where(MallDecoration.id == decoration["id"]))
            await db.commit()


async def test_hot_search_recording_and_file_upload() -> None:
    keyword = f"热搜-{_tag()}"
    await content.record_hot_search(keyword)
    await content.record_hot_search(keyword)
    async with SessionLocal() as db:
        row = await db.scalar(select(MallHotSearch).where(MallHotSearch.keyword == keyword))
        assert row is not None and row.hit_count == 2 and row.status == "off"
        hot_id = row.id
    hot = await content.save_hot_search({"keyword": keyword, "status": "on"}, hot_id)
    assert hot["id"] == hot_id
    public_hot = await content.list_hot_searches(limit=50)
    assert any(item["keyword"] == keyword for item in public_hot)

    category = await files.save_category({"name": f"素材-{_tag()}"})
    uploaded = await files.save_upload(
        b"hello salebot file",
        filename="readme.txt",
        content_type="text/plain",
        uploader_id="admin_test",
        category_id=category["id"],
    )
    assert uploaded["size"] == 18
    assert "/uploads/" in uploaded["url"]
    assert (files.UPLOAD_DIR / uploaded["file_path"]).is_file()
    listing = await files.list_files(category_id=category["id"])
    assert listing["total"] == 1
    try:
        with pytest.raises(DomainError) as exc:
            await files.delete_category(category["id"])
        assert exc.value.code == "MALL_FILE_CATEGORY_IN_USE"
    finally:
        await content.delete_hot_search(hot_id)
        await files.delete_file(uploaded["id"], remove_physical=True)
        await files.delete_category(category["id"])
        async with SessionLocal() as db:
            await db.execute(delete(MallHotSearch).where(MallHotSearch.keyword == keyword))
            await db.execute(delete(MallFile).where(MallFile.id == uploaded["id"]))
            await db.execute(delete(MallFileCategory).where(MallFileCategory.id == category["id"]))
            await db.commit()


async def test_ad_position_and_time_window() -> None:
    code = f"home_{uuid.uuid4().hex[:8]}"
    position = await content.save_ad_position(
        {"code": code, "name": "首页广告位", "scene": "home", "width": 750, "height": 300}
    )
    now = utcnow()
    active = await content.save_ad(
        {
            "position_id": position["id"],
            "name": "生效广告",
            "image_url": "/ad-active.png",
            "starts_at": (now - timedelta(hours=1)).isoformat(),
            "ends_at": (now + timedelta(hours=1)).isoformat(),
        }
    )
    expired = await content.save_ad(
        {
            "position_id": position["id"],
            "name": "过期广告",
            "image_url": "/ad-expired.png",
            "ends_at": (now - timedelta(seconds=1)).isoformat(),
        }
    )
    try:
        public = await content.list_ads(code)
        ids = {item["id"] for item in public}
        assert active["id"] in ids
        assert expired["id"] not in ids
        admin = await content.list_ads(code, admin=True)
        assert {item["id"] for item in admin} >= {active["id"], expired["id"]}
        with pytest.raises(DomainError) as exc:
            await content.delete_ad_position(position["id"])
        assert exc.value.code == "MALL_AD_POSITION_IN_USE"
        await content.delete_ad(active["id"])
        await content.delete_ad(expired["id"])
        assert (await content.delete_ad_position(position["id"]))["deleted"] is True
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(MallAd).where(MallAd.id.in_([active["id"], expired["id"]])))
            await db.execute(delete(MallAdPosition).where(MallAdPosition.id == position["id"]))
            await db.commit()
