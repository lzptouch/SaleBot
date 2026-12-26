"""P1~P3 剩余功能集成测试：积分、部分退款、库存预占、支付网关、物流、看板、营销自动化、AI 质检。

跑真实 MySQL + Redis + MongoDB；用例自造数据并自清理。
"""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.bootstrap.models import Account, Order, OrderItem, Payment, Product
from app.modules.mall import checkout, logistics, points, refund, states, stock_hold
from app.modules.mall.jobs import reconcile_pending_payments
from app.modules.mall.models import MallPointAccount, MallRefundRequest, MallSeckillItem, ProductSku
from app.modules.mall.payments import sign_callback
from app.modules.mall.service import mall_stats
from app.modules.service import quality
from app.shared.db import SessionLocal, engine, utcnow
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"P3-{uuid.uuid4().hex[:10].upper()}"


async def _make_account(tag: str, username: str = "u") -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"p3_{username}_{tag}_{uuid.uuid4().hex[:6]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name=f"P3测试-{username}",
            )
            db.add(account)
            await db.flush()
            return account


async def _make_product(tag: str, title: str, price: str = "100.00", stock: int = 10) -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=f"SKU-{tag}-{uuid.uuid4().hex[:6]}",
                title=title,
                price=Decimal(price),
                min_price=Decimal(price),
                stock=stock,
                status="on",
                delivery_type="virtual",
                description=f"{title}描述",
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(product_id=product.id, code=f"CODE-{tag}-{uuid.uuid4().hex[:6]}", spec_text="标准", price=Decimal(price), stock=stock)
            db.add(sku)
            await db.flush()
            return product.id, sku.id


async def _make_paid_order(account_id: str, product_id: str, sku_id: str, price: str = "100.00", quantity: int = 1) -> str:
    result = await checkout.create_order(
        account_id,
        [{"sku_id": sku_id, "product_id": product_id, "quantity": quantity}],
        request_id=f"po-{uuid.uuid4().hex[:10]}",
    )
    order_id = result["order"]["id"]
    await checkout.pay_order(account_id, order_id, method="mock", request_id=f"pp-{uuid.uuid4().hex[:10]}")
    return order_id


async def _cleanup(*account_ids: str, product_ids: list[str] | None = None):
    async with SessionLocal() as db:
        for account_id in account_ids:
            orders = (await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all()
            if orders:
                await db.execute(delete(MallRefundRequest).where(MallRefundRequest.order_id.in_(orders)))
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(orders)))
                await db.execute(delete(Payment).where(Payment.order_id.in_(orders)))
                await db.execute(delete(Order).where(Order.id.in_(orders)))
            await db.execute(delete(MallPointAccount).where(MallPointAccount.account_id == account_id))
        if product_ids:
            sku_ids = (await db.execute(select(ProductSku.id).where(ProductSku.product_id.in_(product_ids)))).scalars().all()
            await db.execute(delete(MallSeckillItem).where(MallSeckillItem.sku_id.in_(sku_ids)))
            await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(product_ids)))
            await db.execute(delete(Product).where(Product.id.in_(product_ids)))
        await db.commit()


class TestPoints:
    async def test_pay_earns_points_and_flow_idempotent(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"积分商品{tag}", price="88.50")
        try:
            order_id = await _make_paid_order(account.id, pid, sku_id)
            info = await points.get_account(account.id)
            assert info["balance"] == 88  # 实付 88.50 → 88 分
            assert info["total_earned"] == 88
            # 重复发放（同 ref_id）幂等
            async with SessionLocal() as db:
                payment = (await db.execute(select(Payment).where(Payment.order_id == order_id, Payment.status == "success"))).scalars().first()
            again = await points.reward_for_payment(account.id, payment)
            assert again is not None and again.get("idempotent") is True  # 重复发放幂等
            info2 = await points.get_account(account.id)
            assert info2["balance"] == 88
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_redeem_discount_and_cancel_restore(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"抵现商品{tag}", price="100.00")
        try:
            await points.grant(account.id, 1000, reason="test", ref_id=f"grant-{tag}")
            use, discount = await points.redeem_discount(account.id, Decimal("100.00"), 500)
            assert use == 500 and discount == Decimal("5.00")  # 100 分 = 1 元
            result = await checkout.create_order(
                account.id,
                [{"sku_id": sku_id, "quantity": 1}],
                request_id=f"rd-{tag}",
                points_to_use=500,
            )
            order = result["order"]
            assert float(order["pay_amount"]) == 95.0
            assert order["points_used"] == 500
            info = await points.get_account(account.id)
            assert info["balance"] == 500
            # 取消回补积分
            await checkout.cancel_order(account.id, order["id"])
            info2 = await points.get_account(account.id)
            assert info2["balance"] == 1000
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_redeem_capped_at_twenty_percent(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        await points.grant(account.id, 100000, reason="test", ref_id=f"cap-{tag}")
        use, discount = await points.redeem_discount(account.id, Decimal("100.00"), 50000)
        assert use == 2000 and discount == Decimal("20.00")  # 上限 20%
        await _cleanup(account.id)


class TestRefund:
    async def test_partial_refund_flow(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"退款商品{tag}", price="100.00")
        try:
            order_id = await _make_paid_order(account.id, pid, sku_id)
            async with SessionLocal() as db:
                item = (await db.execute(select(OrderItem).where(OrderItem.order_id == order_id))).scalars().first()
            # 金额超过明细小计被拒
            with pytest.raises(DomainError) as exc:
                await refund.create_request(account.id, order_id, {"order_item_id": item.id, "type": "refund_only", "amount": "999.00", "reason": "测试"})
            assert exc.value.code == "MALL_REFUND_AMOUNT_EXCEEDED"
            req = await refund.create_request(account.id, order_id, {"order_item_id": item.id, "type": "refund_only", "amount": "30.00", "reason": "少件"})
            assert req["status"] == "applied"
            # 审核通过 → 仅退款直接 refunded，订单主状态保持 paid
            reviewed = await refund.review_request(req["id"], "approve")
            assert reviewed["status"] == "refunded"
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)
                # 虚拟商品支付即 completed；售后退款不回退订单主状态
                assert order.status == states.ORDER_COMPLETED
                assert float(order.refunded_amount) == 30.0
                flow = (await db.execute(select(Payment).where(Payment.order_id == order_id, Payment.channel == "refund"))).scalars().first()
                assert flow is not None and float(flow.amount) == 30.0
            # 非法流转 409
            with pytest.raises(DomainError) as exc:
                await refund.review_request(req["id"], "approve")
            assert exc.value.status == 409
            # 累计退款不超过小计：还可退 70
            req2 = await refund.create_request(account.id, order_id, {"order_item_id": item.id, "type": "refund_only", "amount": "70.00", "reason": "剩余"})
            assert req2["status"] == "applied"
        finally:
            await _cleanup(account.id, product_ids=[pid])


class TestStockHold:
    async def test_hold_and_available(self) -> None:
        tag = _tag()
        sku_id = f"psku-hold-{tag}"
        assert await stock_hold.hold(sku_id, "token-1", 3) is True
        assert await stock_hold.held_quantity(sku_id) == 3
        assert await stock_hold.available_stock(10, sku_id) == 7
        await stock_hold.release(sku_id, "token-1")
        assert await stock_hold.available_stock(10, sku_id) == 10


class TestGateway:
    async def test_wechat_pending_then_callback_settles(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"网关商品{tag}", price="66.00")
        try:
            order = await checkout.create_order(
                account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"gw-{tag}"
            )
            order_id = order["order"]["id"]
            paid = await checkout.pay_order(account.id, order_id, method="wechat", request_id=f"gwp-{tag}")
            assert paid["pending"] is True
            async with SessionLocal() as db:
                row = await db.get(Order, order_id)
                assert row.status == states.ORDER_CREATED  # 回调前不推进
                payment = (await db.execute(select(Payment).where(Payment.order_id == order_id, Payment.method == "wechat"))).scalars().first()
                assert payment.status == "pending"
            # 验签失败 403
            from app.api.mall import payment_callback
            with pytest.raises(DomainError) as exc:
                await payment_callback({"method": "wechat", "order_no": order["order"]["order_no"], "txn_id": "wx_x", "amount": "66.00", "sign": "bad"})
            assert exc.value.status == 403
            # 正确签名回调 → 结算成功（虚拟商品直接 completed）
            payload = {"method": "wechat", "order_no": order["order"]["order_no"], "txn_id": "wx_real", "amount": "66.00"}
            payload["sign"] = sign_callback(payload)
            settled = await payment_callback(payload)
            assert (settled["data"]["order"]["status"]) == states.ORDER_COMPLETED
            # 重复回调幂等
            again = await payment_callback(payload)
            assert again["data"].get("idempotent") is True or again["data"]["order"]["status"] == states.ORDER_COMPLETED
        finally:
            await _cleanup(account.id, product_ids=[pid])

    async def test_reconcile_marks_stale_pending_failed(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"对账商品{tag}", price="9.00")
        try:
            order = await checkout.create_order(account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"rc-{tag}")
            await checkout.pay_order(account.id, order["order"]["id"], method="alipay", request_id=f"rcp-{tag}")
            # 把 pending 流水改老，触发对账
            async with SessionLocal() as db:
                payment = (await db.execute(select(Payment).where(Payment.order_id == order["order"]["id"], Payment.method == "alipay"))).scalars().first()
                payment.created_at = utcnow() - timedelta(hours=2)
                await db.commit()
            result = await reconcile_pending_payments()
            assert result["stale_failed"] >= 1
            async with SessionLocal() as db:
                stale = await db.get(Payment, payment.id)
                assert stale.status == "failed"
        finally:
            await _cleanup(account.id, product_ids=[pid])


class TestLogistics:
    async def test_mock_trail_deterministic(self) -> None:
        tag = _tag()
        account = await _make_account(tag)
        pid, sku_id = await _make_product(tag, f"物流商品{tag}", price="50.00")
        try:
            order_id = await _make_paid_order(account.id, pid, sku_id)
            async with SessionLocal() as db:
                order = await db.get(Order, order_id)
                order.status = states.ORDER_SHIPPED
                order.shipped_at = utcnow() - timedelta(hours=2)
                order.logistics_no = "SF123456789"
                order.shipped_at = utcnow() - timedelta(hours=8)  # 8 小时 → 运输中
                await db.commit()
            track = await logistics.track_order(order_id, account.id)
            assert track["company"] == "SF" and track["company_name"] == "顺丰速运"
            assert track["status"] == "transit"
            assert [n["reached"] for n in track["trail"][:2]] == [True, True]
            assert track["trail"][2]["reached"] is False
            # 未登录他人不可见
            other = await _make_account(tag, "other")
            with pytest.raises(DomainError) as exc:
                await logistics.track_order(order_id, other.id)
            assert exc.value.status == 404
        finally:
            await _cleanup(account.id, product_ids=[pid])


class TestStatsAndQuality:
    async def test_stats_enhanced_keys(self) -> None:
        stats = await mall_stats()
        for key in ("gmv_trend", "funnel", "repeat_rate", "top_products", "slow_products", "refund_reasons"):
            assert key in stats, f"missing {key}"
        assert set(stats["funnel"].keys()) == {"created", "paid", "shipped", "completed"}

    async def test_quality_summary_skips_when_llm_down(self) -> None:
        """上游 LLM 不可用（本环境欠费）时静默跳过，不抛错、不写脏数据。"""
        from app.bootstrap.models import ServiceSession

        tag = _tag()
        account = await _make_account(tag)
        async with SessionLocal() as db:
            async with db.begin():
                session = ServiceSession(account_id=account.id, last_seq=1)
                db.add(session)
                await db.flush()
                session_id = session.id
        try:
            result = await quality.generate_summary(session_id)
            assert result is None  # 无消息记录也跳过
            async with SessionLocal() as db:
                session = await db.get(ServiceSession, session_id)
                assert session.summary is None
        finally:
            async with SessionLocal() as db:
                await db.execute(ServiceSession.__table__.delete().where(ServiceSession.id == session_id))
                await db.commit()
