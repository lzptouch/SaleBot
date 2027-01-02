"""图像识别域服务（复制并适配自 imageIdentify `image_workflow_service.py` + `_common.py`）。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

from app.bootstrap.models import Account
from app.modules.vision.pipeline import monitor, preprocess, repository
from app.modules.vision.pipeline.agents.extractor import extract_agent
from app.modules.vision.pipeline.content_key import build_image_id, is_multi_image_id
from app.modules.vision.pipeline.gate import should_persist_request_result
from app.modules.vision.pipeline.graph import get_compiled_graph
from app.modules.vision.pipeline.preprocess import (
    admission_bulkhead,
    pdf_bytes_to_data_urls,
    workflow_bulkhead,
)
from app.modules.vision.pipeline.singleflight import run_singleflight
from app.modules.vision.pipeline.state import ImageProcessState
from app.modules.vision.pipeline.validators import validate_output_payload
from app.schemas.image import ImageMeta, PerImageResult
from app.shared import deferred, metrics
from app.shared.bulkhead import BulkheadRejected
from app.shared.config import settings
from app.shared.context import trace_id_var
from app.shared.db import utcnow
from app.shared.deadline import current_deadline, remaining_budget, start_request, wait_budget
from app.shared.errors import DomainError
from app.shared.logger import get_logger
from app.shared.prompts import load_image_prompt
from app.shared.redis_client import redis_client
from app.shared.ws import manager, ws_event

logger = get_logger(__name__)
CONTENT_KEY_HIT_SCORE = 1.0


def ensure_enabled() -> None:
    if not settings.image.enabled:
        raise DomainError("IMAGE_DISABLED", "图像识别能力已关闭", 503)


def _to_camel_meta(meta: ImageMeta) -> dict[str, Any]:
    return {
        "width": meta.width,
        "height": meta.height,
        "format": meta.format,
        "file_size_bytes": meta.file_size_bytes,
    }


def _public_metadata(meta_list: list[ImageMeta]) -> list[dict[str, Any]]:
    return [
        {
            "width": m.width,
            "height": m.height,
            "format": m.format,
            "file_size_bytes": m.file_size_bytes,
            "filename": m.filename,
        }
        for m in meta_list
    ]


def _check_persist_gate(
    results: list[PerImageResult],
    analysis_result: dict[str, Any] | None,
    image_id: str,
) -> tuple[bool, str]:
    """落库闸门：拒绝降级内容键与无有效分析结果的请求。"""
    if is_multi_image_id(image_id) is False and not image_id:
        return False, "degraded_key"
    if image_id.startswith("req-"):
        return False, "degraded_key"
    return should_persist_request_result(results, analysis_result)


def _extract_analysis_fields(results: list[PerImageResult]) -> dict[str, Any] | None:
    for r in results:
        if r.extraction or r.trade_result:
            return r.extraction or r.trade_result
    return None


async def _persist_request_result(
    *,
    image_id: str,
    request_id: int | None,
    account_id: str,
    thread_id: str | None,
    source: str,
    trace_id: str,
    description: str | None,
    trade_result: dict[str, Any] | None,
    model_name: str | None,
    matched: bool,
    duration_ms: int,
    error: str | None,
) -> bool:
    if not repository.settings_persistence():
        return False
    await repository.save_analysis(
        {
            "image_id": image_id,
            "account_id": account_id,
            "thread_id": thread_id,
            "request_id": request_id,
            "source": source,
            "description": description,
            "trade_result": trade_result,
            "model_name": model_name,
            "matched": matched,
            "duration_ms": duration_ms,
            "trace_id": trace_id,
            "error": error,
        }
    )
    return True


async def _run_graph(
    state: ImageProcessState,
    deadline_ts: float | None,
) -> dict[str, Any]:
    graph = get_compiled_graph()
    node_cap = settings.image.graph_timeout_sec
    raw = await asyncio.wait_for(graph.ainvoke(state), timeout=wait_budget(deadline_ts, node_cap))
    return raw if isinstance(raw, dict) else dict(raw)


async def _execute_pipeline(
    state: ImageProcessState,
    deadline_ts: float | None,
    *,
    dry_run: bool = False,
) -> dict[str, Any]:
    """工作流槽内执行：3 节点图（无分类） → 购物场景结构化分析 → 落库。"""
    t_start = time.monotonic()
    async with workflow_bulkhead.slot():
        metrics.set_gauge(monitor.INFLIGHT_GAUGE, workflow_bulkhead.in_flight, {"name": workflow_bulkhead.name})
        graph_out = await _run_graph(state, deadline_ts)
        matched = bool(graph_out.get("matched", False))
        results: list[PerImageResult] = graph_out.get("results") or []
        if not results:
            results = [
                PerImageResult(index=0, image_id=state.image_id, matched=matched, description=graph_out.get("description") or "")
            ]
        if len(state.data_urls) > 1:
            first = results[0]
            for idx in range(1, len(state.data_urls)):
                results.append(
                    PerImageResult(
                        index=idx, image_id=f"{state.image_id}_{idx}", matched=matched, description=first.description,
                    )
                )
        truncated = bool(graph_out.get("truncated", False))
        analysis_result = graph_out.get("trade_result")
        model_name = graph_out.get("model_name")
        extraction_meta: dict[str, Any] = {}

        if not matched and not state.skip_llm:
            if remaining_budget(deadline_ts) < settings.image.skip_extract_budget_sec:
                truncated = True
                logger.warning("[%s] 剩余预算不足 %ss，跳过购物字段分析", state.image_id, settings.image.skip_extract_budget_sec)
            else:
                try:
                    ext = await extract_agent.extract(
                        state.data_urls,
                        prefilled=state.form_fields,
                        deadline_ts=deadline_ts,
                        request_key=str(state.request_id or state.message_id or ""),
                    )
                    analysis_result = {k: v for k, v in ext.items() if k not in ("is_valid", "issues", "model_name", "elapsed_ms", "retry_count")}
                    model_name = ext.get("model_name")
                    extraction_meta = {
                        "model_name": model_name,
                        "elapsed_ms": ext.get("elapsed_ms"),
                        "retry_count": ext.get("retry_count", 0),
                    }
                    for r in results:
                        r.extraction = analysis_result
                        r.trade_result = analysis_result
                        r.description = analysis_result.get("description") or r.description
                except Exception as exc:  # noqa: BLE001
                    truncated = True
                    logger.error("[%s] 购物图像分析失败: %s", state.image_id, exc)
                    monitor.error_store.record(stage="extract", message=str(exc), level="ERROR")

        ok, reason = _check_persist_gate(results, analysis_result, state.image_id)
        if not dry_run and ok:
            desc = analysis_result.get("description") if isinstance(analysis_result, dict) else None
            try:
                await _persist_request_result(
                    image_id=state.image_id,
                    request_id=state.request_id,
                    account_id=state.account_id,
                    thread_id=state.thread_id,
                    source=state.source,
                    trace_id=state.trace_id,
                    description=desc or graph_out.get("description") or "",
                    trade_result=analysis_result,
                    model_name=model_name,
                    matched=matched,
                    duration_ms=int((time.monotonic() - t_start) * 1000),
                    error=None,
                )
            except Exception as exc:  # noqa: BLE001
                monitor.error_store.record(stage="persist", message=str(exc), level="ERROR")
                raise
        elif not dry_run:
            metrics.inc(monitor.GATE_BLOCK_TOTAL, {"reason": reason})
        return {
            "results": results,
            "analysis": analysis_result,
            "tradeInfo": analysis_result,
            "matchedScore": CONTENT_KEY_HIT_SCORE if matched else None,
            "matched": matched,
            "modelName": model_name,
            "description": analysis_result.get("description") if isinstance(analysis_result, dict) else graph_out.get("description"),
            "truncated": truncated,
            "extraction": extraction_meta,
        }


def _save_uploaded_images(request_image_id: str, files: list[tuple[bytes, str]] | None) -> None:
    """把上传原图落盘到 uploads/image_analysis/，供管理端缩略图预览与 replay 重跑。"""
    if not files or not repository.settings_persistence():
        return
    import asyncio as _aio

    async def _write() -> None:
        from pathlib import Path

        from app.modules.vision.chat_ocr import UPLOAD_DIR


        folder = UPLOAD_DIR / "image_analysis"
        folder.mkdir(parents=True, exist_ok=True)
        for idx, (data, filename) in enumerate(files):
            ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "png"
            suffix = f"_{idx}" if len(files) > 1 else ""
            path = Path(folder) / f"{request_image_id}{suffix}.{ext}"
            if not path.exists():
                await _aio.to_thread(path.write_bytes, data)

    try:
        _schedule(_write())
    except Exception as exc:  # noqa: BLE001 - 落盘失败不阻断分析
        logger.debug("原图落盘调度失败: %s", exc)


def _schedule(coro: Any) -> None:
    deferred.schedule(coro)


async def analyze_common(
    *,
    account: Account | None,
    files: list[tuple[bytes, str]] | None = None,
    image_urls: list[str] | None = None,
    base64_strings: list[str] | None = None,
    message_id: str | None = None,
    thread_id: str | None = None,
    prefilled: dict[str, Any] | None = None,
    source: str = "user",
    call_llm: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """分析主入口：准入 → 解码/拆页 → 内容键 → 请求日志 → 单飞工作流 → 提取 → 落库 → 后置审计。"""
    ensure_enabled()
    start_request()
    deadline_ts = current_deadline()
    trace_id = trace_id_var.get() or ""
    account_id = account.id if account else "system"
    t0 = time.monotonic()

    try:
        async with admission_bulkhead.slot():
            metrics.set_gauge(monitor.INFLIGHT_GAUGE, admission_bulkhead.in_flight, {"name": admission_bulkhead.name})
            if not dry_run and account is not None and settings.image.daily_quota_per_account > 0:
                if await repository.count_today(account_id) >= settings.image.daily_quota_per_account:
                    raise DomainError("IMAGE_QUOTA_EXCEEDED", "当日图像分析额度已用完", 429)

            # 1) 入参归并：文件 / base64 / URL（含 PDF 拆页）
            data_urls: list[str] = []
            meta_list: list[ImageMeta] = []
            for raw_bytes, filename in files or []:
                urls, metas = await preprocess.to_data_urls(raw_bytes, filename)
                data_urls.extend(urls)
                meta_list.extend(ImageMeta(**m) for m in metas)
            for b64 in base64_strings or []:
                import base64

                raw_bytes = base64.b64decode(b64.split(",", 1)[-1])
                urls, metas = await preprocess.to_data_urls(raw_bytes, "base64.png")
                data_urls.extend(urls)
                meta_list.extend(ImageMeta(**m) for m in metas)
            for url in image_urls or []:
                raw_bytes = await preprocess.download_url(url)
                urls, metas = await preprocess.to_data_urls(raw_bytes, url.rsplit("/", 1)[-1])
                data_urls.extend(urls)
                meta_list.extend(ImageMeta(**m) for m in metas)

            if not data_urls:
                raise DomainError("IMAGE_INPUT_EMPTY", "至少提供一张图片或 PDF", 422)
            max_imgs = settings.image.max_images_per_request
            if max_imgs > 0 and len(data_urls) > max_imgs:
                raise DomainError("IMAGE_INPUT_EMPTY", f"单次最多 {max_imgs} 张（含 PDF 拆页）", 422)

            # 2) 内容键（单图 md5 / 多图 m_{N}_{avg32}）
            image_md5s = [m.md5 for m in meta_list]
            request_image_id, _, is_multi = build_image_id(image_md5s, request_id=None)
            if not dry_run:
                _save_uploaded_images(request_image_id, files)

            # 3) 多图入口级整批命中快查
            historical: dict[str, Any] | None = None
            if is_multi and settings.image.persistence_enabled and not dry_run:
                historical = await repository.get_analysis(request_image_id)

            # 4) 请求日志同步写（Fail-Hard 端）
            request_id = 0
            if not dry_run and repository.settings_persistence():
                request_id = await repository.insert_request_log(
                    {
                        "account_id": account_id,
                        "trace_id": trace_id,
                        "message_id": message_id,
                        "filename": [m.filename for m in meta_list],
                        "image_count": len(data_urls),
                        "image_metadata": _public_metadata(meta_list),
                        "transaction_type": (prefilled or {}).get("transactionType"),
                        "share_price": (prefilled or {}).get("sharePrice"),
                        "share": (prefilled or {}).get("share"),
                        "amount": (prefilled or {}).get("amount"),
                        "currency": (prefilled or {}).get("currency"),
                        "cycle": (prefilled or {}).get("cycle") if isinstance((prefilled or {}).get("cycle"), dict) else None,
                        "description": (prefilled or {}).get("description"),
                        "created_at": utcnow(),
                    }
                )

            state = ImageProcessState(
                request_id=request_id or None,
                account_id=account_id,
                thread_id=thread_id,
                source=source,
                trace_id=trace_id,
                message_id=message_id,
                form_fields=prefilled or {},
                data_urls=data_urls,
                meta_list=meta_list,
                image_count=len(data_urls),
                image_id=request_image_id,
                current_index=0,
                meta=meta_list[0],
                md5=meta_list[0].md5,
                request_historical=historical,
                skip_llm=not call_llm,
            )

            # 5) 单飞执行（dry_run 旁路）
            single_key = "" if dry_run else request_image_id
            out, reused = await run_singleflight(
                single_key,
                lambda: _execute_pipeline(state, deadline_ts, dry_run=dry_run),
                bypass=dry_run,
            )
            if single_key:
                metrics.inc(monitor.SINGLEFLIGHT_TOTAL, {"role": "follower" if reused else "leader"})
            if not out.get("matched"):
                metrics.inc(monitor.CONTENT_KEY_MISS, {"kind": "multi" if is_multi else "single"})

            payload = respond_for_analysis(out, message_id=message_id, meta_list=meta_list, request_id=request_id)
            latency_ms = int((time.monotonic() - t0) * 1000)
            if not dry_run:
                _schedule_response_log(request_id, trace_id, latency_ms, payload, meta_list)
            _notify_user(account_id, "image.analysis.completed", {"image_id": request_image_id, "message_id": message_id, "analysis": payload.get("analysis"), "truncated": payload["truncated"]})
            return payload
    except BulkheadRejected as exc:
        metrics.inc(monitor.REJECTED_TOTAL, {"name": "image_admission"})
        metrics.inc(monitor.REQUESTS_TOTAL, {"result": "error"})
        monitor.error_store.record(stage="admission", message=str(exc), level="WARNING", trace_id=trace_id)
        raise DomainError("IMAGE_ADMISSION_TIMEOUT", "图像分析请求排队超时", 429) from exc
    except DomainError as exc:
        metrics.inc(monitor.REQUESTS_TOTAL, {"result": "error"})
        _notify_user(account_id, "image.analysis.failed", {"message_id": message_id, "error": exc.message})
        raise
    except Exception as exc:  # noqa: BLE001
        metrics.inc(monitor.REQUESTS_TOTAL, {"result": "error"})
        monitor.error_store.record(stage="workflow", message=str(exc), level="ERROR", trace_id=trace_id)
        _notify_user(account_id, "image.analysis.failed", {"message_id": message_id, "error": str(exc)[:200]})
        raise
    finally:
        metrics.set_gauge(monitor.INFLIGHT_GAUGE, admission_bulkhead.in_flight, {"name": admission_bulkhead.name})


def respond_for_analysis(
    out: dict[str, Any],
    *,
    message_id: str | None,
    meta_list: list[ImageMeta],
    request_id: int | None = None,
) -> dict[str, Any]:
    results: list[PerImageResult] = out["results"]
    analysis = out.get("analysis") or out.get("tradeInfo") or _extract_analysis_fields(results)
    analysis = validate_output_payload(analysis, [r.public_dict() for r in results])
    payload = {
        "messageId": message_id or (str(request_id) if request_id else None),
        "results": [r.public_dict() for r in results],
        "analysis": analysis,
        "imageCount": len(results),
        "imageMetadata": [_to_camel_meta(m) for m in meta_list],
        "matchedScore": out.get("matchedScore"),
        "sceneType": (analysis or {}).get("scene_type"),
        "summary": (analysis or {}).get("description"),
        "multiImageScene": "single_image" if len(results) == 1 else "batch",
        "truncated": bool(out.get("truncated", False)),
        "modelName": out.get("modelName"),
        "extraction": out.get("extraction") or {},
    }
    # W4-1/W4-2 结果级置信度：最低分图代表整次结果；低于阈值打「待确认」标记
    confidences = [r.confidence for r in results if r.confidence is not None]
    low_fields = sorted({field for r in results for field in r.low_confidence_fields})
    payload["confidence"] = min(confidences) if confidences else None
    payload["lowConfidenceFields"] = low_fields
    payload["needsReview"] = bool(
        payload["confidence"] is not None and payload["confidence"] < settings.image.confidence_threshold
    ) or bool(low_fields)
    metrics.inc(monitor.REQUESTS_TOTAL, {"result": "truncated" if payload["truncated"] else "ok"})
    if payload["truncated"]:
        metrics.inc(monitor.TRUNCATED_TOTAL)
    return payload


def _schedule_response_log(
    request_id: int | None,
    trace_id: str,
    latency_ms: int,
    payload: dict[str, Any],
    meta_list: list[ImageMeta],
) -> None:
    if not repository.settings_persistence():
        return
    info = payload.get("analysis") or {}
    error_detail = "; ".join(r.error for r in payload["results"] if r.get("error")) or None
    deferred.schedule(
        repository.insert_response_log(
            {
                "request_id": request_id,
                "trace_id": trace_id,
                "transaction_type": info.get("scene_type"),
                "target": info.get("product_name") or info.get("order_no"),
                "amount": info.get("amount"),
                "currency": info.get("currency"),
                "description": info.get("description"),
                "error_detail": error_detail,
                "is_success": error_detail is None,
                "image_count": payload["imageCount"],
                "image_metadata": _public_metadata(meta_list),
                "latency_ms": latency_ms,
                "created_at": utcnow(),
            }
        )
    )


def _notify_user(account_id: str, event_type: str, data: dict[str, Any]) -> None:
    try:
        deferred.schedule(manager.send_account(account_id, ws_event(event_type, "image", data)))
    except Exception as exc:  # noqa: BLE001 - 无事件循环（如单测）时留痕
        logger.debug("WS 通知调度失败: %s", exc)


# ================= 探针 / 模拟 =================


async def run_probes() -> list[dict[str, Any]]:
    import io

    from PIL import Image

    from app.modules.vision.pipeline.graph import get_compiled_graph
    from app.shared.db import engine
    


    results: list[dict[str, Any]] = []

    async def _check(name: str, kind: str, fn) -> None:
        start = time.perf_counter()
        try:
            await asyncio.wait_for(fn(), timeout=settings.image.monitor_probe_timeout_sec)
            results.append({"name": name, "type": kind, "ok": True, "latency_ms": round((time.perf_counter() - start) * 1000, 1)})
        except Exception as exc:  # noqa: BLE001
            results.append({"name": name, "type": kind, "ok": False, "error": str(exc)[:200], "latency_ms": round((time.perf_counter() - start) * 1000, 1)})

    async def _http() -> None:
        import httpx

        async with httpx.AsyncClient(timeout=3) as c:
            if not c.is_closed:
                return

    async def _decode() -> None:
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (255, 0, 0)).save(buf, format="PNG")
        Image.open(io.BytesIO(buf.getvalue())).verify()

    async def _mime() -> None:
        assert preprocess.detect_mime(b"\x89PNG\r\n\x1a\nxxxx") == "image/png"

    async def _pdf() -> None:
        if preprocess.pymupdf is not None:
            doc = preprocess.pymupdf.open()
            doc.new_page()
            urls = pdf_bytes_to_data_urls(doc.tobytes())
            assert len(urls) == 1

    async def _graph() -> None:
        nodes = set(get_compiled_graph().get_graph().nodes.keys()) - {"__start__", "__end__"}
        assert nodes == {"preprocess", "content_key", "aggregate"}, nodes

    async def _mysql() -> None:
        from sqlalchemy import text

        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def _redis() -> None:
        await redis_client.ping()

    await asyncio.gather(
        _check("http_client", "local", _http),
        _check("image_decode", "local", _decode),
        _check("mime_detect", "local", _mime),
        _check("pdf_parse", "local", _pdf),
        _check("workflow_graph", "local", _graph),
        _check("mysql", "external", _mysql),
        _check("redis", "external", _redis),
    )
    return results


async def simulate(body: dict[str, Any], account: Account) -> dict[str, Any]:
    if not settings.image.simulate_enabled:
        raise DomainError("FORBIDDEN", "模拟请求已关闭", 403)
    urls = body.get("image_urls") or []
    b64s = body.get("base64String") or []
    if len(urls) + len(b64s) > settings.image.simulate_max_images:
        raise DomainError("IMAGE_INPUT_EMPTY", f"模拟请求最多 {settings.image.simulate_max_images} 张图", 422)
    if not urls and not b64s:
        # 无输入时用 32x32 测试图
        import base64
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (64, 64), (200, 200, 200)).save(buf, format="PNG")
        b64s = [base64.b64encode(buf.getvalue()).decode()]
    persist = bool(body.get("persist", False)) and settings.image.simulate_allow_persist
    return await analyze_common(
        account=account,
        image_urls=urls,
        base64_strings=b64s,
        message_id=f"sim_{int(time.time())}",
        source="simulate",
        call_llm=bool(body.get("call_llm", False)),
        dry_run=not persist,
    )


async def startup_check() -> None:
    """启动自检：购物场景提示词可读 + 视觉 provider 配置检查。"""
    load_image_prompt(settings.image.prompt_extractor)
    from app.shared.llm import get_gateway

    gateway = get_gateway()
    for scene in ("image_extract", "vision_ocr"):
        candidates = gateway._ordered(scene)
        if not candidates:
            logger.warning("[Image] 没有匹配 scene=%s 的视觉 provider，图像分析将返回 503 IMAGE_MODEL_UNAVAILABLE", scene)


async def purge_account_data(account_id: str) -> dict[str, Any]:
    """隐私擦除处理器：清理图像域分析表、原图文件、缓存键与关联的 LLM 用量记录。"""
    from sqlalchemy import or_, select

    from app.modules.vision.chat_ocr import UPLOAD_DIR
    from app.modules.vision.models import (
        ImageAnalysis,
        ImageRequestLog,
        ImageResponseLog,
    )
    from app.shared.db import SessionLocal
    from app.shared.mongo import collection
    from app.shared.security import redis_client


    async with SessionLocal() as db:
        image_rows = (await db.execute(select(ImageAnalysis).where(ImageAnalysis.account_id == account_id))).scalars().all()
        image_ids = [row.image_id for row in image_rows]
        trace_ids = {row.trace_id for row in image_rows if row.trace_id}
        request_ids = [row.id for row in (await db.execute(select(ImageRequestLog).where(ImageRequestLog.account_id == account_id))).scalars().all()]
        await db.execute(ImageAnalysis.__table__.delete().where(ImageAnalysis.account_id == account_id))
        await db.execute(ImageRequestLog.__table__.delete().where(ImageRequestLog.account_id == account_id))
        if request_ids or trace_ids:
            resp_filters = []
            if request_ids:
                resp_filters.append(ImageResponseLog.request_id.in_(request_ids))
            if trace_ids:
                resp_filters.append(ImageResponseLog.trace_id.in_(trace_ids))
            await db.execute(ImageResponseLog.__table__.delete().where(or_(*resp_filters)))
        await db.commit()

    root = UPLOAD_DIR.resolve()
    analysis_dir = (root / "image_analysis").resolve()
    files_deleted = files_failed = 0
    for image_id in image_ids:
        if analysis_dir.is_dir() and image_id and "/" not in image_id and "\\" not in image_id:
            for target in (p.resolve() for p in analysis_dir.glob(f"{image_id}*")):
                try:
                    if target.is_relative_to(root) and target.is_file():
                        target.unlink()
                        files_deleted += 1
                except OSError:
                    files_failed += 1

    redis_deleted = 0
    for image_id in image_ids:
        for prefix in (settings.image.cache_key_prefix, settings.image.fail_key_prefix):
            async for key in redis_client.scan_iter(match=f"{prefix}{image_id}", count=200):
                redis_deleted += int(await redis_client.delete(key) or 0)

    usage_deleted = 0
    if trace_ids:
        usage_res = await collection("llm_usage").delete_many({"trace_id": {"$in": list(trace_ids)}})
        usage_deleted = usage_res.deleted_count

    annotation_deleted = 0
    eval_case_deleted = 0
    if image_ids:
        annotations = await collection("vision_annotations").find(
            {"image_id": {"$in": image_ids}}, {"annotation_id": 1, "_id": 0}
        ).to_list(length=None)
        annotation_ids = [str(item.get("annotation_id") or "") for item in annotations if item.get("annotation_id")]
        eval_case_ids = [f"vision_ann_{ann_id.removeprefix('ann-')}" for ann_id in annotation_ids]
        if annotation_ids:
            annotation_deleted = (
                await collection("vision_annotations").delete_many({"annotation_id": {"$in": annotation_ids}})
            ).deleted_count
            eval_filters: list[dict[str, Any]] = [{"annotation_id": {"$in": annotation_ids}}]
            if eval_case_ids:
                eval_filters.append({"id": {"$in": eval_case_ids}})
            eval_case_deleted = (
                await collection("eval_cases").delete_many({"$or": eval_filters})
            ).deleted_count

    return {
        "image_records": len(image_ids),
        "image_files": {"deleted": files_deleted, "failed": files_failed},
        "redis_keys": redis_deleted,
        "llm_usage": usage_deleted,
        "image_annotations": annotation_deleted,
        "eval_cases": eval_case_deleted,
    }
