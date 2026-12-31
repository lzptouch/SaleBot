"""会员资产、充值回调、提现与统一流水的集成测试（真实 MySQL）。"""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.api.mall import payment_callback
from app.bootstrap.models import Account, Order, OrderItem, Payment, Product
from app.modules.mall import checkout, member, recharge, service, wallet, withdraw
from app.modules.mall.models import (
    AccountBalance,
    MallAccountLog,
    MallMemberProfile,
    MallPointAccount,
    MallPointFlow,
    MallRechargeOrder,
    MallRechargeTemplate,
    MallWithdrawRequest,
    ProductSku,
)
from app.modules.mall.payments import sign_callback
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _tag() -> str:
    return f"MR-{uuid.uuid4().hex[:10].upper()}"


async def _make_account() -> Account:
    async with SessionLocal() as db:
        async with db.begin():
            account = Account(
                username=f"mr_{uuid.uuid4().hex[:12]}",
                password_hash="x",
                roles=["user"],
                primary_role="user",
                display_name="会员充值测试用户",
            )
            db.add(account)
            await db.flush()
            return account


async def _make_product(price: str = "100.00", stock: int = 5) -> tuple[str, str]:
    async with SessionLocal() as db:
        async with db.begin():
            product = Product(
                sku=_tag(),
                title=f"会员价商品-{uuid.uuid4().hex[:5]}",
                price=Decimal(price),
                min_price=Decimal(price),
                stock=stock,
                status="on",
                delivery_type="virtual",
            )
            db.add(product)
            await db.flush()
            sku = ProductSku(
                product_id=product.id,
                code=_tag(),
                spec_text="标准版",
                price=Decimal(price),
                stock=stock,
                status="on",
            )
            db.add(sku)
            await db.flush()
            return product.id, sku.id


async def _cleanup(
    *account_ids: str,
    product_ids: list[str] | None = None,
    template_ids: list[str] | None = None,
) -> None:
    async with SessionLocal() as db:
        if account_ids:
            order_ids = (
                await db.execute(select(Order.id).where(Order.account_id.in_(account_ids)))
            ).scalars().all()
            if order_ids:
                await db.execute(delete(OrderItem).where(OrderItem.order_id.in_(order_ids)))
                await db.execute(delete(Order).where(Order.id.in_(order_ids)))
            for model in (
                MallAccountLog,
                MallPointFlow,
                MallPointAccount,
                Payment,
                MallWithdrawRequest,
                MallRechargeOrder,
                AccountBalance,
                MallMemberProfile,
            ):
                await db.execute(model.__table__.delete().where(model.account_id.in_(account_ids)))
            await db.execute(delete(Account).where(Account.id.in_(account_ids)))
        if product_ids:
            await db.execute(delete(ProductSku).where(ProductSku.product_id.in_(product_ids)))
            await db.execute(delete(Product).where(Product.id.in_(product_ids)))
        if template_ids:
            await db.execute(
                delete(MallRechargeTemplate).where(MallRechargeTemplate.id.in_(template_ids))
            )
        await db.commit()


async def test_member_level_discount_and_pay_password() -> None:
    account = await _make_account()
    pid, sku_id = await _make_product("100.00")
    try:
        profile = await member.get_profile(account.id)
        assert profile["level"]["name"] == "普通会员"
        assert profile["pay_password_set"] is False

        await member.set_pay_password(account.id, "123456")
        await member.verify_pay_password(account.id, "123456")
        with pytest.raises(DomainError) as exc:
            await member.verify_pay_password(account.id, "654321")
        assert exc.value.code == "MALL_PAY_PASSWORD_INVALID"

        adjusted = await member.adjust_member(account.id, growth_delta=1000)
        assert adjusted["level"]["name"] == "白银会员"
        preview = await checkout.preview_checkout(
            account.id, [{"sku_id": sku_id, "quantity": 1}]
        )
        assert preview["member_discount"] == 2.0
        assert preview["pay_amount"] == 98.0

        created = await checkout.create_order(
            account.id,
            [{"sku_id": sku_id, "quantity": 1}],
            request_id=f"member-{uuid.uuid4().hex}",
        )
        assert created["order"]["member_discount"] == 2.0
        assert created["order"]["coupon_discount"] == 0.0
        assert created["order"]["pay_amount"] == 98.0
        await checkout.pay_order(account.id, created["order"]["id"], method="mock")
        after = await member.get_profile(account.id)
        assert after["growth_value"] == 1098
        assert after["level"]["name"] == "白银会员"
        flows = await wallet.list_logs(account.id, asset_type="growth")
        assert flows["total"] == 2
    finally:
        await _cleanup(account.id, product_ids=[pid])


async def test_recharge_mock_is_idempotent_and_credits_bonuses() -> None:
    account = await _make_account()
    template = await recharge.save_template(
        {
            "title": f"测试充值-{_tag()}",
            "amount": 100,
            "bonus_amount": 10,
            "points_bonus": 5,
            "growth_bonus": 100,
        }
    )
    try:
        first = await recharge.create_order(account.id, template["id"], request_id="rc-1")
        second = await recharge.create_order(account.id, template["id"], request_id="rc-1")
        assert first["idempotent"] is False
        assert second["idempotent"] is True
        assert second["id"] == first["id"]

        paid = await recharge.pay_order(account.id, first["id"], "mock")
        assert paid["status"] == "paid"
        assert paid["pending"] is False
        again = await recharge.pay_order(account.id, first["id"], "mock")
        assert again["idempotent"] is True

        balance = await checkout.get_balance(account.id)
        assert balance["balance"] == 110.0
        assert balance["total_recharge"] == 100.0
        points = await _points_balance(account.id)
        assert points == 5
        profile = await member.get_profile(account.id)
        assert profile["growth_value"] == 100
        logs = await wallet.list_logs(account.id, asset_type="balance")
        assert logs["total"] == 1
        assert logs["items"][0]["change"] == 110.0
    finally:
        await _cleanup(account.id, template_ids=[template["id"]])


async def _points_balance(account_id: str) -> int:
    async with SessionLocal() as db:
        row = await db.scalar(
            select(MallPointAccount).where(MallPointAccount.account_id == account_id)
        )
        return int(row.balance or 0) if row else 0


async def test_recharge_callback_concurrent_idempotency() -> None:
    account = await _make_account()
    template = await recharge.save_template(
        {
            "title": f"回调充值-{_tag()}",
            "amount": 50,
            "bonus_amount": 5,
            "points_bonus": 10,
            "growth_bonus": 50,
        }
    )
    try:
        order = await recharge.create_order(account.id, template["id"])
        paid = await recharge.pay_order(account.id, order["id"], "wechat")
        assert paid["pending"] is True
        payload = {
            "method": "wechat",
            "order_no": order["recharge_no"],
            "txn_id": f"wx_{uuid.uuid4().hex[:12]}",
            "amount": "50.00",
        }
        payload["sign"] = sign_callback(payload)
        results = await asyncio.gather(
            payment_callback(payload), payment_callback(payload)
        )
        assert all(item["data"]["status"] == "paid" for item in results)
        balance = await checkout.get_balance(account.id)
        assert balance["balance"] == 55.0
        assert await _points_balance(account.id) == 10
        assert (await member.get_profile(account.id))["growth_value"] == 50
        async with SessionLocal() as db:
            payment = await db.scalar(
                select(Payment).where(Payment.order_id == order["id"], Payment.method == "wechat")
            )
            assert payment.status == "success"
        assert (await wallet.list_logs(account.id, asset_type="balance"))["total"] == 1
    finally:
        await _cleanup(account.id, template_ids=[template["id"]])


async def test_withdraw_freeze_review_pay_and_reject() -> None:
    account = await _make_account()
    try:
        await checkout.recharge_balance(account.id, 200)
        await member.set_pay_password(account.id, "123456")
        first = await withdraw.apply(
            account.id,
            50,
            pay_password="123456",
            channel="manual",
            account_info="测试银行卡 6222****0001",
            request_id="wd-1",
        )
        repeat = await withdraw.apply(
            account.id,
            50,
            pay_password="123456",
            channel="manual",
            account_info="测试银行卡 6222****0001",
            request_id="wd-1",
        )
        assert repeat["idempotent"] is True
        snapshot = await checkout.get_balance(account.id)
        assert snapshot["balance"] == 200.0
        assert snapshot["frozen"] == 50.0

        approved = await withdraw.review(first["id"], "approve", reviewer_id="admin_test")
        assert approved["status"] == "approved"
        paid = await withdraw.pay(first["id"], operator_id="admin_test", note="线下打款完成")
        assert paid["status"] == "paid"
        after = await checkout.get_balance(account.id)
        assert after["balance"] == 150.0
        assert after["frozen"] == 0.0

        second = await withdraw.apply(
            account.id,
            30,
            pay_password="123456",
            channel="manual",
            account_info="测试银行卡 6222****0001",
        )
        rejected = await withdraw.review(
            second["id"], "reject", reviewer_id="admin_test", note="账户信息有误"
        )
        assert rejected["status"] == "rejected"
        final = await checkout.get_balance(account.id)
        assert final["balance"] == 150.0
        assert final["frozen"] == 0.0
        with pytest.raises(DomainError) as exc:
            await withdraw.apply(
                account.id,
                10,
                pay_password="000000",
                channel="manual",
                account_info="测试银行卡",
            )
        assert exc.value.code == "MALL_PAY_PASSWORD_INVALID"
    finally:
        await _cleanup(account.id)


async def test_refund_returns_balance_and_writes_ledger() -> None:
    account = await _make_account()
    pid, sku_id = await _make_product("88.00")
    try:
        await checkout.recharge_balance(account.id, 100)
        created = await checkout.create_order(
            account.id,
            [{"sku_id": sku_id, "quantity": 1}],
            request_id=f"refund-{uuid.uuid4().hex}",
        )
        await checkout.pay_order(account.id, created["order"]["id"], method="balance")
        mid = await checkout.get_balance(account.id)
        assert mid["balance"] == 12.0
        refunded = await service.refund_order(created["order"]["id"], "测试退款")
        assert refunded["order"]["status"] == "refunded"
        after = await checkout.get_balance(account.id)
        assert after["balance"] == 100.0
        logs = await wallet.list_logs(account.id, asset_type="balance")
        reasons = {item["reason"] for item in logs["items"]}
        assert {"demo_recharge", "order_pay", "order_refund"} <= reasons
    finally:
        await _cleanup(account.id, product_ids=[pid])
