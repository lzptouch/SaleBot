"""预处理：URL 下载（SSRF 防护） / 解码校验 / MIME 识别 / PDF 拆页。"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
from collections import OrderedDict
from typing import Any
from urllib.parse import urljoin

import httpx
from PIL import Image

from app.modules.vision.pipeline import monitor
from app.shared.bulkhead import Bulkhead, BulkheadRejected
from app.shared.config import settings
from app.shared.deadline import current_deadline, wait_budget
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.metrics import inc, set_gauge
from app.shared.security.url_guard import validate_image_url

logger = get_logger(__name__)

try:
    import pymupdf  # type: ignore[import-not-found]
except ImportError:
    pymupdf = None

_MIME_BY_EXT = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
}

download_bulkhead = Bulkhead(limit=settings.image.download_concurrency, name="image_download", acquire_timeout=settings.image.download_queue_timeout_sec)
pdf_bulkhead = Bulkhead(limit=settings.image.pdf_concurrency, name="image_pdf", acquire_timeout=settings.image.pdf_queue_timeout_sec)
workflow_bulkhead = Bulkhead(limit=settings.image.workflow_concurrency, name="image_workflow", acquire_timeout=settings.image.workflow_timeout_sec)
admission_bulkhead = Bulkhead(limit=settings.image.admission_concurrency, name="image_admission", acquire_timeout=settings.image.admission_timeout_sec)

_ALL_BULKHEADS = (admission_bulkhead, workflow_bulkhead, download_bulkhead, pdf_bulkhead)

_URL_CACHE: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()
_URL_CACHE_MAX = 256


def _md5_hex(data: bytes) -> str:
    return hashlib.md5(data).hexdigest()


def detect_mime(data: bytes, filename: str = "") -> str:
    if data.startswith(b"%PDF"):
        return "application/pdf"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith(b"GIF8"):
        return "image/gif"
    if data.startswith(b"BM"):
        return "image/bmp"
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    return _MIME_BY_EXT.get(ext, "")


def _check_size(data: bytes, limit_mb: int) -> None:
    if len(data) > limit_mb * 1024 * 1024:
        from app.shared.errors import DomainError


        raise DomainError("IMAGE_TOO_LARGE", f"图片不能超过 {limit_mb}MB", 413)


def pdf_bytes_to_data_urls(pdf_bytes: bytes) -> list[str]:
    if pymupdf is None:
        from app.shared.errors import DomainError


        raise DomainError("IMAGE_PDF_UNAVAILABLE", "服务端未安装 PyMuPDF，暂不支持 PDF", 422)
    doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    try:
        if len(doc) > settings.image.pdf_max_pages:
            from app.shared.errors import DomainError


            raise DomainError("IMAGE_PDF_TOO_MANY_PAGES", f"PDF 页数超过上限 {settings.image.pdf_max_pages}", 422)
        out: list[str] = []
        zoom = pymupdf.Matrix(1.4, 1.4)
        for i in range(min(len(doc), settings.image.pdf_max_pages)):
            pix = doc[i].get_pixmap(matrix=zoom)
            out.append(f"data:image/png;base64,{base64.b64encode(pix.tobytes('png')).decode()}")
        return out
    finally:
        doc.close()


def _sync_to_data_urls(data: bytes, filename: str) -> tuple[list[str], list[dict[str, Any]]]:
    """同步解码（在线程池调用）：返回 (data_urls, metas)。"""
    mime = detect_mime(data, filename)
    if mime == "application/pdf":
        urls = pdf_bytes_to_data_urls(data)
        metas: list[dict[str, Any]] = []
        for u in urls:
            raw = base64.b64decode(u.split(",", 1)[1])
            with Image.open(io.BytesIO(raw)) as im:
                metas.append({"width": im.width, "height": im.height, "format": im.format, "file_size_bytes": len(raw), "filename": filename, "md5": _md5_hex(raw)})
        return urls, metas
    if mime not in _MIME_BY_EXT.values():
        from app.shared.errors import DomainError


        raise DomainError("IMAGE_UNSUPPORTED_TYPE", f"不支持的文件类型: {filename or mime}", 422)
    try:
        with Image.open(io.BytesIO(data)) as im:
            width, height, fmt = im.width, im.height, im.format
            im.verify()
    except Exception as exc:
        from app.shared.errors import DomainError


        raise DomainError("IMAGE_CORRUPTED", f"图片损坏或无法解析: {filename}", 422) from exc
    data_url = f"data:{mime};base64,{base64.b64encode(data).decode()}"
    return [data_url], [{"width": width, "height": height, "format": fmt, "file_size_bytes": len(data), "filename": filename, "md5": _md5_hex(data)}]


async def to_data_urls(data: bytes, filename: str = "") -> tuple[list[str], list[dict[str, Any]]]:
    _check_size(data, settings.image.max_file_size_mb)
    try:
        async with pdf_bulkhead.slot():
            set_gauge(monitor.INFLIGHT_GAUGE, pdf_bulkhead.in_flight, {"name": pdf_bulkhead.name})
            urls, metas = await asyncio.wait_for(
                asyncio.to_thread(_sync_to_data_urls, data, filename),
                timeout=wait_budget(current_deadline(), 30.0),
            )
            return urls, metas
    except BulkheadRejected as exc:
        inc(monitor.REJECTED_TOTAL, {"name": pdf_bulkhead.name})
        from app.shared.errors import DomainError


        raise DomainError("IMAGE_PDF_BUSY", "PDF/图片解析排队超时", 429) from exc
    finally:
        set_gauge(monitor.INFLIGHT_GAUGE, pdf_bulkhead.in_flight, {"name": pdf_bulkhead.name})


async def _fetch_validated_url(url: str) -> bytes:
    """手动跟随重定向，每一跳都做 SSRF 校验，并边读边限制响应体大小。"""
    limit = settings.image.max_download_size_mb * 1024 * 1024
    timeout = httpx.Timeout(
        wait_budget(current_deadline(), settings.image.url_total_timeout_sec),
        connect=settings.image.url_connect_timeout_sec,
        read=settings.image.url_read_timeout_sec,
    )
    current = await validate_image_url(url)
    async with httpx.AsyncClient(
        timeout=timeout,
        follow_redirects=False,
        limits=httpx.Limits(max_connections=settings.image.download_concurrency),
    ) as client:
        for hop in range(max(0, settings.image.url_max_redirects) + 1):
            async with client.stream("GET", current) as resp:
                if resp.status_code in {301, 302, 303, 307, 308}:
                    location = resp.headers.get("Location", "")
                    if not location or hop >= settings.image.url_max_redirects:
                        raise DomainError("IMAGE_DOWNLOAD_FAILED", "图片 URL 重定向次数超限或缺少 Location", 422)
                    current = await validate_image_url(urljoin(current, location))
                    continue
                if 400 <= resp.status_code < 500:
                    raise DomainError("IMAGE_DOWNLOAD_FAILED", f"下载失败 HTTP {resp.status_code}", 422)
                resp.raise_for_status()
                declared = resp.headers.get("Content-Length")
                if declared and declared.isdigit() and int(declared) > limit:
                    raise DomainError("IMAGE_TOO_LARGE", f"图片不能超过 {settings.image.max_download_size_mb}MB", 413)
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes(65536):
                    total += len(chunk)
                    if total > limit:
                        raise DomainError("IMAGE_TOO_LARGE", f"图片不能超过 {settings.image.max_download_size_mb}MB", 413)
                    chunks.append(chunk)
                data = b"".join(chunks)
                if not detect_mime(data):
                    raise DomainError("IMAGE_UNSUPPORTED_TYPE", "下载内容不是受支持的图片或 PDF", 422)
                return data
    raise DomainError("IMAGE_DOWNLOAD_FAILED", "图片 URL 重定向次数超限", 422)


async def download_url(url: str) -> bytes:
    """带重试、SSRF 防护与并发舱壁的 URL 下载（4xx/SSRF 拒绝不重试）。"""
    try:
        async with download_bulkhead.slot():
            set_gauge(monitor.INFLIGHT_GAUGE, download_bulkhead.in_flight, {"name": download_bulkhead.name})
            last_exc: Exception | None = None
            for attempt in range(settings.image.url_retry_times + 1):
                try:
                    return await _fetch_validated_url(url)
                except BulkheadRejected:
                    raise
                except DomainError as exc:
                    if exc.status in {401, 403, 413} or exc.code in {"IMAGE_URL_FORBIDDEN", "IMAGE_URL_INVALID", "IMAGE_TOO_LARGE"}:
                        raise
                    last_exc = exc
                    if attempt < settings.image.url_retry_times:
                        await asyncio.sleep(0.3 * (attempt + 1))
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    if attempt < settings.image.url_retry_times:
                        await asyncio.sleep(0.3 * (attempt + 1))
            raise DomainError("IMAGE_DOWNLOAD_FAILED", f"URL 下载失败: {str(last_exc)[:120]}", 422) from last_exc
    except BulkheadRejected as exc:
        inc(monitor.REJECTED_TOTAL, {"name": download_bulkhead.name})
        raise DomainError("IMAGE_DOWNLOAD_TIMEOUT", "URL 下载槽排队超时", 429) from exc
    finally:
        set_gauge(monitor.INFLIGHT_GAUGE, download_bulkhead.in_flight, {"name": download_bulkhead.name})


def bulkhead_stats() -> list[dict[str, Any]]:
    return [{**b.stats(), "name": b.name} for b in _ALL_BULKHEADS]
