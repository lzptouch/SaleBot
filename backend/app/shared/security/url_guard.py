"""远程图片 URL 的 SSRF 防护：协议/端口/域名与 DNS 解析后的 IP 校验。"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

from app.shared.config import settings
from app.shared.errors import DomainError

_ALLOWED_PORTS = {80, 443}
_BLOCKED_HOST_SUFFIXES = (".localhost", ".local", ".internal")


def is_public_ip(ip_text: str) -> bool:
    try:
        ip = ipaddress.ip_address(ip_text)
    except ValueError:
        return False
    if ip.version == 6 and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


async def validate_image_url(url: str) -> str:
    raw = (url or "").strip()
    if len(raw) > 2048:
        raise DomainError("IMAGE_URL_INVALID", "图片 URL 过长", 422)
    parsed = urlsplit(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise DomainError("IMAGE_URL_INVALID", "仅支持 http/https 图片 URL", 422)
    if parsed.username or parsed.password:
        raise DomainError("IMAGE_URL_INVALID", "图片 URL 不允许携带凭据", 422)
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host or host == "localhost" or host.endswith(_BLOCKED_HOST_SUFFIXES):
        raise DomainError("IMAGE_URL_FORBIDDEN", "图片 URL 目标不允许访问", 422)
    try:
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    except ValueError as exc:
        raise DomainError("IMAGE_URL_INVALID", "图片 URL 端口非法", 422) from exc
    allowed_ports = getattr(settings.image, "url_allowed_ports", _ALLOWED_PORTS)
    if port not in allowed_ports:
        raise DomainError("IMAGE_URL_FORBIDDEN", f"图片 URL 端口 {port} 不允许访问", 422)
    is_ip_literal = True
    try:
        ipaddress.ip_address(host)
    except ValueError:
        is_ip_literal = False
    if is_ip_literal and not is_public_ip(host):
        raise DomainError("IMAGE_URL_FORBIDDEN", "图片 URL 不允许指向内网或保留地址", 422)

    try:
        infos = await asyncio.wait_for(
            asyncio.to_thread(socket.getaddrinfo, host, port, type=socket.SOCK_STREAM),
            timeout=5.0,
        )
    except Exception as exc:
        raise DomainError("IMAGE_DOWNLOAD_FAILED", "图片 URL 域名解析失败", 422) from exc
    if not infos or any(not is_public_ip(info[4][0]) for info in infos):
        raise DomainError("IMAGE_URL_FORBIDDEN", "图片 URL 解析到内网或保留地址", 422)
    return raw
