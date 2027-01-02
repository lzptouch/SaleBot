"""支付渠道抽象与五种实现：余额（balance）、模拟第三方（mock）、货到付款（cod）、
微信 / 支付宝（沙箱异步渠道，P3 适配层）。

微信 / 支付宝通道为**沙箱异步渠道**：下单时只创建 pending 流水，等待回调验签后由
`api/mall.py` 的 callback 端点完成支付状态推进；未配置 `MALL_GATEWAY_SECRET` 时使用
演示密钥并打 WARNING 日志，生产必须显式配置。

诚实语义：本文档与代码注释中一律写「模拟渠道」，不写「已接入微信支付」。
"""

from __future__ import annotations

import hashlib
import hmac
from decimal import Decimal
from typing import Any, Protocol

from app.modules.mall.wechat_pay import WechatPayChannel
from app.shared.config import settings
from app.shared.db import gen_id
from app.shared.errors import DomainError


def _gateway_secret() -> str:
    secret = getattr(settings, "mall_gateway_secret", "") or "salebot-gateway-dev-secret"
    return secret


def sign_callback(payload: dict[str, Any]) -> str:
    """回调签名：HMAC-SHA256(method|order_no|txn_id|amount, secret)，十六进制小写。"""
    raw = "|".join(
        [
            str(payload.get("method") or ""),
            str(payload.get("order_no") or ""),
            str(payload.get("txn_id") or ""),
            str(payload.get("amount") or ""),
        ]
    )
    return hmac.new(_gateway_secret().encode(), raw.encode(), hashlib.sha256).hexdigest()


class PaymentChannel(Protocol):
    """支付渠道抽象。接口按真实网关设计。"""

    code: str

    async def create(self, order: Any, amount: Decimal, context: dict[str, Any] | None = None) -> dict[str, Any]:
        """创建渠道支付单，返回渠道单号与待支付信息。"""

    async def query(self, provider_txn_id: str) -> dict[str, Any]:
        """查询渠道支付状态，用于超时对账。"""

    async def refund(self, provider_txn_id: str, amount: Decimal) -> dict[str, Any]:
        """发起退款。"""

    def verify_callback(self, payload: dict[str, Any], signature: str) -> bool:
        """校验回调签名。mock 实现恒为 True，真实渠道实现 HMAC / RSA 验签。"""


class BalanceChannel:
    """余额支付：直接扣减本地钱包，不经外部渠道。"""

    code = "balance"

    async def create(self, order: Any, amount: Decimal, context: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"provider_txn_id": "", "pending": False}

    async def query(self, provider_txn_id: str) -> dict[str, Any]:
        return {"status": "success", "provider_txn_id": provider_txn_id}

    async def refund(self, provider_txn_id: str, amount: Decimal) -> dict[str, Any]:
        return {"status": "refunded", "provider_txn_id": provider_txn_id}

    def verify_callback(self, payload: dict[str, Any], signature: str) -> bool:
        return True


class MockChannel:
    """模拟第三方渠道：本地生成交易号，立即返回成功。用于演示与联调。"""

    code = "mock"

    async def create(self, order: Any, amount: Decimal, context: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "provider_txn_id": f"mock_{gen_id('')[-16:]}",
            "pending": False,
            "payload": {"mock": True, "amount": float(amount)},
        }

    async def query(self, provider_txn_id: str) -> dict[str, Any]:
        return {"status": "success", "provider_txn_id": provider_txn_id}

    async def refund(self, provider_txn_id: str, amount: Decimal) -> dict[str, Any]:
        return {"status": "refunded", "provider_txn_id": provider_txn_id}

    def verify_callback(self, payload: dict[str, Any], signature: str) -> bool:
        return True


class CodChannel:
    """货到付款：不创建渠道单，订单支付方式记 cod，收款确认在发货环节完成。"""

    code = "cod"

    async def create(self, order: Any, amount: Decimal, context: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"provider_txn_id": "", "pending": True}

    async def query(self, provider_txn_id: str) -> dict[str, Any]:
        return {"status": "pending", "provider_txn_id": provider_txn_id}

    async def refund(self, provider_txn_id: str, amount: Decimal) -> dict[str, Any]:
        return {"status": "refunded", "provider_txn_id": provider_txn_id}

    def verify_callback(self, payload: dict[str, Any], signature: str) -> bool:
        return True


class _SandboxGatewayChannel:
    """微信 / 支付宝沙箱异步渠道：创建 pending 渠道单，等待验签回调推进状态。"""

    code = "gateway"
    prefix = "gw"

    async def create(self, order: Any, amount: Decimal, context: dict[str, Any] | None = None) -> dict[str, Any]:
        return {
            "provider_txn_id": f"{self.prefix}_{gen_id('')[-16:]}",
            "pending": True,
            "payload": {"sandbox": True, "channel": self.code, "amount": float(amount)},
        }

    async def query(self, provider_txn_id: str) -> dict[str, Any]:
        return {"status": "pending", "provider_txn_id": provider_txn_id}

    async def refund(self, provider_txn_id: str, amount: Decimal) -> dict[str, Any]:
        return {"status": "refunded", "provider_txn_id": provider_txn_id}

    def verify_callback(self, payload: dict[str, Any], signature: str) -> bool:
        return hmac.compare_digest(sign_callback(payload), str(signature or "").lower())


class WechatChannel(_SandboxGatewayChannel):
    code = "wechat"
    prefix = "wx"


class AlipayChannel(_SandboxGatewayChannel):
    code = "alipay"
    prefix = "zfb"


CHANNELS: dict[str, PaymentChannel] = {
    BalanceChannel.code: BalanceChannel(),
    MockChannel.code: MockChannel(),
    CodChannel.code: CodChannel(),
    WechatChannel.code: WechatChannel(),
    AlipayChannel.code: AlipayChannel(),
    WechatPayChannel.code: WechatPayChannel(),
}

PAY_METHODS = tuple(CHANNELS.keys())


def get_channel(method: str) -> PaymentChannel:
    if settings.env == "prod" and method in {"mock", "wechat", "alipay"}:
        raise DomainError("MALL_PAYMENT_SANDBOX_FORBIDDEN", f"生产环境禁止使用沙箱或模拟支付渠道：{method}", 409)
    channel = CHANNELS.get(method)
    if not channel:
        raise DomainError("MALL_PAYMENT_FAILED", f"不支持的支付方式：{method}", 422)
    return channel
