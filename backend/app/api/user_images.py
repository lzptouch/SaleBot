"""用户端图像分析端点：统一经 analyze_image 工具发起购物场景分析、读取本人记录。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.bootstrap.models import Account
from app.modules.vision import chat_ocr as multimodal
from app.modules.vision.pipeline import repository
from app.platform.identity.auth import require_permission
from app.platform.operations.tools import execute_tool
from app.schemas.image import ImageUrlRequest
from app.shared.config import settings
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/user", tags=["用户端-图像分析"])


@router.post("/images/analyze")
async def analyze_images(
    files: list[UploadFile] = File(...),
    message_id: str = Form(default=""),
    thread_id: str = Form(default=""),
    user_text: str = Form(default=""),
    account: Account = Depends(require_permission("image:analyze")),
):
    max_items = settings.image.max_images_per_request
    if max_items > 0 and len(files) > max_items:
        raise DomainError("IMAGE_INPUT_EMPTY", f"单次最多 {max_items} 个文件", 422)
    raw: list[tuple[bytes, str]] = []
    total_bytes = 0
    max_total = settings.image.max_total_upload_mb * 1024 * 1024
    for f in files:
        data = await multimodal.read_upload_limited(f, settings.image.max_file_size_mb * 1024 * 1024)
        total_bytes += len(data)
        if total_bytes > max_total:
            raise DomainError("IMAGE_TOO_LARGE", f"单次上传总大小不能超过 {settings.image.max_total_upload_mb}MB", 413)
        raw.append((data, f.filename or "image.png"))
    result = await execute_tool(
        "analyze_image",
        {
            "files": raw,
            "message_id": message_id or None,
            "thread_id": thread_id or None,
            "user_text": user_text or None,
            "source": "user",
        },
        account,
    )
    return ok(result)


@router.post("/images/analyze-url")
async def analyze_images_url(
    payload: ImageUrlRequest,
    account: Account = Depends(require_permission("image:analyze")),
):
    result = await execute_tool(
        "analyze_image",
        {
            "image_urls": payload.image_urls,
            "data_base64": payload.base64String,
            "message_id": payload.message_id,
            "thread_id": payload.thread_id,
            "user_text": payload.user_text,
            "source": "user",
        },
        account,
    )
    return ok(result)


@router.get("/images/records")
async def my_image_records(
    page: int = 1,
    page_size: int = 20,
    keyword: str = "",
    account: Account = Depends(require_permission("image:record.read.own")),
):
    return ok(
        await repository.list_analysis(
            account_id=account.id, keyword=keyword, page=page, page_size=page_size
        )
    )


@router.get("/images/records/{image_id}")
async def my_image_record_detail(
    image_id: str,
    account: Account = Depends(require_permission("image:record.read.own")),
):
    row = await repository.get_analysis(image_id)
    if row is None:
        raise DomainError("IMAGE_RECORD_NOT_FOUND", "分析记录不存在", 404)
    if row.get("account_id") != account.id:
        raise DomainError("IMAGE_RECORD_FORBIDDEN", "不能访问他人的分析记录", 403)
    return ok(row)
