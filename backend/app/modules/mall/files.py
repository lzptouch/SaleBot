"""通用文件台账与上传：文件落盘、签名 URL、分类与引用信息记录。

仅允许白名单后缀，限制 20MB；文件名由服务端生成，避免目录穿越。删除接口默认只删除台账，
显式 `remove_physical=True` 才移除磁盘文件，避免误删仍被内容引用的素材。
"""

from __future__ import annotations

import time
import uuid
from pathlib import Path
from typing import Any

from sqlalchemy import func, select

from app.modules.mall.models import MallFile, MallFileCategory
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.serialization import model_dict
from app.shared.uploads import UPLOAD_DIR, sign_upload_url

MAX_FILE_BYTES = 20 * 1024 * 1024
ALLOWED_EXTENSIONS = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".mp4": "video/mp4",
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".xls": "application/vnd.ms-excel",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
    ".txt": "text/plain",
    ".zip": "application/zip",
}


async def list_categories(*, admin: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        stmt = select(MallFileCategory)
        if not admin:
            stmt = stmt.where(MallFileCategory.status == "on")
        rows = (
            await db.execute(stmt.order_by(MallFileCategory.sort_order, MallFileCategory.name))
        ).scalars().all()
        return [model_dict(row) for row in rows]


async def save_category(payload: dict[str, Any], category_id: str = "") -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFileCategory, category_id) if category_id else None
            if category_id and row is None:
                raise DomainError("MALL_FILE_CATEGORY_NOT_FOUND", "文件分类不存在", 404)
            name = str(payload.get("name") or (row.name if row else "")).strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "文件分类名称不能为空", 422)
            duplicate = await db.scalar(
                select(MallFileCategory.id).where(
                    MallFileCategory.name == name,
                    MallFileCategory.id != (row.id if row else ""),
                )
            )
            if duplicate:
                raise DomainError("MALL_FILE_CATEGORY_DUPLICATE", "文件分类名称已存在", 409)
            if row is None:
                row = MallFileCategory(name=name)
                db.add(row)
            row.name = name[:64]
            row.sort_order = int(payload.get("sort_order", row.sort_order or 0))
            row.status = str(payload.get("status") or row.status or "on")
            await db.flush()
            return model_dict(row)


async def delete_category(category_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFileCategory, category_id)
            if row is None:
                raise DomainError("MALL_FILE_CATEGORY_NOT_FOUND", "文件分类不存在", 404)
            used = await db.scalar(
                select(func.count()).select_from(MallFile).where(MallFile.category_id == category_id)
            )
            if int(used or 0) > 0:
                raise DomainError("MALL_FILE_CATEGORY_IN_USE", "分类下仍有文件，请先迁移或删除文件", 409)
            await db.delete(row)
            return {"id": category_id, "deleted": True}


async def create_file_record(
    *,
    filename: str,
    file_path: str,
    url: str,
    mime: str,
    size: int,
    uploader_id: str,
    category_id: str = "",
) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            if category_id and await db.get(MallFileCategory, category_id) is None:
                raise DomainError("MALL_FILE_CATEGORY_NOT_FOUND", "文件分类不存在", 422)
            row = MallFile(
                category_id=category_id,
                filename=filename[:255],
                file_path=file_path[:512],
                url=url[:1024],
                mime=mime[:128],
                size=size,
                uploader_id=uploader_id,
                status="on",
            )
            db.add(row)
            await db.flush()
            return model_dict(row)


async def save_upload(
    data: bytes,
    *,
    filename: str,
    content_type: str,
    uploader_id: str,
    category_id: str = "",
) -> dict[str, Any]:
    if not data:
        raise DomainError("VALIDATION_ERROR", "文件为空", 422)
    if len(data) > MAX_FILE_BYTES:
        raise DomainError("VALIDATION_ERROR", "文件不能超过 20MB", 413)
    original = Path(filename or "upload.bin").name
    suffix = Path(original).suffix.lower()
    mime = ALLOWED_EXTENSIONS.get(suffix)
    if not mime:
        raise DomainError(
            "VALIDATION_ERROR",
            "不支持的文件类型（仅支持常见图片、视频、PDF、Office、CSV、TXT、ZIP）",
            422,
        )
    safe_name = f"{int(time.time() * 1000)}_{uuid.uuid4().hex[:12]}{suffix}"
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = UPLOAD_DIR / safe_name
    target.write_bytes(data)
    url = sign_upload_url(safe_name)
    record = await create_file_record(
        filename=original,
        file_path=safe_name,
        url=url,
        mime=mime if not content_type else str(content_type)[:128],
        size=len(data),
        uploader_id=uploader_id,
        category_id=category_id,
    )
    record["file_path"] = safe_name
    return record


async def list_files(
    *,
    category_id: str = "",
    page: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    page = max(1, page)
    page_size = max(1, min(page_size, 50))
    async with SessionLocal() as db:
        stmt = select(MallFile).where(MallFile.status == "on")
        if category_id:
            stmt = stmt.where(MallFile.category_id == category_id)
        total = await db.scalar(select(func.count()).select_from(stmt.subquery()))
        rows = (
            await db.execute(
                stmt.order_by(MallFile.created_at.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        ).scalars().all()
        return {
            "items": [model_dict(row) for row in rows],
            "total": int(total or 0),
            "page": page,
            "page_size": page_size,
        }


async def delete_file(file_id: str, *, remove_physical: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(MallFile, file_id)
            if row is None:
                raise DomainError("MALL_FILE_NOT_FOUND", "文件不存在", 404)
            file_path = row.file_path
            await db.delete(row)
        if remove_physical and file_path:
            target = (UPLOAD_DIR / file_path).resolve()
            if target.is_relative_to(UPLOAD_DIR.resolve()) and target.is_file():
                target.unlink()
        return {"id": file_id, "deleted": True, "physical_removed": bool(remove_physical)}


__all__ = [
    "ALLOWED_EXTENSIONS",
    "MAX_FILE_BYTES",
    "create_file_record",
    "delete_category",
    "delete_file",
    "list_categories",
    "list_files",
    "save_category",
    "save_upload",
]
