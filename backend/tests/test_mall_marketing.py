"""商城营销（类目 / Banner / 优惠券 / 计价 / 退款闭环）与三类消息中心集成测试。

跑真实 MySQL + Redis + MongoDB；用例自造数据并自清理。
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import (
    Account,
    MallAddress,
    MallCategory,
    MallCoupon,
    MallUserCoupon,
    Order,
    Payment,
    Product,
    ServiceMessage,
    ServiceSession,
)
from app.modules.mall import checkout, hot, notify, promotion, service
from app.modules.mall.models import ProductSku, UserMessage
from app.modules.service import service as service_svc
from app.platform.operations import service as operations
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"MKT-{uuid.uuid4().hex[:10].upper()}"


async def _make_account() -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"mkt_{uuid.uuid4().hex[:8]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name="营销测试用户",
            )
            db.add(account)
            await db.flush()
            return account


async def _make_sku_product(price: str = "100.00", stock: int = 10, delivery_type: str = "virtual") -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=_tag(),
                title=f"营销测试商品-{uuid.uuid4().hex[:4]}",
                category="营销测试",
                price=Decimal(price),
                min_price=Decimal(price),
                status="on",
                delivery_type=delivery_type,
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(product_id=product.id, code=_tag(), spec_text="标准版", price=Decimal(price), stock=stock, status="on")
            db.add(sku)
            await db.flush()
            await service.catalog.sync_product_aggregate(db, product.id)
            return product.id, sku.id


async def _cleanup(account_id: str, product_ids: list[str], coupon_ids: list[str]) -> None:
    async with SessionLocal() as db:
        orders = (await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all()
        for table in (Order.__table__,):
            await db.execute(table.delete().where(table.c.account_id == account_id))
        await db.execute(delete(Payment).where(Payment.account_id == account_id))
        await db.execute(delete(UserMessage).where(UserMessage.account_id == account_id))
        await db.execute(delete(MallUserCoupon).where(MallUserCoupon.account_id == account_id))
        await db.execute(delete(MallAddress).where(MallAddress.account_id == account_id))
        await db.execute(delete(ServiceMessage).where(ServiceMessage.session_id.in_(select(ServiceSession.id).where(ServiceSession.account_id == account_id))))
        await db.execute(delete(ServiceSession).where(ServiceSession.account_id == account_id))
        await db.execute(delete(Account).where(Account.id == account_id))
        if orders:
            from app.bootstrap.models import OrderItem

            await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(orders)))
        for pid in product_ids:
            await db.execute(delete(ProductSku).where(ProductSku.product_id == pid))
            await db.execute(delete(Product).where(Product.id == pid))
        for cid in coupon_ids:
            await db.execute(delete(MallCoupon).where(MallCoupon.id == cid))
        await db.commit()


@pytest.mark.asyncio
async def test_coupon_cash_and_discount_precision():
    account = await _make_account()
    pid, sku_id = await _make_sku_product("199.00")
    c1 = await promotion.create_coupon({"title": "满100减20", "type": "cash", "threshold_amount": 100, "discount_amount": 20, "valid_type": "relative", "valid_days": 7})
    c2 = await promotion.create_coupon({"title": "9折券", "type": "discount", "discount_rate": 0.9, "valid_type": "relative", "valid_days": 7})
    try:
        uc1 = await promotion.claim_coupon(account.id, c1["id"])
        preview1 = await checkout.preview_checkout(account.id, [{"sku_id": sku_id, "quantity": 1}], user_coupon_id=uc1["id"])
        assert preview1["total_amount"] == 199.0
        assert preview1["discount_amount"] == 20.0
        assert preview1["pay_amount"] == 179.0

        uc2 = await promotion.claim_coupon(account.id, c2["id"])
        preview2 = await checkout.preview_checkout(account.id, [{"sku_id": sku_id, "quantity": 1}], user_coupon_id=uc2["id"])
        assert preview2["discount_amount"] == 19.90
        assert preview2["pay_amount"] == 179.10
    finally:
        await _cleanup(account.id, [pid], [c1["id"], c2["id"]])


@pytest.mark.asyncio
async def test_coupon_limit_and_stock_cap():
    account = await _make_account()
    coupon = await promotion.create_coupon({"title": "限量券", "type": "cash", "threshold_amount": 10, "discount_amount": 5, "total_quantity": 1, "per_user_limit": 1, "valid_type": "relative", "valid_days": 7})
    try:
        await promotion.claim_coupon(account.id, coupon["id"])
        with pytest.raises(DomainError) as exc:
            await promotion.claim_coupon(account.id, coupon["id"])
        assert exc.value.status == 409

        other = await _make_account()
        with pytest.raises(DomainError) as exc2:
            await promotion.claim_coupon(other.id, coupon["id"])
        assert exc2.value.status == 409
        await _cleanup(other.id, [], [])
    finally:
        await _cleanup(account.id, [], [coupon["id"]])


@pytest.mark.asyncio
async def test_order_locks_uses_and_releases_coupon_and_notifies():
    account = await _make_account()
    pid, sku_id = await _make_sku_product("100.00")
    coupon = await promotion.create_coupon({"title": "满50减10", "type": "cash", "threshold_amount": 50, "discount_amount": 10, "valid_type": "relative", "valid_days": 7})
    try:
        # 第一单：下单锁券 → 取消释放 → 重新下单 → 支付核销 → 系统消息去重
        uc = await promotion.claim_coupon(account.id, coupon["id"])
        created = await checkout.create_order(account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=uuid.uuid4().hex, user_coupon_id=uc["id"])
        order_id = created["order"]["id"]
        assert created["order"]["pay_amount"] == 90.0
        assert created["order"]["discount_amount"] == 10.0
        async with SessionLocal() as db:
            assert (await db.get(MallUserCoupon, uc["id"])).status == "locked"

        await checkout.cancel_order(account.id, order_id, "测试取消")
        async with SessionLocal() as db:
            assert (await db.get(MallUserCoupon, uc["id"])).status == "unused"

        second = await checkout.create_order(account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=uuid.uuid4().hex, user_coupon_id=uc["id"])
        second_id = second["order"]["id"]
        await checkout.pay_order(account.id, second_id, method="mock")
        async with SessionLocal() as db:
            assert (await db.get(MallUserCoupon, uc["id"])).status == "used"

        messages = await hot.list_user_messages(account.id, category="system")
        kinds = [m["kind"] for m in messages]
        assert "order_created" in kinds
        assert "order_cancelled" in kinds
        assert "order_paid" in kinds
        assert len([k for k in kinds if k == "order_created"]) == 2
    finally:
        await _cleanup(account.id, [pid], [coupon["id"]])


@pytest.mark.asyncio
async def test_balance_refund_returns_wallet_and_marks_payment():
    account = await _make_account()
    pid, sku_id = await _make_sku_product("88.00", delivery_type="physical")
    try:
        await checkout.recharge_balance(account.id, 200)
        created = await checkout.create_order(
            account.id,
            [{"sku_id": sku_id, "quantity": 1}],
            request_id=uuid.uuid4().hex,
            receiver_name="测试收货人",
            receiver_phone="13800000000",
            receiver_address="上海市浦东新区测试路 1 号",
        )
        order_id = created["order"]["id"]
        await checkout.pay_order(account.id, order_id, method="balance")
        mid = await checkout.get_balance(account.id)
        assert mid["balance"] == 112.0

        await service.ship_order(order_id, "SF0001")
        shipped_msgs = await hot.list_user_messages(account.id, category="system")
        assert any(m["kind"] == "order_shipped" for m in shipped_msgs)

        await service.refund_order(order_id, "测试退款")
        after = await checkout.get_balance(account.id)
        assert after["balance"] == 200.0
        async with SessionLocal() as db:
            payment = await db.scalar(select(Payment).where(Payment.order_id == order_id))
            assert payment.status == "refunded"
            assert payment.refunded_at is not None
        msgs = await hot.list_user_messages(account.id, category="system")
        assert any(m["kind"] == "order_refunded" for m in msgs)
    finally:
        await _cleanup(account.id, [pid], [])


@pytest.mark.asyncio
async def test_physical_order_with_address_book_and_inbox_summary():
    account = await _make_account()
    pid, sku_id = await _make_sku_product("399.00", delivery_type="physical")
    try:
        addr = await promotion.save_address(account.id, {"receiver_name": "张三", "receiver_phone": "13800000000", "region": "上海市浦东新区", "detail": "世纪大道 1 号", "is_default": True})
        preview = await checkout.preview_checkout(account.id, [{"sku_id": sku_id, "quantity": 1}])
        assert preview["pay_amount"] == 399.0
        created = await checkout.create_order(account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=uuid.uuid4().hex, address_id=addr["id"])
        assert created["order"]["receiver_name"] == "张三"
        assert created["order"]["status"] == "created"

        inbox = await notify.inbox_counts(account.id)
        assert inbox["system_unread"] == 1
        await hot.mark_category_read(account.id, "system")
        assert (await notify.inbox_counts(account.id))["system_unread"] == 0
    finally:
        await _cleanup(account.id, [pid], [])


@pytest.mark.asyncio
async def test_category_tree_and_banner_window():
    root = await promotion.save_category({"name": f"根类目-{_tag()}"})
    child = await promotion.save_category({"name": f"子类目-{_tag()}", "parent_id": root["id"]})
    pid, _ = await _make_sku_product("50.00")
    try:
        async with SessionLocal() as db:
            await db.execute(Product.__table__.update().where(Product.id == pid).values(category_id=child["id"]))
            await db.commit()
        tree = await promotion.category_tree()
        root_node = next(node for node in tree if node["id"] == root["id"])
        assert root_node["product_count"] == 1
        listing = await promotion.catalog.list_products(category_id=root["id"])
        assert any(item["id"] == pid for item in listing["items"])

        now = utcnow()
        banner = await promotion.save_banner({"title": "窗口测试", "image_url": "/mall/banner-sale.svg", "starts_at": (now - timedelta(hours=1)).isoformat(), "ends_at": (now + timedelta(hours=1)).isoformat()})
        expired = await promotion.save_banner({"title": "过期Banner", "image_url": "/mall/banner-sale.svg", "ends_at": (now - timedelta(seconds=1)).isoformat()})
        active_ids = [b["id"] for b in await promotion.list_banners()]
        assert banner["id"] in active_ids
        assert expired["id"] not in active_ids
        await promotion.delete_banner(banner["id"])
        await promotion.delete_banner(expired["id"])
    finally:
        async with SessionLocal() as db:
            await db.execute(delete(MallCategory).where(MallCategory.id.in_([root["id"], child["id"]])))
            await db.commit()
        await _cleanup("", [pid], [])


@pytest.mark.asyncio
async def test_notice_fanout_and_revoke():
    account = await _make_account()
    admin = Account(id="admin_test", username="admin_test", primary_role="admin", roles=["admin"])
    notice = await operations.publish_notice(admin, {"title": f"测试公告-{_tag()}", "content": "全站公告扇出测试", "level": "info"})
    try:
        msgs = await hot.list_user_messages(account.id, category="system")
        matched = [m for m in msgs if m["dedup_key"] == f"notice:{notice['id']}"]
        assert len(matched) == 1
        await operations.revoke_notice(admin, notice["id"])
        after = await hot.list_user_messages(account.id, category="system")
        assert not [m for m in after if m["dedup_key"] == f"notice:{notice['id']}"]
    finally:
        await _cleanup(account.id, [], [])


@pytest.mark.asyncio
async def test_service_session_unread_and_read_cursor():
    account = await _make_account()
    try:
        session = await service_svc.create_session(account)
        async with SessionLocal() as db:
            async with db.begin():
                row = await db.get(ServiceSession, session.id)
                row.last_seq = 2
                db.add(ServiceMessage(session_id=session.id, seq=1, sender_role="user", content="你好"))
                db.add(ServiceMessage(session_id=session.id, seq=2, sender_role="bot", content="您好，请问有什么可以帮您？"))
        assert await service_svc.service_unread_count(account.id) == 1
        sessions = await service_svc.list_sessions(account)
        assert sessions[0]["unread_count"] == 1
        assert "您好" in sessions[0]["last_message"]
        await service_svc.mark_session_read(session.id, account)
        assert await service_svc.service_unread_count(account.id) == 0
    finally:
        await _cleanup(account.id, [], [])
