"""管理端图像识别端点：分析记录、审计日志、运行监控与治理（已移除分类与人工审核）。"""

from __future__ import annotations

import asyncio
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.bootstrap.models import Account
from app.modules.vision import service as image_analysis
from app.modules.vision.pipeline import cache, monitor, preprocess, repository
from app.platform.audit.service import audit
from app.platform.identity.auth import require_permission
from app.schemas.image import (
    ImageAnalysisUpdateRequest,
    SimulateRequest,
    SwitchesRequest,
)
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/admin/images", tags=["管理端-图像识别"])


# ---------- 分析记录 ----------


@router.get("/records")
async def list_records(
    source: str = "",
    keyword: str = "",
    account_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("image:record.read.all")),
):
    return ok(
        await repository.list_analysis(
            account_id=account_id or None,
            source=source,
            keyword=keyword,
            page=page,
            page_size=page_size,
        )
    )


@router.get("/records/{image_id}")
async def record_detail(
    image_id: str,
    account: Account = Depends(require_permission("image:record.read.all")),
):
    row = await repository.get_analysis(image_id)
    if row is None:
        raise DomainError("IMAGE_RECORD_NOT_FOUND", "分析记录不存在", 404)
    return ok(row)


@router.put("/records/{image_id}")
async def update_record(
    image_id: str,
    payload: ImageAnalysisUpdateRequest,
    account: Account = Depends(require_permission("image:record.update")),
):
    from app.modules.vision.pipeline.validators import validate_output_payload


    if payload.trade_result is not None and validate_output_payload(payload.trade_result) is None:
        raise DomainError("VALIDATION_ERROR", "trade_result 不符合购物图像分析契约", 422)
    row = await repository.update_analysis(
        image_id, {"description": payload.description, "trade_result": payload.trade_result}
    )
    if row is None:
        raise DomainError("IMAGE_RECORD_NOT_FOUND", "分析记录不存在", 404)
    await audit(account.id, "admin", "image.record.update", "image_analysis", image_id, after={"fields": list(payload.model_fields_set)})
    return ok(row)


@router.delete("/records/{image_id}")
async def delete_record(
    image_id: str,
    account: Account = Depends(require_permission("image:record.delete")),
):
    result = await repository.delete_everywhere(image_id)
    await audit(account.id, "admin", "image.record.delete", "image_analysis", image_id, after=result)
    return ok(result)


@router.post("/records/{image_id}/replay")
async def replay_record(
    image_id: str,
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("image:record.update")),
):
    """按原图重跑（覆盖原行）：优先用上传落盘的图片，或调用方重新提供 image_urls/base64String。"""
    row = await repository.get_analysis(image_id)
    if row is None:
        raise DomainError("IMAGE_RECORD_NOT_FOUND", "分析记录不存在", 404)
    body = payload or {}
    files = body.get("files") or []
    urls = body.get("image_urls") or []
    b64s = body.get("base64String") or []
    if not files and not urls and not b64s:
        stored = await asyncio.to_thread(_read_stored_images, image_id, row.get("request_id"))
        if not stored:
            raise DomainError("IMAGE_RECORD_NOT_FOUND", "未找到该记录的原始图片，请重新上传", 404)
        files = stored
    result = await image_analysis.analyze_common(
        account=account,
        files=[(bytes(f), str(name)) for f, name in files] if files else None,
        image_urls=urls or None,
        base64_strings=b64s or None,
        message_id=f"replay_{image_id[:12]}",
        thread_id=row.get("thread_id"),
        source="admin",
    )
    await audit(account.id, "admin", "image.record.replay", "image_analysis", image_id)
    return ok(result)


def _read_stored_images(image_id: str, request_id: int | None) -> list[tuple[bytes, str]]:
    from app.modules.vision.chat_ocr import UPLOAD_DIR


    req_logs_dir = UPLOAD_DIR / "image_analysis"
    if not req_logs_dir.is_dir():
        return []
    matched: list[tuple[bytes, str]] = []
    for p in sorted(req_logs_dir.glob(f"{image_id}.*")):
        matched.append((p.read_bytes(), p.name))
    for p in sorted(req_logs_dir.glob(f"{image_id}_*.*")):
        matched.append((p.read_bytes(), p.name))
    return matched


# ---------- 审计日志 ----------


@router.get("/request-logs")
async def list_request_logs(
    message_id: str = "",
    account_id: str = "",
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("image:log.read")),
):
    return ok(await repository.list_logs("request", message_id=message_id, account_id=account_id, page=page, page_size=page_size))


@router.get("/request-logs/{log_id}")
async def request_log_detail(
    log_id: int,
    account: Account = Depends(require_permission("image:log.read")),
):
    row = await repository.get_log("request", log_id)
    if row is None:
        raise DomainError("IMAGE_RECORD_NOT_FOUND", "请求日志不存在", 404)
    return ok(row)


@router.get("/response-logs")
async def list_response_logs(
    request_id: int | None = None,
    is_success: bool | None = None,
    page: int = 1,
    page_size: int = 20,
    account: Account = Depends(require_permission("image:log.read")),
):
    return ok(await repository.list_logs("response", request_id=request_id, is_success=is_success, page=page, page_size=page_size))


@router.get("/response-logs/{log_id}")
async def response_log_detail(
    log_id: int,
    account: Account = Depends(require_permission("image:log.read")),
):
    row = await repository.get_log("response", log_id)
    if row is None:
        raise DomainError("IMAGE_RECORD_NOT_FOUND", "响应日志不存在", 404)
    return ok(row)


# ---------- A15~A24 运行监控与治理 ----------


@router.get("/monitor/overview")
async def monitor_overview(account: Account = Depends(require_permission("image:monitor.read"))):
    reg = monitor.metrics.registry
    total_ok = reg.counter_value(monitor.REQUESTS_TOTAL, {"result": "ok"})
    total_err = reg.counter_value(monitor.REQUESTS_TOTAL, {"result": "error"})
    total_trunc = reg.counter_value(monitor.REQUESTS_TOTAL, {"result": "truncated"})
    total = total_ok + total_err + total_trunc
    return ok(
        {
            "requests_total": total,
            "success_rate": round((total_ok + total_trunc) / total, 4) if total else None,
            "truncated_total": total_trunc,
            "content_key_hit": reg.counter_value(monitor.CONTENT_KEY_HIT, {"kind": "single"}) + reg.counter_value(monitor.CONTENT_KEY_HIT, {"kind": "multi"}),
            "stages": monitor.timings.snapshot(),
            "switches": monitor.switches.snapshot(),
        }
    )


@router.get("/monitor/load")
async def monitor_load(account: Account = Depends(require_permission("image:monitor.read"))):
    return ok({"bulkheads": preprocess.bulkhead_stats()})


@router.get("/monitor/timings")
async def monitor_timings(account: Account = Depends(require_permission("image:monitor.read"))):
    return ok(monitor.timings.snapshot())


@router.get("/monitor/errors")
async def monitor_errors(
    stage: str = "",
    limit: int = Query(default=50, le=200),
    account: Account = Depends(require_permission("image:monitor.read")),
):
    return ok(monitor.error_store.list_errors(stage=stage, limit=limit))


@router.get("/monitor/errors/timeline")
async def monitor_errors_timeline(account: Account = Depends(require_permission("image:monitor.read"))):
    return ok(monitor.error_store.timeline())


@router.get("/monitor/probes")
async def list_probes(account: Account = Depends(require_permission("image:monitor.read"))):
    return ok(
        [
            {"name": "http_client", "type": "local"},
            {"name": "image_decode", "type": "local"},
            {"name": "mime_detect", "type": "local"},
            {"name": "pdf_parse", "type": "local"},
            {"name": "workflow_graph", "type": "local"},
            {"name": "mysql", "type": "external"},
            {"name": "redis", "type": "external"},
        ]
    )


@router.post("/monitor/probes/run")
async def run_probes(account: Account = Depends(require_permission("image:monitor.operate"))):
    return ok(await image_analysis.run_probes())


@router.post("/monitor/simulate")
async def simulate_request(
    payload: SimulateRequest,
    account: Account = Depends(require_permission("image:monitor.operate")),
):
    return ok(await image_analysis.simulate(payload.model_dump(), account))


@router.post("/monitor/switches")
async def update_switches(
    payload: SwitchesRequest,
    account: Account = Depends(require_permission("image:monitor.operate")),
):
    values = {k: v for k, v in payload.model_dump().items() if v is not None}
    snapshot = monitor.switches.update(values)
    await audit(account.id, "admin", "image.monitor.switches", "image_monitor", "switches", after=snapshot)
    return ok(snapshot)


@router.post("/cache/purge")
async def purge_cache(
    payload: dict[str, Any] | None = None,
    account: Account = Depends(require_permission("image:config.write")),
):
    prefix = str((payload or {}).get("image_id_prefix", ""))
    if len(prefix) < 4:
        raise DomainError("VALIDATION_ERROR", "前缀至少 4 个字符，防止误清全库", 422)
    deleted = await cache.purge_prefix(prefix)
    await audit(account.id, "admin", "image.cache.purge", "image_cache", prefix, after={"deleted": deleted})
    return ok({"prefix": prefix, "deleted": deleted})


@router.post("/annotations")
async def save_annotation(
    payload: dict[str, Any],
    account: Account = Depends(require_permission("image:config.write")),
):
    """人工标注回流（W4-4）：修正字段关联内容键，供导出评测样本。"""
    image_id = str((payload or {}).get("image_id") or "").strip()
    corrections = (payload or {}).get("corrections")
    if not image_id or not isinstance(corrections, dict) or not corrections:
        raise DomainError("VALIDATION_ERROR", "image_id 与 corrections（非空对象）必填", 422)
    doc = await repository.save_annotation(image_id, corrections, account.id)
    await audit(account.id, "admin", "image.annotation.save", "vision_annotation", doc["annotation_id"], after={"image_id": image_id, "fields": sorted(corrections)})
    return ok(doc)


@router.get("/annotations/export")
async def export_annotations(
    limit: int = 500,
    account: Account = Depends(require_permission("image:config.write")),
):
    """导出标注为 JSONL（W4-4）：评测采样输入，与 W5 eval case schema 对齐。"""
    import json as _json

    from fastapi.responses import PlainTextResponse

    rows = await repository.export_annotations(limit=limit)
    body = "\n".join(_json.dumps(row, ensure_ascii=False, default=str) for row in rows)
    return PlainTextResponse(body + ("\n" if body else ""), media_type="application/x-ndjson")


@router.get("/annotations")
async def list_annotations(limit: int = 50, account: Account = Depends(require_permission("image:config.write"))):
    """标注列表（W4-6）：供「转评测采样」操作。"""
    from app.shared.mongo import collection

    limit = max(1, min(200, limit))
    cursor = collection("vision_annotations").find({}, {"_id": 0}).sort("created_at", -1).limit(limit)
    rows = [dict(doc) async for doc in cursor]
    return ok({"items": rows, "total": len(rows)})


@router.post("/annotations/{annotation_id}/to-eval")
async def annotation_to_eval(annotation_id: str, account: Account = Depends(require_permission("image:config.write"))):
    """W4-6：标注转评测采样——修正字段生成 rubric/关键词，入待复核队列。"""
    from app.modules.vision.annotation_eval import convert_annotation_to_sample

    case = await convert_annotation_to_sample(annotation_id, account.id)
    await audit(account.id, "admin", "image.annotation.to_eval", "eval_case", case["id"], after={"annotation_id": annotation_id})
    return ok(case)


@router.get("/quality")
async def image_quality(days: int = 30, account: Account = Depends(require_permission("image:read"))):
    """解析质量看板（W4-5）：低置信率 / 字段缺失率 / 按场景切片。"""
    from app.modules.vision.quality import build_quality

    return ok(await build_quality(days))
