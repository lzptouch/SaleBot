"""阶段 5 履约/自提/售后/面单打印后端测试（真实数据库 + Redis）。"""

from __future__ import annotations

import uuid
from decimal import Decimal

import pytest
from sqlalchemy import delete, select

from app.api import mall as user_api
from app.api.admin import mall as admin_api
from app.bootstrap.models import Order, OrderItem, Payment, Product
from app.modules.mall import after_sale, checkout, fulfillment, pickup, printing, refund, service, states
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import (
    MallDelivery,
    MallFaceSheetSender,
    MallFaceSheetTemplate,
    MallFreightRule,
    MallFreightTemplate,
    MallOrderLog,
    MallPrinter,
    MallPrintLog,
    MallRefundOrder,
    MallSelffetchShop,
    MallSelffetchVerifier,
    MallVerification,
    ProductSku,
)
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.outbox import OutboxEvent
from tests.helpers.mall_phase3 import cleanup, make_account, make_product


@pytest.fixture(autouse=True)
async def _drop_phase_test_audit_outbox():
    """清理本组测试产生的待消费审计转发事件，避免污染共享库 outbox 批处理断言。"""
    yield
    async with SessionLocal() as db:
        rows = (await db.execute(select(OutboxEvent).where(OutboxEvent.event_type == "audit.forward", OutboxEvent.status == "pending"))).scalars().all()
        for row in rows:
            if (row.payload or {}).get("actor_id") in {"test", "admin1", "test-restore", "p6-audit-tester"}:
                await db.delete(row)
        await db.commit()


def tag() -> str:
    return uuid.uuid4().hex[:10].upper()


@pytest.fixture(autouse=True)
async def _restore_feature_flags():
    original = await mall_settings.get_group_settings("features")
    yield
    values = {}
    for field in original["items"]:
        if field["sensitive"]:
            continue
        values[field["key"]] = original["values"][field["key"]]
    await mall_settings.save_group_settings("features", values)


async def _order_item(order_id: str) -> OrderItem:
    async with SessionLocal() as db:
        return await db.scalar(select(OrderItem).where(OrderItem.order_id == order_id))


async def _cleanup_order_extras(order_ids: list[str]) -> None:
    if not order_ids:
        return
    async with SessionLocal() as db:
        async with db.begin():
            await db.execute(delete(MallOrderLog).where(MallOrderLog.order_id.in_(order_ids)))
            await db.execute(delete(MallDelivery).where(MallDelivery.order_id.in_(order_ids)))
            await db.execute(delete(MallVerification).where(MallVerification.order_id.in_(order_ids)))
            await db.execute(delete(MallRefundOrder).where(MallRefundOrder.order_id.in_(order_ids)))
            await db.execute(delete(MallPrintLog).where(MallPrintLog.order_id.in_(order_ids)))


async def test_freight_template_order_shipping_snapshot() -> None:
    account = await make_account("p5", "freight")
    product_id, sku_id = await make_product("阶段5运费商品", price="100.00", stock=10, delivery_type="physical")
    template = await fulfillment.save_freight_template({
        "name": f"阶段5模板-{tag()}", "type": "region", "default_fee": "12.00", "free_threshold": "300.00",
        "rules": [{"region_code": "广东省", "fee": "6.00"}, {"region_code": "新疆", "fee": "25.00"}],
    })
    try:
        async with SessionLocal() as db:
            async with db.begin():
                product = await db.get(Product, product_id)
                product.freight_template_id = template["id"]
        result = await checkout.create_order(
            account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"frt-{tag()}",
            receiver_name="张三", receiver_phone="13800000000", receiver_address="广东省深圳市南山区科技园",
            delivery_type="express",
        )
        order = result["order"]
        assert Decimal(str(order["shipping_fee"])) == Decimal("6.00")
        assert Decimal(str(order["pay_amount"])) == Decimal("106.00")
        # 模板改价不影响已下订单快照
        await fulfillment.save_freight_template({"default_fee": "99.00", "rules": [{"region_code": "广东省", "fee": "99.00"}, {"region_code": "新疆", "fee": "25.00"}]}, template["id"])
        detail = await service.get_order_detail(order["id"], account.id)
        assert float(detail["shipping_fee"]) == 6.0
        assert any(item["action"] == "created" for item in detail["logs"])
        # 新疆地区规则
        result2 = await checkout.create_order(
            account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"frt-{tag()}",
            receiver_name="李四", receiver_phone="13800000001", receiver_address="新疆乌鲁木齐", delivery_type="express",
        )
        assert float(result2["order"]["shipping_fee"]) == 25.0
        # 免运费门槛（买 3 件小计 300）
        result3 = await checkout.create_order(
            account.id, [{"sku_id": sku_id, "quantity": 3}], request_id=f"frt-{tag()}",
            receiver_name="王五", receiver_phone="13800000002", receiver_address="广东省深圳市", delivery_type="express",
        )
        assert float(result3["order"]["shipping_fee"]) == 0.0
        # 模板被商品引用时不可删除
        with pytest.raises(DomainError) as exc:
            await fulfillment.delete_freight_template(template["id"])
        assert exc.value.code == "MALL_FREIGHT_TEMPLATE_IN_USE"
        order_ids = [order["id"], result2["order"]["id"], result3["order"]["id"]]
    finally:
        await _cleanup_order_extras(locals().get("order_ids", []))
        await cleanup(account.id, product_ids=[product_id])
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(delete(MallFreightRule).where(MallFreightRule.template_id == template["id"]))
                await db.execute(delete(MallFreightTemplate).where(MallFreightTemplate.id == template["id"]))


async def test_ship_idempotent_delivery_logs_notes_change_and_soft_delete() -> None:
    account = await make_account("p5", "ship")
    product_id, sku_id = await make_product("阶段5发货商品", price="50.00", stock=5, delivery_type="physical")
    result = await checkout.create_order(
        account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"ship-{tag()}",
        receiver_name="收货人", receiver_phone="13900000000", receiver_address="北京市朝阳区",
    )
    order_id = result["order"]["id"]
    try:
        await checkout.pay_order(account.id, order_id, method="mock")
        shipped = await fulfillment.ship_order(order_id, "SF123456789", company_code="SF", actor_id="admin1", actor_role="admin")
        assert shipped["order"]["status"] == states.ORDER_SHIPPED
        assert shipped["order"]["shipping_status"] == "shipped"
        assert shipped["delivery"]["tracking_no"] == "SF123456789"
        assert shipped["delivery"]["company_name"] == "顺丰速运"
        again = await fulfillment.ship_order(order_id, "SF123456789", company_code="SF")
        assert again["idempotent"] is True
        with pytest.raises(DomainError) as exc:
            await fulfillment.ship_order(order_id, "SF999999999", company_code="SF")
        assert exc.value.code == "MALL_ORDER_ALREADY_SHIPPED"
        changed = await fulfillment.change_delivery(order_id, {"company_code": "YD", "tracking_no": "YD88888888"})
        assert changed["delivery"]["company_code"] == "YD"
        assert changed["order"]["logistics_no"] == "YD88888888"
        await fulfillment.add_admin_note(order_id, "客户要求工作日送达", "admin1")
        detail = await service.get_order_detail(order_id, admin_view=True)
        assert detail["admin_remark"] == "客户要求工作日送达"
        actions = [log["action"] for log in detail["logs"]]
        assert "paid" in actions and "shipped" in actions and "delivery_changed" in actions and "admin_note" in actions
        assert len(detail["deliveries"]) == 1
        # 用户端日志隐藏管理员备注
        user_detail = await service.get_order_detail(order_id, account.id)
        assert "admin_note" not in [log["action"] for log in user_detail["logs"]]
        # 已支付/已发货订单不可软删
        with pytest.raises(DomainError) as exc2:
            await fulfillment.soft_delete_order(order_id, "admin1")
        assert exc2.value.code == "MALL_ORDER_DELETE_NOT_ALLOWED"
        # 未支付订单可软删并恢复
        second = await checkout.create_order(
            account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"ship-{tag()}",
            receiver_name="收货人", receiver_phone="13900000000", receiver_address="北京市朝阳区",
        )
        second_id = second["order"]["id"]
        deleted = await fulfillment.soft_delete_order(second_id, "admin1")
        assert deleted["deleted"] is True
        listing = await service.list_orders("", admin_view=True, include_deleted=False)
        assert second_id not in [item["id"] for item in listing["items"]]
        await fulfillment.restore_order(second_id, "admin1")
    finally:
        await _cleanup_order_extras([order_id, locals().get("second_id", "")])
        await cleanup(account.id, product_ids=[product_id])


async def test_selffetch_order_verify_idempotent_and_cross_shop_forbidden() -> None:
    await mall_settings.save_group_settings("features", {"mall.features.selffetch": True}, actor_id="test")
    account = await make_account("p5", "pickup")
    verifier_account = await make_account("p5", "verifier")
    other_verifier = await make_account("p5", "verifier2")
    product_id, sku_id = await make_product("阶段5自提商品", price="30.00", stock=5, delivery_type="physical")
    shop_a = await pickup.save_shop({"name": f"阶段5门店A-{tag()}", "address": "A路1号", "business_hours": "9-18"})
    shop_b = await pickup.save_shop({"name": f"阶段5门店B-{tag()}", "address": "B路2号"})
    verifier_a = await pickup.save_verifier({"shop_id": shop_a["id"], "account_id": verifier_account.id})
    verifier_b = await pickup.save_verifier({"shop_id": shop_b["id"], "account_id": other_verifier.id})
    order_id = ""
    try:
        result = await checkout.create_order(
            account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"pik-{tag()}",
            delivery_type="selffetch", selffetch_shop_id=shop_a["id"],
        )
        order_id = result["order"]["id"]
        assert result["order"]["delivery_type"] == "selffetch"
        assert result["order"]["verification_code"]
        assert float(result["order"]["shipping_fee"]) == 0.0
        code_before_pay = await pickup.user_order_code(order_id, account.id)
        assert code_before_pay["verification_code"] == ""
        await checkout.pay_order(account.id, order_id, method="mock")
        code_info = await pickup.user_order_code(order_id, account.id)
        code = code_info["verification_code"]
        assert len(code) == 8 and code_info["status"] == states.ORDER_PAID
        # 跨店核销被拒绝
        with pytest.raises(DomainError) as exc:
            await pickup.verify_order(code, verifier_account_id=other_verifier.id, actor_role="agent")
        assert exc.value.code == "MALL_SELFFETCH_FORBIDDEN"
        # 越权查看指定门店订单被拒绝
        with pytest.raises(DomainError) as exc_list:
            await pickup.verifiable_orders(other_verifier.id, actor_role="agent", shop_id=shop_a["id"])
        assert exc_list.value.code == "MALL_SELFFETCH_FORBIDDEN"
        verified = await pickup.verify_order(code, verifier_account_id=verifier_account.id, actor_role="agent")
        assert verified["idempotent"] is False
        assert verified["order"]["status"] == states.ORDER_COMPLETED
        assert verified["order"]["verification_status"] == "verified"
        assert verified["verification"]["shop_id"] == shop_a["id"]
        repeat = await pickup.verify_order(code, verifier_account_id=verifier_account.id, actor_role="agent")
        assert repeat["idempotent"] is True
        after_code = await pickup.user_order_code(order_id, account.id)
        assert after_code["verified"] is True and after_code["verification_code"] == ""
        logs = await pickup.list_verifications(order_id=order_id)
        assert logs["total"] == 1
        user_logs = [log["action"] for log in await fulfillment.list_order_logs(order_id, user_view=True)]
        assert "verified" in user_logs
    finally:
        await _cleanup_order_extras([order_id])
        await cleanup(account.id, verifier_account.id, other_verifier.id, product_ids=[product_id])
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(delete(MallSelffetchVerifier).where(MallSelffetchVerifier.id.in_([verifier_a["id"], verifier_b["id"]])))
                await db.execute(delete(MallSelffetchShop).where(MallSelffetchShop.id.in_([shop_a["id"], shop_b["id"]])))


async def test_after_sale_return_flow_logistics_stock_refund_order_and_reapply() -> None:
    account = await make_account("p5", "aftersale")
    product_id, sku_id = await make_product("阶段5售后退货", price="50.00", stock=5, delivery_type="physical")
    result = await checkout.create_order(
        account.id, [{"sku_id": sku_id, "quantity": 2}], request_id=f"as-{tag()}",
        receiver_name="退货人", receiver_phone="13700000000", receiver_address="上海市浦东新区",
    )
    order_id = result["order"]["id"]
    try:
        await checkout.pay_order(account.id, order_id, method="mock")
        item = await _order_item(order_id)
        request = await refund.create_request(account.id, order_id, {
            "order_item_id": item.id, "type": "return_refund", "reason": "尺寸不合适", "amount": "50.00",
            "quantity": 1, "evidence_images": ["/uploads/evidence.png"],
        })
        assert request["status"] == "applied" and request["quantity"] == 1
        # 进行中时不可重复申请同一明细
        with pytest.raises(DomainError) as exc:
            await refund.create_request(account.id, order_id, {"order_item_id": item.id, "type": "refund_only", "reason": "重复", "amount": "10.00"})
        assert exc.value.code == "MALL_REFUND_ACTIVE_EXISTS"
        approved = await refund.review_request(request["id"], "approve", "同意退货")
        assert approved["status"] == "approved"
        # 填写退货物流
        returned = await after_sale.submit_return_logistics(account.id, request["id"], {"company_code": "SF", "tracking_no": "SF55555555"})
        assert returned["return_tracking_no"] == "SF55555555"
        async with SessionLocal() as db:
            sku_before = await db.get(ProductSku, sku_id)
            stock_before = sku_before.stock
        received = await refund.confirm_receipt(request["id"], "已收货")
        assert received["status"] == "refunded"
        async with SessionLocal() as db:
            sku_after = await db.get(ProductSku, sku_id)
            order = await db.get(Order, order_id)
            refund_order = await db.scalar(select(MallRefundOrder).where(MallRefundOrder.request_id == request["id"]))
            assert sku_after.stock == stock_before + 1
            assert order.refund_status == "partial" and order.status == states.ORDER_PAID
            assert refund_order is not None and refund_order.status == "success"
            assert Decimal(str(order.refunded_amount)) == Decimal("50.00")
        detail = await after_sale.get_request_detail(request["id"], admin=True)
        assert "applied" in [log["action"] for log in detail["logs"]]
        assert "return_logistics" in [log["action"] for log in detail["logs"]]
        assert "refunded" in [log["action"] for log in detail["logs"]]
        assert detail["refund_orders"][0]["status"] == "success"

        # 另一明细/再次申请路径：取消后再次申请
        request2 = await refund.create_request(account.id, order_id, {"order_item_id": item.id, "type": "refund_only", "reason": "补退", "amount": "20.00"})
        cancelled = await refund.cancel_request(account.id, request2["id"])
        assert cancelled["status"] == "cancelled"
        reapplied = await after_sale.reapply_request(account.id, request2["id"])
        assert reapplied["status"] == "applied" and reapplied["reapplied_from"] == request2["id"]
        # 拒绝收货
        rejected = await after_sale.reject_receipt(reapplied["id"], "商品完好但拒绝") if reapplied["type"] == "return_refund" else None
        # 仅退款单不适用拒绝收货，改为审核拒绝
        if rejected is None:
            rejected = await refund.review_request(reapplied["id"], "reject", "不符合退货条件")
        assert rejected["status"] in {"rejected", "receipt_rejected"}
    finally:
        await _cleanup_order_extras([order_id])
        await cleanup(account.id, product_ids=[product_id])


async def test_refund_channel_failure_retry_is_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    account = await make_account("p5", "retry")
    product_id, sku_id = await make_product("阶段5退款失败重试", price="80.00", stock=5)
    result = await checkout.create_order(account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"rf-{tag()}")
    order_id = result["order"]["id"]
    try:
        await checkout.pay_order(account.id, order_id, method="mock")
        item = await _order_item(order_id)
        request = await refund.create_request(account.id, order_id, {"order_item_id": item.id, "type": "refund_only", "reason": "重试测试", "amount": "80.00"})

        async def boom(*args, **kwargs):
            raise RuntimeError("渠道超时")

        monkeypatch.setattr(refund, "_channel_refund", boom)
        failed = await refund.review_request(request["id"], "approve")
        assert failed["status"] == "approved"
        async with SessionLocal() as db:
            refund_order = await db.scalar(select(MallRefundOrder).where(MallRefundOrder.request_id == request["id"]))
            assert refund_order.status == "failed"
            refund_order_id = refund_order.id
            order = await db.get(Order, order_id)
            assert Decimal(str(order.refunded_amount)) == Decimal("0.00")
        async def ok(*args, **kwargs):
            return {"success": True, "channel_refund_no": "OK-RETRY"}

        monkeypatch.setattr(refund, "_channel_refund", ok)
        retried = await after_sale.retry_refund_order(refund_order_id)
        assert retried["status"] == "success"
        retried_again = await after_sale.retry_refund_order(refund_order_id)
        assert retried_again["status"] == "success"
        async with SessionLocal() as db:
            order = await db.get(Order, order_id)
            assert Decimal(str(order.refunded_amount)) == Decimal("80.00")
            count = await db.scalar(select(MallRefundOrder.id).where(MallRefundOrder.request_id == request["id"]))
            assert count is not None
            payment_rows = (await db.execute(select(Payment).where(Payment.order_id == order_id, Payment.channel == "refund"))).scalars().all()
            assert len(payment_rows) == 1
    finally:
        await _cleanup_order_extras([order_id])
        await cleanup(account.id, product_ids=[product_id])


async def test_print_and_face_sheet_idempotency_and_degradation() -> None:
    await mall_settings.save_group_settings("features", {"mall.features.print": True, "mall.features.face_sheet": True}, actor_id="test")
    account = await make_account("p5", "print")
    product_id, sku_id = await make_product("阶段5打印商品", price="20.00", stock=5, delivery_type="physical")
    result = await checkout.create_order(
        account.id, [{"sku_id": sku_id, "quantity": 1}], request_id=f"prt-{tag()}",
        receiver_name="打印收货人", receiver_phone="13600000000", receiver_address="浙江省杭州市",
    )
    order_id = result["order"]["id"]
    printer_id = template_id = sender_id = ""
    bad_id = ""
    try:
        await checkout.pay_order(account.id, order_id, method="mock")
        printer = await printing.save_printer({"name": f"阶段5打印机-{tag()}", "sn": "SN-TEST-1", "provider": "mock", "config": {"api_key": "super-secret"}})
        printer_id = printer["id"]
        assert printer["config"]["api_key"] == "******" and "super-secret" not in str(printer)
        async with SessionLocal() as db:
            stored = await db.get(MallPrinter, printer_id)
            assert "super-secret" not in (stored.config_encrypted or "")
        tested = await printing.test_print(printer_id, "测试小票", operator_id="admin1")
        assert tested["log"]["status"] == "success"
        first = await printing.print_order(printer_id, order_id, request_id="req-1", operator_id="admin1")
        second = await printing.print_order(printer_id, order_id, request_id="req-1", operator_id="admin1")
        assert first["idempotent"] is False and second["idempotent"] is True
        assert first["log"]["id"] == second["log"]["id"]
        third = await printing.print_order(printer_id, order_id, request_id="req-2", operator_id="admin1")
        assert third["log"]["id"] != first["log"]["id"]
        # 非 mock 服务商明确降级并记录失败
        bad = await printing.save_printer({"name": f"阶段5外部打印机-{tag()}", "sn": "SN-X", "provider": "feie"})
        bad_id = bad["id"]
        with pytest.raises(DomainError) as exc:
            await printing.print_order(bad["id"], order_id, request_id="req-fail", operator_id="admin1")
        assert exc.value.code == "MALL_PRINT_FAILED"
        logs = await printing.list_print_logs(order_id=order_id, status="failed")
        assert logs["total"] >= 1
        # 电子面单：未配置模板明确不可用
        sender = await printing.save_sender({"name": "阶段5仓库", "mobile": "13500000000", "address": "仓库路1号", "company_code": "SF", "is_default": True})
        sender_id = sender["id"]
        with pytest.raises(DomainError) as exc2:
            await printing.generate_face_sheet(order_id, operator_id="admin1")
        assert exc2.value.code == "MALL_FACE_SHEET_UNCONFIGURED"
        template = await printing.save_template({"company_code": "SF", "template_id": "TPL-SF-1", "provider": "mock", "config": {"secret": "x"}})
        template_id = template["id"]
        assert template["config"]["secret"] == "******"
        sheet = await printing.generate_face_sheet(order_id, operator_id="admin1")
        assert sheet["mock"] is True and sheet["sender"]["name"] == "阶段5仓库"
        assert sheet["order"]["order_no"]
        async with SessionLocal() as db:
            await db.execute(delete(MallPrinter).where(MallPrinter.id == bad["id"]))
    finally:
        await _cleanup_order_extras([order_id])
        await cleanup(account.id, product_ids=[product_id])
        async with SessionLocal() as db:
            async with db.begin():
                printer_ids = [pid for pid in (printer_id, bad_id) if pid]
                if printer_ids:
                    await db.execute(delete(MallPrintLog).where(MallPrintLog.printer_id.in_(printer_ids)))
                    await db.execute(delete(MallPrinter).where(MallPrinter.id.in_(printer_ids)))
                if template_id:
                    await db.execute(delete(MallFaceSheetTemplate).where(MallFaceSheetTemplate.id == template_id))
                if sender_id:
                    await db.execute(delete(MallFaceSheetSender).where(MallFaceSheetSender.id == sender_id))


async def test_express_companies_lazy_seed_works_on_empty_table(monkeypatch: pytest.MonkeyPatch) -> None:
    """回归：空表时 GET /admin/mall/express-companies 不能因同一 Session 重复 begin 而 500。"""
    from app.modules.mall import fulfillment as fulfillment_service
    from app.modules.mall.models import MallDelivery, MallExpressCompany

    async with SessionLocal() as db:
        originals = (await db.execute(select(MallExpressCompany))).scalars().all()
        original_data = [{k: getattr(row, k) for k in ("id", "code", "name", "logo_url", "tracking_url", "status", "sort_order")} for row in originals]
    async with SessionLocal() as db:
        async with db.begin():
            await db.execute(delete(MallDelivery))
            await db.execute(delete(MallExpressCompany))
    try:
        seeded = await fulfillment_service.list_express_companies(admin=True)
        assert len(seeded) == len(fulfillment_service.logistics.COMPANIES)
        assert {"SF", "YD", "ZT"}.issubset({row["code"] for row in seeded})
        again = await fulfillment_service.list_express_companies(admin=True)
        assert len(again) == len(seeded)
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                await db.execute(delete(MallExpressCompany))
                if original_data:
                    for data in original_data:
                        db.add(MallExpressCompany(**data))
                await db.flush()


def test_phase5_routes_registered() -> None:
    user_paths = {getattr(route, "path", "") for route in user_api.router.routes}
    admin_paths = {getattr(route, "path", "") for route in admin_api.router.routes}
    for path in (
        "/api/v1/mall/selffetch/shops", "/api/v1/mall/selffetch/orders/{order_id}/code",
        "/api/v1/mall/refund-requests/{request_id}/return-logistics", "/api/v1/mall/refund-requests/{request_id}/reapply",
        "/api/v1/mall/refund-requests/{request_id}", "/api/v1/mall/site-config",
    ):
        assert path in user_paths, path
    for path in (
        "/api/v1/admin/mall/freight-templates", "/api/v1/admin/mall/express-companies", "/api/v1/admin/mall/deliveries",
        "/api/v1/admin/mall/orders/{order_id}/logs", "/api/v1/admin/mall/orders/{order_id}/notes",
        "/api/v1/admin/mall/orders/{order_id}/change-delivery", "/api/v1/admin/mall/orders/export",
        "/api/v1/admin/mall/selffetch/shops", "/api/v1/admin/mall/selffetch/verifiers",
        "/api/v1/admin/mall/selffetch/verifiable-orders", "/api/v1/admin/mall/selffetch/verify", "/api/v1/admin/mall/verifications",
        "/api/v1/admin/mall/refund-orders", "/api/v1/admin/mall/refund-orders/{refund_order_id}/retry",
        "/api/v1/admin/mall/refund-requests/{request_id}/reject-receipt", "/api/v1/admin/mall/refund-requests/{request_id}/logs",
        "/api/v1/admin/mall/face-sheet/senders", "/api/v1/admin/mall/face-sheet/templates", "/api/v1/admin/mall/face-sheet/generate",
        "/api/v1/admin/mall/printers", "/api/v1/admin/mall/printers/{printer_id}/print", "/api/v1/admin/mall/printers/{printer_id}/test",
        "/api/v1/admin/mall/print-logs",
    ):
        assert path in admin_paths, path
