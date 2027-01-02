"""微信支付 v3 小程序 JSAPI 适配器。

与现有 ``wechat`` 沙箱渠道完全分离：

- 真实渠道码为 ``wechat_pay``，使用商户私钥签名、平台证书验签、APIv3 key 解密；
- 只负责微信支付协议与参数组装，订单/流水状态仍由商城 checkout 服务驱动；
- 生产环境必须显式提供商户与证书配置；缺少配置时明确失败，不降级为 mock；
- 平台证书由部署方提供并负责轮换（至少包含当前有效平台证书）。
"""

from __future__ import annotations

import base64
import json
import secrets
import time
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping
from urllib.parse import quote

import httpx
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.shared.config import settings
from app.shared.errors import DomainError

WECHAT_PAY_API_BASE = "https://api.mch.weixin.qq.com"


def money_to_fen(amount: Any) -> int:
    value = Decimal(str(amount or "0")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    if value < 0:
        raise DomainError("VALIDATION_ERROR", "金额不能为负数", 422)
    return int(value * 100)


def fen_to_yuan(total: int | str) -> str:
    return str((Decimal(str(total)) / Decimal("100")).quantize(Decimal("0.01")))


@dataclass(frozen=True)
class WeChatPayConfig:
    appid: str
    mchid: str
    serial_no: str
    private_key: str
    apiv3_key: str
    platform_cert: str
    notify_url: str
    refund_notify_url: str
    http_timeout: float = 10.0
    base_url: str = WECHAT_PAY_API_BASE

    def missing_fields(self) -> list[str]:
        required = {
            "WECHAT_PAY_APPID": self.appid,
            "WECHAT_PAY_MCHID": self.mchid,
            "WECHAT_PAY_SERIAL_NO": self.serial_no,
            "WECHAT_PAY_PRIVATE_KEY": self.private_key,
            "WECHAT_PAY_API_V3_KEY": self.apiv3_key,
            "WECHAT_PAY_PLATFORM_CERT": self.platform_cert,
            "WECHAT_PAY_NOTIFY_URL": self.notify_url,
        }
        return [name for name, value in required.items() if not str(value or "").strip()]


def config_from_settings() -> WeChatPayConfig:
    if not settings.wechat_pay_enabled:
        raise DomainError("WECHAT_PAY_DISABLED", "微信支付未启用", 409)
    config = WeChatPayConfig(
        appid=settings.wechat_pay_appid,
        mchid=settings.wechat_pay_mchid,
        serial_no=settings.wechat_pay_serial_no,
        private_key=settings.wechat_pay_private_key,
        apiv3_key=settings.wechat_pay_apiv3_key,
        platform_cert=settings.wechat_pay_platform_cert,
        notify_url=settings.wechat_pay_notify_url,
        refund_notify_url=settings.wechat_pay_refund_notify_url,
        http_timeout=settings.wechat_pay_timeout_seconds,
    )
    missing = config.missing_fields()
    if missing:
        raise DomainError(
            "WECHAT_PAY_NOT_CONFIGURED",
            f"微信支付配置不完整：{', '.join(missing)}",
            503,
        )
    return config


def _read_secret_material(value: str, label: str) -> bytes:
    raw = str(value or "").strip()
    if not raw:
        raise DomainError("WECHAT_PAY_NOT_CONFIGURED", f"{label} 未配置", 503)
    if "\\n" in raw and "-----BEGIN" in raw:
        raw = raw.replace("\\n", "\n")
    if "-----BEGIN" not in raw:
        path = Path(raw).expanduser()
        if not path.is_file():
            raise DomainError("WECHAT_PAY_NOT_CONFIGURED", f"{label} 文件不存在", 503)
        raw = path.read_text(encoding="utf-8")
    return raw.encode("utf-8")


@lru_cache(maxsize=4)
def _private_key(material: str) -> rsa.RSAPrivateKey:
    data = _read_secret_material(material, "微信支付商户私钥")
    try:
        key = serialization.load_pem_private_key(data, password=None)
    except Exception as exc:  # noqa: BLE001
        raise DomainError("WECHAT_PAY_NOT_CONFIGURED", f"微信支付商户私钥无法解析: {exc}", 503) from None
    if not isinstance(key, rsa.RSAPrivateKey):
        raise DomainError("WECHAT_PAY_NOT_CONFIGURED", "微信支付商户私钥必须为 RSA 私钥", 503)
    return key


@lru_cache(maxsize=4)
def _platform_certificate(material: str) -> x509.Certificate:
    data = _read_secret_material(material, "微信支付平台证书")
    try:
        return x509.load_pem_x509_certificate(data)
    except Exception as exc:  # noqa: BLE001
        raise DomainError("WECHAT_PAY_NOT_CONFIGURED", f"微信支付平台证书无法解析: {exc}", 503) from None


def _sign_rsa(private_key: rsa.RSAPrivateKey, message: str) -> str:
    signature = private_key.sign(message.encode("utf-8"), padding.PKCS1v15(), hashes.SHA256())
    return base64.b64encode(signature).decode("ascii")


def _nonce() -> str:
    return secrets.token_hex(16)


def _timestamp() -> str:
    return str(int(time.time()))


def _json_body(body: Any) -> str:
    return json.dumps(body, ensure_ascii=False, separators=(",", ":"))


class WeChatPayClient:
    def __init__(
        self,
        config: WeChatPayConfig,
        *,
        http_client: httpx.AsyncClient | None = None,
        clock: Any = None,
    ) -> None:
        self.config = config
        self._http_client = http_client
        self._clock = clock or time.time

    def _authorization(self, method: str, url_path: str, body: str) -> str:
        timestamp = str(int(self._clock()))
        nonce = _nonce()
        message = f"{method}\n{url_path}\n{timestamp}\n{nonce}\n{body}\n"
        signature = _sign_rsa(_private_key(self.config.private_key), message)
        return (
            'WECHATPAY2-SHA256-RSA2048 '
            f'mchid="{self.config.mchid}",'
            f'nonce_str="{nonce}",'
            f'signature="{signature}",'
            f'timestamp="{timestamp}",'
            f'serial_no="{self.config.serial_no}"'
        )

    async def _request(
        self,
        method: str,
        url_path: str,
        *,
        body: Any = None,
    ) -> dict[str, Any]:
        body_text = _json_body(body) if body is not None else ""
        headers = {
            "Authorization": self._authorization(method, url_path, body_text),
            "Accept": "application/json",
            "User-Agent": "SaleBot-WeChatPay/1.0",
        }
        if body is not None:
            headers["Content-Type"] = "application/json"
        url = self.config.base_url.rstrip("/") + url_path
        try:
            if self._http_client is not None:
                response = await self._http_client.request(
                    method, url, content=body_text.encode("utf-8") if body is not None else None, headers=headers
                )
            else:
                async with httpx.AsyncClient(timeout=self.config.http_timeout) as client:
                    response = await client.request(
                        method, url, content=body_text.encode("utf-8") if body is not None else None, headers=headers
                    )
        except httpx.HTTPError as exc:
            raise DomainError("WECHAT_PAY_UNAVAILABLE", f"微信支付接口请求失败: {exc}", 502) from None
        if response.status_code >= 400:
            try:
                payload = response.json()
            except ValueError:
                payload = {}
            wechat_code = str(payload.get("code") or f"HTTP_{response.status_code}")
            detail = str(payload.get("message") or "")[:200]
            raise DomainError("WECHAT_PAY_API_ERROR", f"微信支付返回错误 {wechat_code}: {detail}".strip(), 502)
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            raise DomainError("WECHAT_PAY_RESPONSE_INVALID", "微信支付返回了无法解析的响应", 502) from None

    async def prepay_jsapi(
        self,
        *,
        out_trade_no: str,
        description: str,
        amount_fen: int,
        openid: str,
        attach: str = "",
    ) -> str:
        body: dict[str, Any] = {
            "appid": self.config.appid,
            "mchid": self.config.mchid,
            "description": description[:127],
            "out_trade_no": out_trade_no,
            "notify_url": self.config.notify_url,
            "amount": {"total": int(amount_fen), "currency": "CNY"},
            "payer": {"openid": openid},
        }
        if attach:
            body["attach"] = attach
        result = await self._request("POST", "/v3/pay/transactions/jsapi", body=body)
        prepay_id = str(result.get("prepay_id") or "")
        if not prepay_id:
            raise DomainError("WECHAT_PAY_PREPAY_FAILED", "微信支付预下单未返回 prepay_id", 502)
        return prepay_id

    def build_jsapi_pay_params(self, prepay_id: str) -> dict[str, str]:
        timestamp = str(int(self._clock()))
        nonce = _nonce()
        package = f"prepay_id={prepay_id}"
        message = f"{self.config.appid}\n{timestamp}\n{nonce}\n{package}\n"
        pay_sign = _sign_rsa(_private_key(self.config.private_key), message)
        return {
            "appId": self.config.appid,
            "timeStamp": timestamp,
            "nonceStr": nonce,
            "package": package,
            "signType": "RSA",
            "paySign": pay_sign,
        }

    async def query_transaction(self, out_trade_no: str) -> dict[str, Any]:
        query = f"mchid={quote(self.config.mchid, safe='')}"
        return await self._request("GET", f"/v3/pay/transactions/out-trade-no/{quote(out_trade_no, safe='')}?{query}")

    async def close_transaction(self, out_trade_no: str) -> None:
        await self._request(
            "POST",
            f"/v3/pay/transactions/out-trade-no/{quote(out_trade_no, safe='')}/close",
            body={"mchid": self.config.mchid},
        )

    async def create_refund(
        self,
        *,
        out_refund_no: str,
        out_trade_no: str,
        refund_fen: int,
        total_fen: int,
        reason: str = "",
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "out_trade_no": out_trade_no,
            "out_refund_no": out_refund_no,
            "amount": {"refund": int(refund_fen), "total": int(total_fen), "currency": "CNY"},
        }
        if self.config.refund_notify_url:
            body["notify_url"] = self.config.refund_notify_url
        if reason:
            body["reason"] = reason[:80]
        return await self._request("POST", "/v3/refund/domestic/refunds", body=body)

    async def query_refund(self, out_refund_no: str) -> dict[str, Any]:
        return await self._request("GET", f"/v3/refund/domestic/refunds/{quote(out_refund_no, safe='')}")

    def verify_and_decrypt(self, headers: Mapping[str, str], raw_body: bytes | str) -> dict[str, Any]:
        """校验微信支付回调签名并解密资源；任何一步失败都拒绝。"""
        normalized = {str(k).lower(): str(v) for k, v in headers.items()}
        timestamp = normalized.get("wechatpay-timestamp", "")
        nonce = normalized.get("wechatpay-nonce", "")
        signature = normalized.get("wechatpay-signature", "")
        serial = normalized.get("wechatpay-serial", "")
        if not timestamp or not nonce or not signature or not serial:
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付回调缺少必需签名头", 401)
        try:
            skew = abs(int(self._clock()) - int(timestamp))
        except ValueError:
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付回调时间戳无效", 401) from None
        if skew > 300:
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付回调已过期", 401)
        cert = _platform_certificate(self.config.platform_cert)
        if serial.upper() != format(cert.serial_number, "X"):
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付平台证书序列号不匹配", 401)
        body_text = raw_body.decode("utf-8") if isinstance(raw_body, bytes) else str(raw_body)
        message = f"{timestamp}\n{nonce}\n{body_text}\n".encode("utf-8")
        try:
            cert.public_key().verify(
                base64.b64decode(signature),
                message,
                padding.PKCS1v15(),
                hashes.SHA256(),
            )
        except Exception:  # noqa: BLE001
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付回调验签失败", 401) from None
        try:
            payload = json.loads(body_text)
        except ValueError:
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付回调 JSON 无效", 400) from None
        resource = payload.get("resource") or {}
        if str(resource.get("algorithm") or "") != "AEAD_AES_256_GCM":
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "不支持的微信支付回调加密算法", 400)
        key = self.config.apiv3_key.encode("utf-8")
        if len(key) != 32:
            raise DomainError("WECHAT_PAY_NOT_CONFIGURED", "微信支付 APIv3 key 必须为 32 字节", 503)
        try:
            plaintext = AESGCM(key).decrypt(
                str(resource.get("nonce") or "").encode("utf-8"),
                base64.b64decode(str(resource.get("ciphertext") or "")),
                str(resource.get("associated_data") or "").encode("utf-8") or None,
            )
            decrypted = json.loads(plaintext.decode("utf-8"))
        except Exception:  # noqa: BLE001
            raise DomainError("WECHAT_PAY_NOTIFY_INVALID", "微信支付回调解密失败", 401) from None
        return {
            "id": str(payload.get("id") or ""),
            "event_type": str(payload.get("event_type") or ""),
            "resource_type": str(payload.get("resource_type") or ""),
            "resource": decrypted,
        }


def get_client() -> WeChatPayClient:
    return WeChatPayClient(config_from_settings())


def is_configured() -> bool:
    if not settings.wechat_pay_enabled:
        return False
    try:
        return not config_from_settings().missing_fields()
    except DomainError:
        return False


class WechatPayChannel:
    """真实微信支付 v3 小程序渠道，兼容现有支付渠道协议。"""

    code = "wechat_pay"

    async def create(self, order: Any, amount: Any, context: dict[str, Any] | None = None) -> dict[str, Any]:
        openid = str((context or {}).get("payer_openid") or "").strip()
        if not openid:
            raise DomainError("WECHAT_MINI_NOT_BOUND", "当前账号未绑定微信小程序，无法发起微信支付", 409)
        order_no = str(getattr(order, "order_no", "") or "").strip()
        if not order_no:
            raise DomainError("MALL_ORDER_NOT_FOUND", "订单编号为空，无法发起微信支付", 409)
        client = get_client()
        prepay_id = await client.prepay_jsapi(
            out_trade_no=order_no,
            description=f"SaleBot订单 {order_no}",
            amount_fen=money_to_fen(amount),
            openid=openid,
            attach="miniapp",
        )
        pay_params = client.build_jsapi_pay_params(prepay_id)
        return {
            "provider_txn_id": prepay_id,
            "pending": True,
            "payload": {
                "channel": self.code,
                "prepay_id": prepay_id,
                "out_trade_no": order_no,
                "pay_params": pay_params,
            },
        }

    async def query(self, provider_txn_id: str) -> dict[str, Any]:
        return {"status": "pending", "provider_txn_id": provider_txn_id}

    async def refund(self, provider_txn_id: str, amount: Any) -> dict[str, Any]:
        return {"status": "processing", "provider_txn_id": provider_txn_id, "amount": str(amount)}

    def verify_callback(self, payload: dict[str, Any], signature: str) -> bool:
        # 真实微信支付回调必须校验平台签名并解密，不能走旧的 HMAC 回调协议。
        return False


__all__ = [
    "WeChatPayClient",
    "WeChatPayConfig",
    "WechatPayChannel",
    "config_from_settings",
    "fen_to_yuan",
    "get_client",
    "is_configured",
    "money_to_fen",
]
