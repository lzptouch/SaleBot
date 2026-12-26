"""P1 营销自动化：加购未付款提醒 + 复购唤醒。

- 加购提醒：购物车有「选中」商品且 30 分钟未变动 → 定向推送站内信（dedup_key 按天幂等）；
- 复购唤醒：完成订单满 30 天（30~31 天窗口）→ 推送定向优惠消息（dedup_key 按订单幂等）；
- 都是 best-effort：单条失败记录日志不中断扫描；开关存 SystemConfig（mall_remind），默认开。
"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import CartItem, Order, SystemConfig
from app.modules.mall import notify, states
from app.shared.db import SessionLocal, utcnow
from app.shared.logger import get_logger

CART_REMIND_MINUTES = 30
REPURCHASE_DAYS = 30
CONFIG_KEY = "mall_remind"
DEFAULT_CONFIG: dict[str, Any] = {"cart_remind_enabled": True, "repurchase_remind_enabled": True}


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
    """加购未付款提醒：选中商品超过 30 分钟未变动的用户，当天最多提醒一次。"""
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
    """复购唤醒：完成订单满 30 天（30~31 天窗口）的下一单定向优惠。"""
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


__all__ = ["scan_cart_remind", "scan_repurchase_remind", "get_config", "save_config"]
