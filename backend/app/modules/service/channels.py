"""渠道适配器抽象（W2-2）：新增渠道只需实现 ChannelAdapter 并注册。

职责划分：
- 适配器只做**消息形态转换与身份映射**（normalize_inbound / render_outbound /
  identity_map），不碰投递通道本身；
- 投递通道（SMTP、站内会话、未来第三方 IM SDK）由具体实现注入，保持可测；
- ``process_inbound`` 是统一入口pipeline：normalize → identity → 会话 → 业务应答 →
  render_outbound → 投递，既有 widget/email 行为保持不变。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Protocol

from app.shared.errors import DomainError

DeliverFunc = Callable[[str, dict[str, Any]], Awaitable[dict[str, Any]]]


@dataclass
class InboundMessage:
    """归一化后的渠道入站消息。"""

    visitor_key: str
    display_name: str
    text: str
    subject: str = ""
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class OutboundRender:
    """渲染后的出站载荷（不同渠道包装不同，如邮件需要主题）。"""

    text: str
    subject: str = ""


class ChannelAdapter(Protocol):
    """渠道适配器协议。"""

    channel: str

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage: ...

    def identity_map(self, message: InboundMessage) -> tuple[str, str]:
        """返回 (username 前缀, 访客键) 二元组。"""
        ...

    def render_outbound(self, reply_text: str, inbound: InboundMessage) -> OutboundRender: ...

    async def deliver(self, render: OutboundRender, destination: str) -> dict[str, Any]:
        """投递到渠道目的地（如收件人邮箱）；站内渠道可为 no-op。"""
        ...


class WidgetAdapter:
    """Web Widget 渠道：访客 id 直映射，出站为原始文本（前端自行渲染）。"""

    channel = "widget"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        from app.modules.service import widget

        visitor_id = widget.validate_visitor_id(str(payload.get("visitor_id") or ""))
        text = str(payload.get("text") or "").strip()
        if not text:
            raise DomainError("VALIDATION_ERROR", "消息为空", 422)
        return InboundMessage(
            visitor_key=visitor_id,
            display_name=str(payload.get("display_name") or "网页访客")[:64],
            text=text[:4000],
        )

    def identity_map(self, message: InboundMessage) -> tuple[str, str]:
        return "widget", message.visitor_key

    def render_outbound(self, reply_text: str, inbound: InboundMessage) -> OutboundRender:
        return OutboundRender(text=reply_text)

    async def deliver(self, render: OutboundRender, destination: str) -> dict[str, Any]:
        return {"sent": True, "channel": self.channel, "inline": True}


class EmailAdapter:
    """邮件渠道：发件人摘要为访客键，出站包装 Re: 主题并走 SMTP/记录通道。"""

    channel = "email"

    def normalize_inbound(self, payload: dict[str, Any]) -> InboundMessage:
        sender = str(payload.get("from_email") or payload.get("from") or "").strip().lower()
        if "@" not in sender or len(sender) > 255:
            raise DomainError("VALIDATION_ERROR", "发件人邮箱非法", 422)
        text = str(payload.get("text") or "").strip()
        if not text:
            raise DomainError("VALIDATION_ERROR", "邮件正文为空", 422)
        return InboundMessage(
            visitor_key=hashlib.sha256(sender.encode()).hexdigest()[:16],
            display_name=sender.split("@", 1)[0][:64],
            text=text[:4000],
            subject=str(payload.get("subject") or "邮件咨询")[:120],
            meta={"from_email": sender},
        )

    def identity_map(self, message: InboundMessage) -> tuple[str, str]:
        return "email", message.visitor_key

    def render_outbound(self, reply_text: str, inbound: InboundMessage) -> OutboundRender:
        subject = inbound.subject if inbound.subject.startswith("Re:") else f"Re: {inbound.subject}"
        return OutboundRender(text=reply_text, subject=subject)

    async def deliver(self, render: OutboundRender, destination: str) -> dict[str, Any]:
        from app.modules.service import widget

        return await widget.send_email_outbound(destination, render.subject, render.text)


_REGISTRY: dict[str, ChannelAdapter] = {}


def register_adapter(adapter: ChannelAdapter) -> None:
    _REGISTRY[adapter.channel] = adapter


def get_adapter(channel: str) -> ChannelAdapter:
    adapter = _REGISTRY.get(channel)
    if adapter is None:
        raise DomainError("VALIDATION_ERROR", f"未知渠道: {channel}", 422)
    return adapter


def list_channels() -> list[str]:
    return sorted(_REGISTRY)


# 内置渠道注册（行为与适配器抽象前一致）
register_adapter(WidgetAdapter())
register_adapter(EmailAdapter())


async def process_inbound(channel: str, payload: dict[str, Any], token: str = "") -> dict[str, Any]:
    """统一入站 pipeline（W2-2）；邮件渠道需携带回调令牌。"""
    from app.modules.service import service, widget

    adapter = get_adapter(channel)
    if channel == "email":
        widget.verify_channel_token(token)
    inbound = adapter.normalize_inbound(payload)
    prefix, visitor_key = adapter.identity_map(inbound)
    account = await widget.get_or_create_guest(visitor_key, inbound.display_name, prefix=prefix)
    session = await widget.get_or_create_channel_session(account, channel=channel)

    from app.platform.audit.service import audit

    await audit("system", "system", f"channel.{channel}.inbound", "service_session", session.id, after={"visitor": inbound.visitor_key})
    result = await service.request_service_message(account, session.id, inbound.text)
    reply = (result.get("message") or {}).get("content", "")
    delivery: dict[str, Any] = {"sent": False}
    if reply:
        render = adapter.render_outbound(reply, inbound)
        destination = str(inbound.meta.get("from_email", "")) if channel == "email" else ""
        delivery = await adapter.deliver(render, destination)
    return {"session_id": session.id, "status": result.get("status"), "reply": reply, "delivery": delivery}
