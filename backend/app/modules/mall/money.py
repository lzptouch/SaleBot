"""金额工具：商城域全部金额以 Decimal 运算，禁止走 float 中转。

`money()` 是唯一的金额入口 —— 任何来自请求体、数据库或第三方回执的数值都必须先过它，
避免 `Decimal(0.1 + 0.2)` 这类浮点中转引入误差。
"""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Any

CENTS = Decimal("0.01")
ZERO = Decimal("0.00")


def money(value: Any) -> Decimal:
    """把任意数值安全转成两位小数的 Decimal；禁止走 float 中转。"""
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        raw = value
    elif isinstance(value, float):
        # float 只能来自外部输入，先转 str 再进 Decimal，避免二进制误差
        raw = Decimal(str(value))
    else:
        raw = Decimal(str(value))
    return raw.quantize(CENTS, rounding=ROUND_HALF_UP)


def money_sum(values: list[Any]) -> Decimal:
    """逐项量化后累加，结果再次量化 —— 避免累加过程积累误差。"""
    total = ZERO
    for value in values:
        total += money(value)
    return total.quantize(CENTS, rounding=ROUND_HALF_UP)


def to_number(value: Any) -> float:
    """响应体输出用：统一转 float，匹配前端数字契约。"""
    return float(money(value))
