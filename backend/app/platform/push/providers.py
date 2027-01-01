"""推送 provider 适配：可验证 mock 与 Expo Push HTTP 通道。"""

from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

import httpx

from app.shared.config import settings


@dataclass(frozen=True)
class PushEnvelope:
    account_id: str
    category: str
    title: str
    body: str
    deep_link: str
    dedup_key: str


@dataclass(frozen=True)
class PushResult:
    provider_message_id: str


class PushProviderError(Exception):
    def __init__(self, message: str, *, retryable: bool = True, invalid_token: bool = False):
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.invalid_token = invalid_token


class PushProvider:
    name = ""

    async def send(self, *, token: str, message: PushEnvelope) -> PushResult:
        raise NotImplementedError


class MockPushProvider(PushProvider):
    """仅用于非生产联调/自动化；不伪装成真实厂商投递。"""

    name = "mock"

    async def send(self, *, token: str, message: PushEnvelope) -> PushResult:
        if not token or "invalid" in token.lower():
            raise PushProviderError("推送令牌无效", retryable=False, invalid_token=True)
        if "retry" in token.lower():
            raise PushProviderError("mock 瞬时失败，等待重试", retryable=True)
        return PushResult(provider_message_id=f"mock-{uuid4().hex}")


class ExpoPushProvider(PushProvider):
    name = "expo"

    async def send(self, *, token: str, message: PushEnvelope) -> PushResult:
        if not token.startswith(("ExponentPushToken[", "ExpoPushToken[")):
            raise PushProviderError("推送令牌格式无效", retryable=False, invalid_token=True)
        payload = {
            "to": token,
            "title": message.title,
            "body": message.body,
            "data": {"deep_link": message.deep_link, "category": message.category},
            "sound": "default",
            "priority": "high",
            "channelId": "default",
        }
        headers = {"accept": "application/json", "content-type": "application/json"}
        if settings.expo_push_access_token:
            headers["authorization"] = f"Bearer {settings.expo_push_access_token}"
        try:
            async with httpx.AsyncClient(timeout=settings.push_http_timeout_seconds) as client:
                response = await client.post(settings.expo_push_api_url, headers=headers, json=payload)
        except Exception as exc:  # noqa: BLE001 - 网络错误交给 outbox 重试
            raise PushProviderError(f"推送网关不可用：{str(exc)[:160]}", retryable=True) from None
        if response.status_code >= 500:
            raise PushProviderError(f"推送网关临时错误（HTTP {response.status_code}）", retryable=True)
        if response.status_code >= 400:
            raise PushProviderError(f"推送网关拒绝请求（HTTP {response.status_code}）", retryable=False)
        try:
            body = response.json()
        except ValueError:
            raise PushProviderError("推送网关返回非 JSON 响应", retryable=True) from None
        data = body.get("data") if isinstance(body, dict) else None
        if not isinstance(data, dict) or data.get("status") != "ok":
            details = data.get("details") if isinstance(data, dict) else {}
            code = str((details or {}).get("error") or "")
            provider_message = str((data or {}).get("message") or "推送网关返回失败") if isinstance(data, dict) else "推送网关返回失败"
            invalid = code == "DeviceNotRegistered"
            retryable = code in {"MessageRateExceeded", "MessageTooBig"} and not invalid
            raise PushProviderError(provider_message[:200], retryable=retryable, invalid_token=invalid)
        provider_message_id = str(data.get("id") or "")
        if not provider_message_id:
            raise PushProviderError("推送网关未返回消息 ID", retryable=True)
        return PushResult(provider_message_id=provider_message_id)


def resolve_provider(device_provider: str) -> PushProvider:
    configured = str(settings.push_provider or "auto").strip().lower()
    name = configured if configured not in {"", "auto"} else str(device_provider or "").strip().lower()
    if name == "mock":
        if settings.env == "prod":
            raise PushProviderError("生产环境禁止使用 mock 推送通道", retryable=False)
        return MockPushProvider()
    if name == "expo":
        return ExpoPushProvider()
    if not name:
        raise PushProviderError("设备未注册推送渠道", retryable=False)
    raise PushProviderError(f"尚未接入推送渠道：{name}", retryable=False)
