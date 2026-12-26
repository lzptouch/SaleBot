"""多模态图片理解：上传、Vision OCR / 场景理解、图文上下文组装。"""

from __future__ import annotations

import hashlib
import hmac
import io
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import UploadFile
from PIL import Image

from app.shared.config import BACKEND_DIR, settings
from app.shared.errors import DomainError

UPLOAD_DIR = BACKEND_DIR / "data" / "uploads"
MAX_IMAGE_BYTES = 10 * 1024 * 1024
ALLOWED_MIMES = {"image/png", "image/jpeg", "image/jpg", "image/webp", "image/gif"}

SCENE_TYPE_LABELS = {
    "product": "商品咨询",
    "order": "订单截图",
    "payment": "支付凭证",
    "logistics": "物流信息",
    "after_sales": "售后问题",
    "other": "其他图片",
}


def public_base_url() -> str:
    return os.getenv("APP_PUBLIC_BASE_URL", "http://127.0.0.1:8100").rstrip("/")


async def read_upload_limited(file: UploadFile, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    """限量读取上传文件，避免把整个超大请求一次性读入内存。"""
    chunks: list[bytes] = []
    total = 0
    while True:
        chunk = await file.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise DomainError("VALIDATION_ERROR", f"文件不能超过 {max_bytes // (1024 * 1024)}MB", 413)
        chunks.append(chunk)
    return b"".join(chunks)


def _upload_signature(file_path: str, expires: int) -> str:
    key = hashlib.sha256(settings.field_crypto_key.encode()).digest()
    return hmac.new(key, f"{file_path}:{expires}".encode(), hashlib.sha256).hexdigest()[:32]


def sign_upload_url(file_path: str, *, base_url: str | None = None, ttl_seconds: int | None = None) -> str:
    normalized = file_path.lstrip("/")
    expires = int(time.time()) + (ttl_seconds if ttl_seconds is not None else settings.upload_url_ttl_seconds)
    sig = _upload_signature(normalized, expires)
    prefix = (base_url or public_base_url()).rstrip("/")
    return f"{prefix}/uploads/{quote(normalized)}?expires={expires}&sig={sig}"


def verify_upload_signature(file_path: str, expires: int | None, sig: str) -> bool:
    if not expires or not sig or expires < int(time.time()):
        return False
    expected = _upload_signature(file_path.lstrip("/"), expires)
    return hmac.compare_digest(expected, sig)


async def save_upload_image(data: bytes, filename: str, content_type: str) -> dict[str, Any]:
    """校验并落盘上传图片，返回签名 URL 与相对路径（供 analyze_image 工具读取）。"""
    if not data:
        raise DomainError("VALIDATION_ERROR", "图片为空", 422)
    if len(data) > MAX_IMAGE_BYTES:
        raise DomainError("VALIDATION_ERROR", "图片不能超过 10MB", 413)
    mime = (content_type or "").lower()
    if mime not in ALLOWED_MIMES:
        ext = Path(filename).suffix.lower()
        mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp", ".gif": "image/gif"}.get(ext, "")
        if not mime:
            raise DomainError("VALIDATION_ERROR", "仅支持 PNG / JPEG / WebP / GIF 图片", 422)
    try:
        with Image.open(io.BytesIO(data)) as img:
            width, height, fmt = img.width, img.height, img.format
    except Exception as exc:
        raise DomainError("VALIDATION_ERROR", "图片文件损坏或无法解析", 422) from exc

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    safe_name = f"{int(datetime.now(UTC).timestamp() * 1000)}_{os.getpid()}.{fmt.lower()}"
    (UPLOAD_DIR / safe_name).write_bytes(data)
    return {
        "url": sign_upload_url(safe_name),
        "file_path": safe_name,
        "filename": filename,
        "mime": mime,
        "width": width,
        "height": height,
        "format": fmt,
    }


async def enrich_order_context(account: Any, order_no: str | None) -> dict[str, Any] | None:
    """若图像分析提取到订单号，联查当前用户的商城订单，为对话回复补充真实订单状态。"""
    if not order_no:
        return None
    from sqlalchemy import select

    from app.bootstrap.models import Order
    from app.shared.db import SessionLocal

    status_labels = {
        "created": "待支付",
        "paid": "已支付",
        "shipped": "已发货",
        "completed": "已完成",
        "cancelled": "已取消",
        "refunded": "已退款",
    }
    async with SessionLocal() as db:
        stmt = select(Order).where(Order.order_no == order_no)
        if getattr(account, "primary_role", "user") == "user":
            stmt = stmt.where(Order.account_id == account.id)
        order = await db.scalar(stmt.limit(1))
        if not order:
            return {"order_no": order_no, "found": False}
        return {
            "found": True,
            "order_id": order.id,
            "order_no": order.order_no,
            "status": order.status,
            "status_label": status_labels.get(order.status, order.status),
            "pay_amount": float(order.pay_amount or 0),
            "logistics_no": order.logistics_no or "",
        }


def build_image_analysis(saved: dict[str, Any], tool_result: dict[str, Any]) -> dict[str, Any]:
    """把 analyze_image 工具返回的结构化字段与附件信息合并为对话上下文。"""
    info = tool_result.get("analysis") or {}
    key_fields = {
        k: info.get(k)
        for k in ("product_name", "order_no", "sku", "amount", "currency", "payment_status", "tracking_no", "issue_type")
        if info.get(k) not in (None, "")
    }
    order_context = tool_result.get("order_context")
    if order_context and order_context.get("found"):
        key_fields["order_status"] = order_context["status_label"]
        if order_context.get("logistics_no") and not key_fields.get("tracking_no"):
            key_fields["tracking_no"] = order_context["logistics_no"]
    # W4-2 低置信提示：置信度不足的字段随上下文注入，模型回复时引导向用户核实
    low_fields = [str(f) for f in (tool_result.get("lowConfidenceFields") or []) if f]
    needs_review = bool(tool_result.get("needsReview"))
    return {
        **saved,
        "scene_type": info.get("scene_type") or "other",
        "summary": info.get("description") or "",
        "ocr_text": info.get("ocr_text") or "",
        "key_fields": key_fields,
        "urgency": info.get("urgency") or "normal",
        "reply_points": info.get("reply_points") or [],
        "order_context": order_context,
        "latency_ms": (tool_result.get("extraction") or {}).get("elapsed_ms"),
        "confidence": tool_result.get("confidence"),
        "low_confidence_fields": low_fields,
        "needs_review": needs_review,
        "low_confidence_note": (f"注意：图像解析置信度较低（{tool_result.get('confidence')}），"
                                f"字段 {', '.join(low_fields)} 需向用户确认后再作结论。") if needs_review else "",
    }


def image_context_text(analysis: dict[str, Any], user_text: str = "") -> str:
    """把购物场景结构化分析字段组装进对话上下文，驱动销售/客服针对性回复。"""
    parts: list[str] = []
    if user_text.strip():
        parts.append(user_text.strip())
    scene_type = str(analysis.get("scene_type") or "other")
    scene_label = SCENE_TYPE_LABELS.get(scene_type, scene_type)
    parts.append(f"【图片类型】{scene_label}（{scene_type}）")
    if analysis.get("summary"):
        parts.append(f"【图片分析】{analysis['summary']}")
    key_fields = analysis.get("key_fields") or {}
    if key_fields:
        import json

        parts.append(f"【图片提取字段】{json.dumps(key_fields, ensure_ascii=False)}")
    order_ctx = analysis.get("order_context") or {}
    if order_ctx.get("found"):
        parts.append(
            f"【关联商城订单】订单号 {order_ctx['order_no']} 当前状态为「{order_ctx['status_label']}」，实付 ¥{order_ctx['pay_amount']:.2f}"
            + (f"，物流单号 {order_ctx['logistics_no']}" if order_ctx.get("logistics_no") else "")
        )
    if analysis.get("reply_points"):
        points = "；".join(str(p) for p in analysis["reply_points"][:3])
        parts.append(f"【建议回复要点】{points}")
    if analysis.get("urgency") == "high":
        parts.append("【紧急程度】高：请优先安抚用户情绪，并给出明确的处理路径或转人工。")
    if analysis.get("ocr_text"):
        parts.append(f"【图片文字】{analysis['ocr_text']}")
    elif analysis.get("analysis_error"):
        parts.append("【提示】图片结构化分析暂时不可用，请结合用户文字说明回答，必要时引导转人工客服处理。")
    return "\n".join(parts) or "请分析我上传的图片。"


async def delete_upload_files(urls: set[str]) -> dict[str, int]:
    """按 /uploads/ 公开 URL 安全删除本地上传文件（防目录穿越）。"""
    from urllib.parse import urlsplit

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
