"""P1 营销自动化：加购未付款提醒 + 复购唤醒。

W3-1 起改为**事件驱动**（业务写入时同事务发 outbox，消费 job 延迟触达）：
- 加购提醒：add_to_cart 写点发 ``mall.cart_remind.trigger``（dedup 按天，30 分钟后
  到点），消费者复验「仍有选中商品且 30 分钟无变动」再触达；
- 复购唤醒：确认收货（confirm_order）写点发 ``mall.repurchase_remind``（dedup 按订单，
  延迟 30 天投递，比原扫描窗口更精确）；
- 原扫描任务保留为兜底：MALL_MARKETING_FALLBACK_SCAN=true 时恢复轮询语义；
- 都是 best-effort：单条失败记录日志不中断；开关存 SystemConfig（mall_remind），默认开。
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import CartItem, Order, SystemConfig
from app.modules.mall import notify, states
from app.shared import outbox
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow
from app.shared.logger import get_logger

CART_REMIND_MINUTES = 30
REPURCHASE_DAYS = 30
CONFIG_KEY = "mall_remind"
DEFAULT_CONFIG: dict[str, Any] = {"cart_remind_enabled": True, "repurchase_remind_enabled": True}

EVENT_CART_REMIND = "mall.cart_remind.trigger"
EVENT_REPURCHASE_REMIND = "mall.repurchase_remind"
MARKETING_EVENTS = (EVENT_CART_REMIND, EVENT_REPURCHASE_REMIND)


async def get_config() -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
        config = dict(DEFAULT_CONFIG)
        if row and row.config_value:
            try:
                stored = json.loads(row.config_value)
                if isinstance(stored, dict):
                    config.update({k: stored[k] for k in config if k in stored})
            except (ValueError, TypeError) as exc:
                get_logger("mall.config").warning("config parse failed key=%s: %s", CONFIG_KEY, exc)
        return config


async def save_config(payload: dict[str, Any]) -> dict[str, Any]:
    config = dict(DEFAULT_CONFIG)
    for key in config:
        if key in payload:
            config[key] = bool(payload[key])
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            if row is None:
                row = SystemConfig(config_key=CONFIG_KEY, config_value=json.dumps(config), value_type="json", category="mall", description="营销自动化开关")
                db.add(row)
            else:
                row.config_value = json.dumps(config)
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
            return config


async def scan_cart_remind() -> dict[str, Any]:
    """加购未付款提醒：选中商品超过 30 分钟未变动的用户，当天最多提醒一次。

    W3-1：默认事件驱动（写点发 outbox），本扫描仅在 MALL_MARKETING_FALLBACK_SCAN=true
    时作为兜底路径执行。
    """
    if not settings.mall_marketing_fallback_scan:
        return {"scanned": 0, "reminded": 0, "skipped_event_driven": True}
    config = await get_config()
    if not config.get("cart_remind_enabled", True):
        return {"scanned": 0, "reminded": 0, "skipped_disabled": True}
    cutoff = utcnow() - timedelta(minutes=CART_REMIND_MINUTES)
    async with SessionLocal() as db:
        rows = (
            await db.execute(
                select(CartItem.account_id)
                .where(CartItem.selected.is_(True), CartItem.updated_at < cutoff)
                .group_by(CartItem.account_id)
                .limit(50)
            )
        ).all()
    reminded = 0
    for (account_id,) in rows:
        try:
            date_key = utcnow().strftime("%Y%m%d")
            result = await notify.push_user_message(
                account_id,
                category="promotion",
                kind="cart_remind",
                title="购物车还有心仪商品",
                content="您加购的商品还在购物车里，库存有限，喜欢的就赶紧下单吧～",
                payload={"link": "/mall/cart"},
                dedup_key=f"cart_remind:{account_id}:{date_key}",
            )
            if result:
                reminded += 1
        except Exception as exc:  # noqa: BLE001
            get_logger("mall.remind").warning("cart remind failed account=%s: %s", account_id, exc)
    return {"scanned": len(rows), "reminded": reminded}


async def scan_repurchase_remind() -> dict[str, Any]:
    """复购唤醒：完成订单满 30 天（30~31 天窗口）的下一单定向优惠。

    W3-1：默认事件驱动（confirm_order 发延迟 30 天的 outbox），本扫描仅在
    MALL_MARKETING_FALLBACK_SCAN=true 时作为兜底路径执行。
    """
    if not settings.mall_marketing_fallback_scan:
        return {"scanned": 0, "reminded": 0, "skipped_event_driven": True}
    config = await get_config()
    if not config.get("repurchase_remind_enabled", True):
        return {"scanned": 0, "reminded": 0, "skipped_disabled": True}
    now = utcnow()
    window_start = now - timedelta(days=REPURCHASE_DAYS + 1)
    window_end = now - timedelta(days=REPURCHASE_DAYS)
    async with SessionLocal() as db:
        orders = (
            await db.execute(
                select(Order)
                .where(Order.status == states.ORDER_COMPLETED, Order.completed_at.is_not(None), Order.completed_at > window_start, Order.completed_at <= window_end)
                .order_by(Order.completed_at.desc())
                .limit(50)
            )
        ).scalars().all()
    reminded = 0
    for order in orders:
        try:
            result = await notify.push_user_message(
                order.account_id,
                category="promotion",
                kind="repurchase_remind",
                title="好久不见，为您准备了一份心意",
                content="您上次的订单已交付满月，回到商城看看新品与专属优惠吧～",
                payload={"link": "/mall", "order_no": order.order_no},
                dedup_key=f"repurchase:{order.id}",
            )
            if result:
                reminded += 1
        except Exception as exc:  # noqa: BLE001
            get_logger("mall.remind").warning("repurchase remind failed order=%s: %s", order.id, exc)
    return {"scanned": len(orders), "reminded": reminded}


__all__ = [
    "scan_cart_remind",
    "scan_repurchase_remind",
    "get_config",
    "save_config",
    "EVENT_CART_REMIND",
    "EVENT_REPURCHASE_REMIND",
    "MARKETING_EVENTS",
    "publish_cart_remind_trigger",
    "publish_repurchase_remind",
    "consume_marketing_event",
]


# ---------- W3-1 事件驱动：写点发布 + outbox 消费 ----------


async def publish_cart_remind_trigger(db, account_id: str) -> bool:
    """加购写点同事务发布提醒事件（dedup 按天，30 分钟后到点可消费）。"""
    date_key = utcnow().strftime("%Y%m%d")
    return await outbox.publish_in_session(
        db,
        EVENT_CART_REMIND,
        {"account_id": account_id, "date_key": date_key},
        dedup_key=f"cart_remind:{account_id}:{date_key}",
        delay_seconds=CART_REMIND_MINUTES * 60,
    )


async def publish_repurchase_remind(db, order: Order) -> bool:
    """确认收货写点同事务发布复购唤醒（dedup 按订单，延迟 30 天投递）。"""
    return await outbox.publish_in_session(
        db,
        EVENT_REPURCHASE_REMIND,
        {"order_id": order.id, "account_id": order.account_id, "order_no": order.order_no or ""},
        dedup_key=f"repurchase:{order.id}",
        delay_seconds=REPURCHASE_DAYS * 86400,
    )


async def _deliver_cart_remind(account_id: str, date_key: str) -> bool:
    """到点复验：仍有选中商品且 30 分钟无变动才触达（保持原扫描语义）。"""
    config = await get_config()
    if not config.get("cart_remind_enabled", True):
        return False
    cutoff = utcnow() - timedelta(minutes=CART_REMIND_MINUTES)
    async with SessionLocal() as db:
        row = await db.scalar(
            select(CartItem.id).where(CartItem.account_id == account_id, CartItem.selected.is_(True), CartItem.updated_at < cutoff).limit(1)
        )
    if row is None:
        return False
    return bool(
        await notify.push_user_message(
            account_id,
            category="promotion",
            kind="cart_remind",
            title="购物车还有心仪商品",
            content="您加购的商品还在购物车里，库存有限，喜欢的就赶紧下单吧～",
            payload={"link": "/mall/cart"},
            dedup_key=f"cart_remind:{account_id}:{date_key}",
        )
    )


async def _deliver_repurchase_remind(account_id: str, order_no: str) -> bool:
    config = await get_config()
    if not config.get("repurchase_remind_enabled", True):
        return False
    return bool(
        await notify.push_user_message(
            account_id,
            category="promotion",
            kind="repurchase_remind",
            title="好久不见，为您准备了一份心意",
            content="您上次的订单已交付满月，回到商城看看新品与专属优惠吧～",
            payload={"link": "/mall", "order_no": order_no},
            dedup_key=f"repurchase_push:{account_id}:{order_no}",
        )
    )


async def consume_marketing_event(payload: dict[str, Any]) -> None:
    """outbox 消费 handler：到点触达；条件不满足（复验失败/开关关闭）视为成功消化。"""
    event_type = str(payload.get("_event_type") or "")
    if event_type == EVENT_CART_REMIND:
        await _deliver_cart_remind(str(payload.get("account_id") or ""), str(payload.get("date_key") or ""))
    elif event_type == EVENT_REPURCHASE_REMIND:
        await _deliver_repurchase_remind(str(payload.get("account_id") or ""), str(payload.get("order_no") or ""))


async def _consume_with_type(payload: dict[str, Any], event_type: str) -> None:
    await consume_marketing_event({**payload, "_event_type": event_type})


# handler 按事件类型注册（outbox 载荷不带类型，各包一层闭包）
outbox.register_handler(EVENT_CART_REMIND, lambda payload: _consume_with_type(payload, EVENT_CART_REMIND))
outbox.register_handler(EVENT_REPURCHASE_REMIND, lambda payload: _consume_with_type(payload, EVENT_REPURCHASE_REMIND))
