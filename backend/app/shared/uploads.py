"""上传目录与签名 URL 的跨域共享契约。

商城通用文件与图像识别共用同一上传目录和签名算法；业务域只依赖本共享模块，
不互相 import。`/uploads/{path}` 路由由应用层使用 `verify_upload_signature` 校验。
"""

from __future__ import annotations

import hashlib
import hmac
import os
import time
from urllib.parse import quote, urlsplit

from app.shared.config import BACKEND_DIR, settings

UPLOAD_DIR = BACKEND_DIR / "data" / "uploads"


def public_base_url() -> str:
    # 未显式配置时跟随当前 API 端口，避免本地换端口后签名图片仍指向 8100。
    return (os.getenv("APP_PUBLIC_BASE_URL") or f"http://127.0.0.1:{settings.app_port}").rstrip("/")


def _upload_signature(file_path: str, expires: int) -> str:
    key = hashlib.sha256(settings.field_crypto_key.encode()).digest()
    return hmac.new(key, f"{file_path}:{expires}".encode(), hashlib.sha256).hexdigest()[:32]


def sign_upload_url(
    file_path: str, *, base_url: str | None = None, ttl_seconds: int | None = None
) -> str:
    normalized = file_path.lstrip("/")
    expires = int(time.time()) + (
        ttl_seconds if ttl_seconds is not None else settings.upload_url_ttl_seconds
    )
    sig = _upload_signature(normalized, expires)
    prefix = (base_url or public_base_url()).rstrip("/")
    return f"{prefix}/uploads/{quote(normalized)}?expires={expires}&sig={sig}"


def verify_upload_signature(file_path: str, expires: int | None, sig: str) -> bool:
    if not expires or not sig or expires < int(time.time()):
        return False
    expected = _upload_signature(file_path.lstrip("/"), expires)
    return hmac.compare_digest(expected, sig)


async def delete_upload_files(urls: set[str]) -> dict[str, int]:
    """按 /uploads/ 公开 URL 安全删除本地上传文件（防目录穿越）。"""
    root = UPLOAD_DIR.resolve()
    deleted = failed = 0
    for url in urls:
        rel = urlsplit(url).path.removeprefix("/uploads/").strip("/")
        if not rel:
            continue
        target = (root / rel).resolve()
        try:
            if not target.is_relative_to(root) or not target.is_file():
                continue
            target.unlink()
            deleted += 1
        except OSError:
            failed += 1
    return {"deleted": deleted, "failed": failed}


__all__ = [
    "UPLOAD_DIR",
    "delete_upload_files",
    "public_base_url",
    "sign_upload_url",
    "verify_upload_signature",
]
