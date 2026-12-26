"""订单状态机常量与迁移守卫（零业务依赖，可被商城域与销售域共同引用）。

状态字面量 `paid` 是硬契约 —— 运营漏斗统计按 `Order.status == "paid"` 计数「已成交」，
改名会让漏斗归零。虚拟商品支付成功后同时写 `paid` 与 `completed`，保持漏斗口径一致。
"""

from __future__ import annotations

from app.shared.errors import DomainError

# 订单状态集合
ORDER_CREATED = "created"
ORDER_PAID = "paid"
ORDER_SHIPPED = "shipped"
ORDER_COMPLETED = "completed"
ORDER_CANCELLED = "cancelled"
ORDER_REFUNDED = "refunded"

ORDER_STATUSES: tuple[str, ...] = (
    ORDER_CREATED,
    ORDER_PAID,
    ORDER_SHIPPED,
    ORDER_COMPLETED,
    ORDER_CANCELLED,
    ORDER_REFUNDED,
)

# 合法迁移集合：created → paid / cancelled；paid → shipped / completed / refunded
MALL_ORDER_TRANSITIONS: dict[str, set[str]] = {
    ORDER_CREATED: {ORDER_PAID, ORDER_CANCELLED},
    ORDER_PAID: {ORDER_SHIPPED, ORDER_COMPLETED, ORDER_REFUNDED},
    ORDER_SHIPPED: {ORDER_COMPLETED, ORDER_REFUNDED},
    ORDER_COMPLETED: {ORDER_REFUNDED},
    ORDER_CANCELLED: set(),
    ORDER_REFUNDED: set(),
}

# 终态：不可再迁移
ORDER_TERMINAL: frozenset[str] = frozenset({ORDER_CANCELLED, ORDER_REFUNDED})

# 履约形态
DELIVERY_VIRTUAL = "virtual"
DELIVERY_PHYSICAL = "physical"

ORDER_STATUS_LABELS: dict[str, str] = {
    ORDER_CREATED: "待支付",
    ORDER_PAID: "已支付",
    ORDER_SHIPPED: "已发货",
    ORDER_COMPLETED: "已完成",
    ORDER_CANCELLED: "已取消",
    ORDER_REFUNDED: "已退款",
}


def can_transition(current: str, target: str) -> bool:
    """判断状态迁移是否合法。"""
    return target in MALL_ORDER_TRANSITIONS.get(current, set())


def assert_transition(current: str, target: str) -> None:
    """非法迁移抛 409，与既有工单状态机风格一致。"""
    if not can_transition(current, target):
        raise DomainError(
            "MALL_ORDER_INVALID_TRANSITION",
            f"订单状态不能从 {current} 变更为 {target}",
            409,
            {
                "current": current,
                "target": target,
                "allowed": sorted(MALL_ORDER_TRANSITIONS.get(current, set())),
            },
        )
