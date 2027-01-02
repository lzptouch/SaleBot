"""下单与支付编排：金额计算、库存条件扣减、幂等下单、支付流水与状态推进。

并发正确性要点：
- 库存扣减用单条条件 UPDATE（`WHERE stock >= n`），避免「先查后改」的 TOCTOU 超卖；
- 幂等键由数据库 UNIQUE 约束兜底，并发重复提交在 INSERT 时抛 IntegrityError；
- 金额是纯函数，在事务外先算好，缩短持锁时间。
"""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.bootstrap.models import CartItem, Order, OrderItem, Product
from app.modules.mall import catalog, marketing, member, notify, pricing, promotion, states, wallet
from app.modules.mall import points as points_engine
from app.modules.mall import settings as mall_settings
from app.modules.mall.models import AccountBalance, MallAddress, MallUserCoupon, Payment, ProductSku
from app.modules.mall.money import money
from app.modules.mall.payments import get_channel
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.serialization import model_dict

# 支付超时窗口（分钟）
PAY_EXPIRE_MINUTES = 30


async def _redeem_points(account_id: str, total: Decimal, points_to_use: int) -> tuple[int, Decimal]:
    """结算试算阶段的积分抵扣校验：返回 (实际使用积分, 抵扣金额)。在事务外先算好。"""
    if not points_to_use or points_to_use <= 0:
        return 0, Decimal("0.00")
    return await points_engine.redeem_discount(account_id, total, int(points_to_use))


def gen_order_no() -> str:
    """订单号：时间戳 + 随机后缀，格式与既有报价单 quote_no 保持同族风格。"""
    return f"SO{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}"


def gen_payment_no() -> str:
    return f"PY{utcnow().strftime('%Y%m%d%H%M%S')}{gen_id('')[-6:].upper()}"


async def _resolve_items(db, account_id: str, raw_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """解析下单条目：校验商品 / 规格在售，取成交价，算小计。"""
    resolved: list[dict[str, Any]] = []
    for item in raw_items[:50]:
        sku_id = str(item.get("sku_id") or "").strip()
        quantity = max(1, min(999, int(item.get("quantity", 1))))
        product_id = str(item.get("product_id") or "").strip()
        sku = await db.get(ProductSku, sku_id) if sku_id else None
        if sku:
            product = await db.get(Product, sku.product_id)
        else:
            product = await db.get(Product, product_id) if product_id else None
        if not product or product.status != catalog.STATUS_ON:
            raise DomainError("MALL_PRODUCT_NOT_FOUND", "下单包含不存在或已下架的商品", 422)
        if sku and sku.status != catalog.STATUS_ON:
            raise DomainError("MALL_SKU_NOT_FOUND", "下单包含已下架的商品规格", 422)
        price = money(sku.price if sku else product.price)
        resolved.append(
            {
                "product": product,
                "sku": sku,
                "quantity": quantity,
                "price": price,
                "subtotal": money(price * quantity),
            }
        )
    return resolved


async def create_order(
    account_id: str,
    raw_items: list[dict[str, Any]],
    *,
    request_id: str = "",
    receiver_name: str = "",
    receiver_phone: str = "",
    receiver_address: str = "",
    remark: str = "",
    source: str = "mall",
    user_coupon_id: str = "",
    address_id: str = "",
    points_to_use: int = 0,
    order_source: str = "h5",
    delivery_type: str = "",
    selffetch_shop_id: str = "",
) -> dict[str, Any]:
    """创建订单：单事务内完成计价 → 扣库存 → 锁券 → 写订单 → 写明细。

    幂等键为 `account_id:request_id`，命中已存在订单直接返回，不重复扣库存。
    阶段 5：支持运费快照、自提门店（不要求收货地址）与订单类型/来源投影。
    """
    if not raw_items:
        raise DomainError("VALIDATION_ERROR", "订单必须包含至少一件商品", 422)
    if delivery_type == "selffetch":
        await mall_settings.ensure_feature("selffetch", "自提功能未开启")
    idempotency_key = f"{account_id}:{request_id}" if request_id else None

    async with SessionLocal() as db:
        async with db.begin():
            if idempotency_key:
                existing = await db.scalar(
                    select(Order).where(Order.idempotency_key == idempotency_key)
                )
                if existing:
                    items = (
                        await db.execute(select(OrderItem).where(OrderItem.order_id == existing.id))
                    ).scalars().all()
                    return {"order": model_dict(existing), "items": [model_dict(i) for i in items], "idempotent": True}

            if address_id:
                address = await db.get(MallAddress, address_id)
                if not address or address.account_id != account_id:
                    raise DomainError("MALL_ADDRESS_NOT_FOUND", "收货地址不存在", 404)
                receiver_name = receiver_name or address.receiver_name
                receiver_phone = receiver_phone or address.receiver_phone
                receiver_address = receiver_address or f"{address.region}{address.detail}"

            resolved = await _resolve_items(db, account_id, raw_items)
            has_physical = any(entry["product"].delivery_type == states.DELIVERY_PHYSICAL for entry in resolved)
            chosen_delivery = delivery_type or ("express" if has_physical else "virtual")
            if chosen_delivery not in {"express", "selffetch", "virtual"}:
                raise DomainError("VALIDATION_ERROR", "配送方式只能是 express / selffetch / virtual", 422)
            if chosen_delivery == "selffetch":
                if not has_physical or any(entry["product"].delivery_type != states.DELIVERY_PHYSICAL for entry in resolved):
                    raise DomainError("VALIDATION_ERROR", "自提订单仅支持实物商品", 422)
                from app.modules.mall.models import MallSelffetchShop

                shop = await db.get(MallSelffetchShop, selffetch_shop_id) if selffetch_shop_id else None
                if not shop or shop.status != "on":
                    raise DomainError("MALL_SELFFETCH_SHOP_NOT_FOUND", "请选择可用的自提门店", 422)

            # 逐项条件扣库存：单条 UPDATE 内完成判断与扣减
            for entry in resolved:
                sku: ProductSku | None = entry["sku"]
                quantity = entry["quantity"]
                if sku:
                    result = await db.execute(
                        update(ProductSku)
                        .where(
                            ProductSku.id == sku.id,
                            ProductSku.stock >= quantity,
                            ProductSku.status == catalog.STATUS_ON,
                        )
                        .values(
                            stock=ProductSku.stock - quantity,
                            sold=ProductSku.sold + quantity,
                        )
                    )
                    if result.rowcount == 0:
                        raise DomainError("MALL_OUT_OF_STOCK", f"商品「{entry['product'].title}」库存不足", 409)
                else:
                    result = await db.execute(
                        update(Product)
                        .where(
                            Product.id == entry["product"].id,
                            Product.stock >= quantity,
                            Product.status == catalog.STATUS_ON,
                        )
                        .values(
                            stock=Product.stock - quantity,
                            sales=Product.sales + quantity,
                        )
                    )
                    if result.rowcount == 0:
                        raise DomainError("MALL_OUT_OF_STOCK", f"商品「{entry['product'].title}」库存不足", 409)

            quote = await pricing.quote_order(db, account_id, resolved, user_coupon_id=user_coupon_id)
            points_use, points_discount = await _redeem_points(account_id, quote["total_amount"], points_to_use)
            needs_address = has_physical and chosen_delivery == "express"
            if needs_address and not (receiver_name and receiver_phone and receiver_address):
                raise DomainError("VALIDATION_ERROR", "实物商品必须填写收货人、手机号与收货地址", 422)
            from app.modules.mall import fulfillment, pickup

            freight = await fulfillment.calc_shipping_fee(db, resolved, receiver_address=receiver_address, delivery_type=chosen_delivery)
            shipping_fee = money(freight["fee"])

            now = utcnow()
            pay_amount = money(quote["total_amount"] - quote["discount_amount"] - points_discount + shipping_fee)
            pay_amount = max(pay_amount, Decimal("0.01"))
            order = Order(
                order_no=gen_order_no(),
                account_id=account_id,
                status=states.ORDER_CREATED,
                total_amount=quote["total_amount"],
                discount_amount=money(quote["discount_amount"] + points_discount),
                member_discount=money(quote["member_discount"]),
                coupon_discount=money(quote["coupon_discount"]),
                points_discount=money(points_discount),
                pay_amount=pay_amount,
                pay_method="",
                pay_expire_at=now + timedelta(minutes=PAY_EXPIRE_MINUTES),
                idempotency_key=idempotency_key,
                source=source,
                points_used=points_use,
                receiver_name=receiver_name,
                receiver_phone=receiver_phone,
                receiver_address=receiver_address,
                address_snapshot=receiver_address,
                remark=remark[:255],
                user_coupon_id=user_coupon_id or "",
                address_id=address_id or "",
                order_type=source if source in {"seckill", "team", "bargain"} else "normal",
                order_source=order_source if order_source in {"h5", "mini", "app", "pc", "admin"} else "h5",
                delivery_type=chosen_delivery,
                selffetch_shop_id=selffetch_shop_id if chosen_delivery == "selffetch" else "",
                verification_code=pickup.generate_verification_code() if chosen_delivery == "selffetch" else "",
                verification_status="pending" if chosen_delivery == "selffetch" else "none",
                shipping_fee=shipping_fee,
                shipping_status="none",
                refund_status="none",
            )
            db.add(order)
            await db.flush()
            fulfillment.add_order_log(db, order.id, "created", "创建订单", actor_id=account_id, actor_role="user", detail={"order_type": order.order_type, "delivery_type": order.delivery_type, "shipping_fee": float(shipping_fee)})

            if user_coupon_id:
                locked = await db.execute(
                    update(MallUserCoupon)
                    .where(MallUserCoupon.id == user_coupon_id, MallUserCoupon.status == "unused")
                    .values(status="locked", order_id=order.id)
                )
                if locked.rowcount == 0:
                    raise DomainError("MALL_COUPON_INVALID", "优惠券已被使用或锁定", 409)

            # 积分扣减（条件 UPDATE）；ref_id 以幂等键为粒度，重放不重复扣
            if points_use:
                remaining = await points_engine.deduct(
                    account_id,
                    points_use,
                    reason="order_redeem",
                    ref_id=f"order_use:{idempotency_key or order.id}",
                )
                if remaining == 0:
                    raise DomainError("MALL_POINTS_NOT_ENOUGH", "积分余额不足", 409)

            for entry in resolved:
                product = entry["product"]
                sku = entry["sku"]
                db.add(
                    OrderItem(
                        order_id=order.id,
                        product_id=product.id,
                        sku_id=sku.id if sku else "",
                        title=product.title,
                        sku_title=sku.spec_text if sku else "",
                        image_url=(sku.image_url or product.image_url) if sku else product.image_url,
                        price=entry["price"],
                        quantity=entry["quantity"],
                        subtotal=entry["subtotal"],
                    )
                )
                await catalog.sync_product_aggregate(db, product.id)

            await db.flush()
            order_data = model_dict(order)
            order_data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
            item_rows = (
                await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))
            ).scalars().all()
            items_data = [model_dict(i) for i in item_rows]
            order_id = order.id

    await notify.notify_order_event(order_data, "order_created")
    return {"order": order_data, "items": items_data, "idempotent": False, "order_id": order_id}


async def _after_payment(account_id: str, order_id: str, payment_data: dict[str, Any]) -> None:
    """支付后的非阻塞奖励：积分与成长值各自幂等，失败不回滚已完成的支付。"""
    try:
        await points_engine.reward_for_payment(
            account_id,
            Payment(id=payment_data["id"], amount=payment_data.get("amount")),
        )
    except Exception as exc:  # noqa: BLE001
        get_logger("mall.checkout").warning("points reward failed order=%s: %s", order_id, exc)
    try:
        await member.add_consume(
            account_id,
            payment_data.get("amount") or 0,
            ref_id=f"order_consume:{payment_data['id']}",
        )
    except Exception as exc:  # noqa: BLE001
        get_logger("mall.checkout").warning("growth reward failed order=%s: %s", order_id, exc)
    try:
        await marketing.reward_order(account_id, order_id)
    except Exception as exc:  # noqa: BLE001 —— 下单奖励失败不影响已完成的支付
        get_logger("mall.checkout").warning("marketing order reward failed order=%s: %s", order_id, exc)
    try:
        from app.modules.mall import distribution

        await distribution.generate_for_order(order_id)
    except Exception as exc:  # noqa: BLE001 —— 分佣生成失败不阻断支付，后台任务可补生成
        get_logger("mall.checkout").warning("distribution commission failed order=%s: %s", order_id, exc)


async def _settle_activity_paid(db, order: Order) -> dict[str, Any] | None:
    """支付事务内的活动钩子：拼团标记参团/尝试成团（与支付同事务）。"""
    if order.source != "team":
        return None
    from app.modules.mall import team

    return await team.settle_paid_order(db, order)


async def pay_order(
    account_id: str,
    order_id: str,
    *,
    method: str,
    request_id: str = "",
    payer_openid: str = "",
) -> dict[str, Any]:
    """支付订单：余额扣款 / 模拟渠道 / 货到付款，三条路径统一落支付流水。

    幂等键为 `order_id:method`，重复支付返回既有流水且不重复扣款。
    """
    await mall_settings.assert_method_enabled(method, "order")
    channel = get_channel(method)
    payment_key = f"{order_id}:{method}"

    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or order.account_id != account_id:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            # 幂等优先：命中既有成功流水直接返回，不重复扣款。
            # 订单状态可能已是 paid / completed（虚拟商品支付即完成），不能只判 created。
            existing = await db.scalar(
                select(Payment).where(
                    Payment.idempotency_key == payment_key,
                )
            )
            if existing and existing.status == "success":
                return {"order": model_dict(order), "payment": model_dict(existing), "idempotent": True}
            if order.status != states.ORDER_CREATED:
                raise DomainError(
                    "MALL_ORDER_INVALID_TRANSITION",
                    f"订单当前状态为 {order.status}，不可支付",
                    409,
                    {"current": order.status},
                )
            if order.pay_expire_at and order.pay_expire_at < utcnow():
                raise DomainError("MALL_ORDER_EXPIRED", "订单支付已超时，请重新下单", 409)
            if existing is not None:
                if existing.status != "pending":
                    raise DomainError("MALL_PAYMENT_INVALID", f"支付流水状态为 {existing.status}，不可继续支付", 409)
                payload = existing.raw_payload or {}
                return {
                    "order": model_dict(order),
                    "payment": model_dict(existing),
                    "idempotent": True,
                    "pending": True,
                    "pay_params": payload.get("pay_params") if isinstance(payload, dict) else None,
                }

            amount = money(order.pay_amount or order.total_amount)

            if method == "balance":
                await wallet.apply_balance_change(
                    db,
                    account_id,
                    -amount,
                    reason="order_pay",
                    ref_id=payment_key,
                )

            channel_result = await channel.create(
                order,
                amount,
                {"payer_openid": str(payer_openid or "").strip()},
            )
            channel_payload = channel_result.get("payload")

            # 异步渠道（微信/支付宝沙箱）：只挂 pending 流水，等验签回调推进；
            # cod 沿用既有「挂起不扣款但记成功流水」的演示语义。
            pending = bool(channel_result.get("pending")) and method not in {"cod"}

            payment = Payment(
                payment_no=gen_payment_no(),
                order_id=order.id,
                order_no=order.order_no,
                account_id=account_id,
                amount=amount,
                method=method,
                channel=channel.code,
                status="pending" if pending else "success",
                provider_txn_id=str(channel_result.get("provider_txn_id") or ""),
                idempotency_key=payment_key,
                paid_at=None if pending else utcnow(),
                raw_payload=channel_payload,
            )
            db.add(payment)

            if pending:
                await db.flush()
                order_data = model_dict(order)
                payment_data = model_dict(payment)
                result = {"order": order_data, "payment": payment_data, "idempotent": False, "pending": True}
                if isinstance(channel_payload, dict) and channel_payload.get("pay_params"):
                    result["pay_params"] = channel_payload["pay_params"]
                return result

            order.status = states.ORDER_PAID
            order.pay_method = method
            order.paid_at = utcnow()

            # 虚拟商品支付即自动完成；实物商品等待人工发货
            has_physical = False
            rows = (
                await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))
            ).scalars().all()
            for row in rows:
                product = await db.get(Product, row.product_id)
                if product and product.delivery_type == states.DELIVERY_PHYSICAL:
                    has_physical = True
                    break
            if not has_physical:
                order.status = states.ORDER_COMPLETED
                order.completed_at = utcnow()

            if order.user_coupon_id:
                await db.execute(
                    update(MallUserCoupon)
                    .where(MallUserCoupon.id == order.user_coupon_id, MallUserCoupon.status == "locked")
                    .values(status="used", used_at=utcnow())
                )

            if order.delivery_type == "selffetch":
                order.verification_status = "pending"
            from app.modules.mall import fulfillment

            fulfillment.add_order_log(db, order.id, "paid", f"订单支付成功：{method}", actor_id=account_id, actor_role="user", detail={"method": method, "amount": float(amount)})
            await db.flush()
            order_data = model_dict(order)
            order_data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
            payment_data = model_dict(payment)
            activity_info = await _settle_activity_paid(db, order)

    await _after_payment(account_id, order_id, payment_data)
    if activity_info:
        from app.modules.mall import team

        await team.after_order_paid(activity_info)

    await notify.notify_order_event(order_data, "order_paid")
    return {"order": order_data, "payment": payment_data, "idempotent": False}


async def settle_gateway_callback(
    order_no: str, method: str, txn_id: str, amount: Any = None
) -> dict[str, Any]:
    """网关回调结算：pending 流水 → success，订单推进 paid（虚拟商品直接 completed）。

    幂等：命中已成功流水直接返回；重复回调不重复推进。
    """
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.scalar(select(Order).where(Order.order_no == order_no))
            if not order:
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            payment = await db.scalar(
                select(Payment).where(Payment.order_id == order.id, Payment.method == method).order_by(Payment.created_at.desc())
            )
            if not payment:
                raise DomainError("MALL_PAYMENT_NOT_FOUND", "支付流水不存在", 404)
            if amount is not None and money(amount) != money(payment.amount):
                raise DomainError("MALL_PAYMENT_AMOUNT_MISMATCH", "支付金额与订单不一致", 409)
            if payment.status == "success":
                return {"order": model_dict(order), "payment": model_dict(payment), "idempotent": True}
            if payment.status != "pending":
                raise DomainError("MALL_PAYMENT_INVALID", f"支付流水状态为 {payment.status}，不可结算", 409)
            payment.status = "success"
            payment.provider_txn_id = txn_id or payment.provider_txn_id
            payment.paid_at = utcnow()
            order.status = states.ORDER_PAID
            order.pay_method = method
            order.paid_at = utcnow()
            has_physical = False
            rows = (await db.execute(select(OrderItem).where(OrderItem.order_id == order.id))).scalars().all()
            for row in rows:
                product = await db.get(Product, row.product_id)
                if product and product.delivery_type == states.DELIVERY_PHYSICAL:
                    has_physical = True
                    break
            if not has_physical:
                order.status = states.ORDER_COMPLETED
                order.completed_at = utcnow()
            if order.user_coupon_id:
                await db.execute(
                    update(MallUserCoupon)
                    .where(MallUserCoupon.id == order.user_coupon_id, MallUserCoupon.status == "locked")
                    .values(status="used", used_at=utcnow())
                )
            from app.modules.mall import fulfillment

            fulfillment.add_order_log(db, order.id, "paid", f"订单支付成功：{method}", actor_role="system", detail={"method": method, "amount": float(payment.amount or 0)})
            await db.flush()
            order_data = model_dict(order)
            order_data["status_label"] = states.ORDER_STATUS_LABELS.get(order.status, order.status)
            payment_data = model_dict(payment)
            activity_info = await _settle_activity_paid(db, order)

    await _after_payment(order.account_id, order.id, payment_data)
    if activity_info:
        from app.modules.mall import team

        await team.after_order_paid(activity_info)
    await notify.notify_order_event(order_data, "order_paid")
    return {"order": order_data, "payment": payment_data, "idempotent": False}


async def cancel_order(account_id: str, order_id: str, reason: str = "用户取消") -> dict[str, Any]:
    """取消订单：仅待支付订单可取消，取消即回补库存。

    `account_id` 为空表示管理端代客操作，跳过归属校验。
    """
    async with SessionLocal() as db:
        async with db.begin():
            order = await db.get(Order, order_id)
            if not order or (account_id and order.account_id != account_id):
                raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
            states.assert_transition(order.status, states.ORDER_CANCELLED)
            order.status = states.ORDER_CANCELLED
            order.cancelled_at = utcnow()
            order.cancel_reason = reason[:255]
            await _restore_stock(db, order.id)
            await _release_coupon(db, order.user_coupon_id)
            await _after_order_cancelled(db, order)
            from app.modules.mall import fulfillment

            fulfillment.add_order_log(db, order.id, "cancelled", f"取消订单：{reason}"[:255], actor_id=account_id, actor_role="user" if account_id else "admin", detail={"reason": reason})
            await db.flush()
            order_data = model_dict(order)

    await notify.notify_order_event(order_data, "order_cancelled", reason=reason)
    return {"order": order_data}


async def _release_coupon(db, user_coupon_id: str) -> None:
    """释放下单锁定的优惠券，允许再次使用。"""
    if not user_coupon_id:
        return
    await db.execute(
        update(MallUserCoupon)
        .where(MallUserCoupon.id == user_coupon_id, MallUserCoupon.status == "locked")
        .values(status="unused", order_id="")
    )


async def _after_order_cancelled(db, order: Order) -> None:
    """取消/超时后释放活动占位（拼团席位、砍价下单占位）。"""
    if order.source == "team":
        from app.modules.mall import team

        await team.on_order_cancelled(db, order)
    elif order.source == "bargain":
        from app.modules.mall import bargain

        await bargain.on_order_cancelled(db, order)


async def preview_checkout(
    account_id: str,
    raw_items: list[dict[str, Any]],
    *,
    user_coupon_id: str = "",
    points_to_use: int = 0,
    address_id: str = "",
    receiver_address: str = "",
    delivery_type: str = "",
    selffetch_shop_id: str = "",
) -> dict[str, Any]:
    """结算试算：返回商品清单、金额明细、运费与当前可用优惠券列表。"""
    if not raw_items:
        raise DomainError("VALIDATION_ERROR", "请至少选择一件商品", 422)
    if delivery_type == "selffetch":
        await mall_settings.ensure_feature("selffetch", "自提功能未开启")
    async with SessionLocal() as db:
        resolved = await _resolve_items(db, account_id, raw_items)
        has_physical = any(entry["product"].delivery_type == states.DELIVERY_PHYSICAL for entry in resolved)
        chosen_delivery = delivery_type or ("express" if has_physical else "virtual")
        if chosen_delivery == "selffetch":
            from app.modules.mall.models import MallSelffetchShop

            shop = await db.get(MallSelffetchShop, selffetch_shop_id) if selffetch_shop_id else None
            if not shop or shop.status != "on":
                raise DomainError("MALL_SELFFETCH_SHOP_NOT_FOUND", "请选择可用的自提门店", 422)
        if address_id:
            from app.modules.mall.models import MallAddress

            address = await db.get(MallAddress, address_id)
            if address and address.account_id == account_id:
                receiver_address = receiver_address or f"{address.region}{address.detail}"
        from app.modules.mall import fulfillment

        freight = await fulfillment.calc_shipping_fee(db, resolved, receiver_address=receiver_address, delivery_type=chosen_delivery)
        shipping_fee = money(freight["fee"])
        quote = await pricing.quote_order(db, account_id, resolved, user_coupon_id=user_coupon_id)
        points_use, points_discount = await _redeem_points(account_id, quote["total_amount"], points_to_use)
        pay_amount = max(money(quote["total_amount"] - quote["discount_amount"] - points_discount + shipping_fee), Decimal("0.01"))
        points_info = await points_engine.get_account(account_id)
        available = await promotion.list_my_coupons(account_id, status="unused")
        return {
            "items": [
                {
                    "product_id": entry["product"].id,
                    "sku_id": entry["sku"].id if entry["sku"] else "",
                    "title": entry["product"].title,
                    "sku_title": entry["sku"].spec_text if entry["sku"] else "",
                    "image_url": (entry["sku"].image_url or entry["product"].image_url) if entry["sku"] else entry["product"].image_url,
                    "delivery_type": entry["product"].delivery_type,
                    "price": float(entry["price"]),
                    "quantity": entry["quantity"],
                    "subtotal": float(entry["subtotal"]),
                }
                for entry in resolved
            ],
            "total_amount": float(quote["total_amount"]),
            "shipping_fee": float(shipping_fee),
            "shipping_details": freight["details"],
            "delivery_type": chosen_delivery,
            "selffetch_shop_id": selffetch_shop_id if chosen_delivery == "selffetch" else "",
            "discount_amount": float(money(quote["discount_amount"] + points_discount)),
            "member_discount": float(quote["member_discount"]),
            "coupon_discount": float(quote["coupon_discount"]),
            "points_discount_breakdown": float(points_discount),
            "pay_amount": float(pay_amount),
            "points_use": points_use,
            "points_discount": float(points_discount),
            "points_balance": int(points_info.get("balance") or 0),
            "coupon": quote["coupon"],
            "coupons": available,
        }


async def _restore_stock(db, order_id: str) -> None:
    """回补库存：按订单明细逐项加回，同时回退销量。"""
    order = await db.get(Order, order_id)
    if order and int(order.points_used or 0) > 0:
        # 取消/超时回补已抵扣积分：ref_id 幂等，重复执行不重复发放。
        # 独立事务提交，极端回滚场景下积分先回补可接受（下一次取消仍幂等）。
        try:
            await points_engine.grant(
                order.account_id,
                int(order.points_used),
                reason="order_restore",
                ref_id=f"order_restore:{order.id}",
            )
        except Exception as exc:  # noqa: BLE001 —— 积分回补失败不阻断库存回补主链路
            get_logger("mall.checkout").warning("points restore failed order=%s: %s", order.id, exc)
    # 秒杀订单不扣日常 SKU 库存，只回补活动库存（来源与场次字段识别，普通订单不受影响）
    if order and order.source == "seckill":
        from app.modules.mall import seckill

        await seckill._restore_activity_stock(db, order)
        return
    if order and order.source == "team":
        from app.modules.mall import team

        await team.restore_activity_stock(db, order)
    rows = (await db.execute(select(OrderItem).where(OrderItem.order_id == order_id))).scalars().all()
    for row in rows:
        if row.sku_id:
            await db.execute(
                update(ProductSku)
                .where(ProductSku.id == row.sku_id)
                .values(stock=ProductSku.stock + row.quantity, sold=ProductSku.sold - row.quantity)
            )
        else:
            await db.execute(
                update(Product)
                .where(Product.id == row.product_id)
                .values(stock=Product.stock + row.quantity, sales=Product.sales - row.quantity)
            )
        await catalog.sync_product_aggregate(db, row.product_id)


async def clear_cart_after_order(account_id: str, sku_ids: list[str]) -> None:
    """下单成功后清理已结算的购物车行。"""
    if not sku_ids:
        return
    async with SessionLocal() as db:
        await db.execute(
            CartItem.__table__.delete().where(
                CartItem.account_id == account_id, CartItem.sku_id.in_(sku_ids)
            )
        )
        await db.commit()


async def recharge_balance(account_id: str, amount: Any) -> dict[str, Any]:
    """演示用余额充值。仅非生产环境开放。"""
    value = money(amount)
    if value <= 0:
        raise DomainError("VALIDATION_ERROR", "充值金额必须大于 0", 422)
    async with SessionLocal() as db:
        async with db.begin():
            await wallet.apply_balance_change(
                db,
                account_id,
                value,
                reason="demo_recharge",
                ref_id=f"demo_recharge:{gen_id('demo')}",
                total_recharge=value,
            )
            balance = await db.scalar(
                select(AccountBalance).where(AccountBalance.account_id == account_id)
            )
            await db.flush()
            data = model_dict(balance)
            data["balance"] = float(balance.balance or 0)
            data["frozen"] = float(balance.frozen or 0)
            data["total_recharge"] = float(balance.total_recharge or 0)
            return {"balance": data}


async def get_balance(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        balance = await db.scalar(
            select(AccountBalance).where(AccountBalance.account_id == account_id)
        )
        if not balance:
            return {"account_id": account_id, "balance": 0.0, "frozen": 0.0, "total_recharge": 0.0}
        data = model_dict(balance)
        data["balance"] = float(balance.balance or 0)
        data["frozen"] = float(balance.frozen or 0)
        data["total_recharge"] = float(balance.total_recharge or 0)
        return data


__all__ = [
    "Decimal",
    "IntegrityError",
    "PAY_EXPIRE_MINUTES",
    "cancel_order",
    "clear_cart_after_order",
    "create_order",
    "gen_order_no",
    "gen_payment_no",
    "get_balance",
    "pay_order",
    "preview_checkout",
    "recharge_balance",
]
