"""P3 库存预占：Redis 预占 + 结算页试算校验，确认下单仍由 DB 条件 UPDATE 裁决。

设计边界（沿用既有降级哲学，不许诺强一致）：
- 预占是**体验层**：结算页「可售库存」= SKU 库存 − 有效预占；它只影响试算提示；
- 权威扣减仍是下单时的条件 UPDATE（`WHERE stock >= n`），预占不参与者最终裁决；
- 预占 token TTL 15 分钟，支付超时同窗口；Redis 不可用时全部静默跳过。

Redis 结构：hash `mall:stock_hold:{sku_id}`，field=token，value=数量；整体 TTL 定时续期。
"""

from __future__ import annotations

from app.shared.redis_client import redis_client

HOLD_TTL_SECONDS = 15 * 60
KEY_PREFIX = "mall:stock_hold:"


def _key(sku_id: str) -> str:
    return f"{KEY_PREFIX}{sku_id}"


async def hold(sku_id: str, token: str, quantity: int) -> bool:
    """预占 quantity 件；Redis 不可用返回 True（降级为不预占）。"""
    if not sku_id or not token or quantity <= 0:
        return True
    try:
        await redis_client.hset(_key(sku_id), token, quantity)
        await redis_client.expire(_key(sku_id), HOLD_TTL_SECONDS)
        return True
    except Exception:  # noqa: BLE001
        return True


async def release(sku_id: str, token: str) -> None:
    try:
        await redis_client.hdel(_key(sku_id), token)
    except Exception:  # noqa: BLE001
        return


async def held_quantity(sku_id: str) -> int:
    """该 SKU 当前有效预占总量（Redis 不可用时返回 0）。"""
    try:
        values = await redis_client.hvals(_key(sku_id))
        return sum(int(v) for v in values if str(v).isdigit())
    except Exception:  # noqa: BLE001
        return 0


async def available_stock(stock: int, sku_id: str) -> int:
    return max(0, int(stock or 0) - await held_quantity(sku_id))


__all__ = ["hold", "release", "held_quantity", "available_stock", "HOLD_TTL_SECONDS"]
