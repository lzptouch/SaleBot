from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import func, select

from app.bootstrap.models import (
    Account,
    HandoffTask,
    OfflineMessage,
    Permission,
    Role,
    RolePermission,
    ServiceSession,
)
from app.modules.sales import service as sales
from app.modules.service import service
from app.platform import memory
from app.platform.agent import prompt_registry
from app.platform.audit.service import audit
from app.platform.identity import service as identity
from app.platform.identity.auth import require_permission
from app.platform.operations import service as operations
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok
from app.shared.llm import LLMError, get_gateway
from app.shared.mongo import collection
from app.shared.rag import (
    ExternalRagConfigError,
    ExternalRagError,
    RagFeatureUnsupported,
    get_document,
    get_document_content,
    get_ingest_task,
    graph_build,
    graph_build_status,
    graph_stats,
    image_search,
    rag_service,
    reparse_document,
    retry_ingest_task,
)
from app.shared.ws import manager

router = APIRouter(prefix="/api/v1/admin", tags=["管理员端-平台"])




def _rag_error(exc: Exception) -> DomainError:
    if isinstance(exc, RagFeatureUnsupported):
        return DomainError("RAG_FEATURE_UNSUPPORTED", str(exc), 501)
    if isinstance(exc, ExternalRagConfigError):
        return DomainError("RAG_UNAVAILABLE", str(exc), 503)
    if "not found" in str(exc).lower() or "404" in str(exc):
        return DomainError("RAG_NOT_FOUND", str(exc), 404)
    return DomainError("RAG_UNAVAILABLE", str(exc) or "外部知识库服务不可用", 502)


@router.get("/accounts")
async def accounts(role: str = "", status: int | None = None, q: str = "", page: int = 1, account: Account = Depends(require_permission("account:manage"))):
    return ok(await identity.list_accounts(role, status, q, page))


@router.post("/accounts")
async def create_account(payload: dict[str, Any], account: Account = Depends(require_permission("account:manage"))):
    created = await identity.create_account(payload, account)
    await audit(account.id, "admin", "account.create", "account", created.id, after={"username": created.username, "roles": created.roles})
    return ok(service.model_dict(created))


@router.get("/accounts/{account_id}")
async def account_detail(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    async with SessionLocal() as db:
        target = await db.get(Account, account_id)
        if not target:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
    return ok(await operations.customer_detail(account_id, reveal_contact=False))


@router.post("/customers/{account_id}/reveal-contact")
async def reveal_contact(account_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("account:manage"))):
    reason = payload.get("reason", "").strip()
    if not reason:
        raise DomainError("VALIDATION_ERROR", "解密必须填写原因", 422)
    detail = await operations.customer_detail(account_id, reveal_contact=True)
    await audit(account.id, "admin", "customer.reveal_contact", "account", account_id, after={"reason": reason})
    return ok(detail["account"])


@router.post("/customers/{account_id}/blacklist")
async def blacklist_customer(account_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("account:manage"))):
    return ok(await operations.set_blacklist(account_id, account, payload.get("reason", ""), payload.get("until", "")))


@router.post("/customers/{account_id}/unblacklist")
async def unblacklist_customer(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    return ok(await operations.clear_blacklist(account_id, account))


@router.patch("/accounts/{account_id}")
async def update_account(account_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("account:manage"))):
    updated = await identity.update_account(account_id, payload)
    await audit(account.id, "admin", "account.update", "account", account_id, after=payload)
    return ok(service.model_dict(updated))


@router.delete("/accounts/{account_id}")
async def delete_account(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    return ok(await identity.update_account(account_id, {"status": 0}))


@router.post("/accounts/{account_id}/enable")
async def enable_account(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    return ok(service.model_dict(await identity.update_account(account_id, {"status": 1})))


@router.post("/accounts/{account_id}/disable")
async def disable_account(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    updated = await identity.update_account(account_id, {"status": 0})
    await audit(account.id, "admin", "account.disable", "account", account_id)
    return ok(service.model_dict(updated))


@router.post("/accounts/{account_id}/reset-password")
async def reset_password(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    temp = await identity.reset_password(account_id)
    await audit(account.id, "admin", "account.reset_password", "account", account_id)
    return ok({"temporary_password": temp, "must_change_password": True})


@router.post("/accounts/{account_id}/logout-all")
async def logout_all(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    from app.platform.identity.auth import revoke_account_sessions

    return ok({"revoked": await revoke_account_sessions(account_id)})


@router.post("/accounts/{account_id}/approve-mfa-enrollment")
async def approve_mfa_enrollment(account_id: str, account: Account = Depends(require_permission("account:manage"))):
    from app.shared.security import redis_client

    await redis_client.set(f"mfa:enroll_approved:{account_id}", account.id, ex=600)
    await audit(account.id, "admin", "account.mfa_enrollment.approve", "account", account_id)
    return ok({"account_id": account_id, "mfa_enrollment_approved": True, "expires_in": 600})


@router.get("/roles")
async def roles(account: Account = Depends(require_permission("role:manage"))):
    async with SessionLocal() as db:
        items = (await db.execute(select(Role))).scalars().all()
        output = []
        for role in items:
            permission_ids = (await db.execute(select(RolePermission.permission_id).where(RolePermission.role_id == role.id))).scalars().all()
            codes = (await db.execute(select(Permission.code).where(Permission.id.in_(permission_ids)))).scalars().all() if permission_ids else []
            output.append({**service.model_dict(role), "permissions": codes})
        return ok(output)


@router.post("/roles")
async def create_role(payload: dict[str, Any], account: Account = Depends(require_permission("role:manage"))):
    async with SessionLocal() as db:
        role = Role(code=payload["code"], name=payload.get("name", payload["code"]), description=payload.get("description", ""), is_builtin=False)
        db.add(role)
        await db.commit()
        await db.refresh(role)
        return ok(service.model_dict(role))


@router.get("/permissions")
async def permissions(account: Account = Depends(require_permission("role:manage"))):
    async with SessionLocal() as db:
        return ok([service.model_dict(x) for x in (await db.execute(select(Permission))).scalars().all()])


@router.put("/roles/{role_code}/permissions")
async def update_role_permissions(role_code: str, payload: dict[str, Any], account: Account = Depends(require_permission("role:manage"))):
    codes = payload.get("permissions", [])
    async with SessionLocal() as db:
        role = await db.scalar(select(Role).where(Role.code == role_code))
        if not role:
            raise DomainError("ROLE_NOT_FOUND", "角色不存在", 404)
        await db.execute(RolePermission.__table__.delete().where(RolePermission.role_id == role.id))
        for code in codes:
            permission = await db.scalar(select(Permission).where(Permission.code == code))
            if permission:
                db.add(RolePermission(role_id=role.id, permission_id=permission.id))
        await db.commit()
    from app.platform.identity.auth import invalidate_rbac_cache

    invalidate_rbac_cache()
    await audit(account.id, "admin", "role.permissions.update", "role", role_code, after={"permissions": codes})
    return ok({"code": role_code, "permissions": codes})


@router.get("/conversations")
async def conversations(domain: str = "", account: Account = Depends(require_permission("monitor:read"))):
    sales_items = await sales.list_threads()
    async with SessionLocal() as db:
        service_items = [service.model_dict(x) for x in (await db.execute(select(ServiceSession).order_by(ServiceSession.last_active.desc()).limit(100))).scalars().all()]
    items = []
    if domain in {"", "sales"}:
        items.extend([{"domain": "sales", **x} for x in sales_items])
    if domain in {"", "service"}:
        items.extend([{"domain": "service", **x} for x in service_items])
    return ok(items)


@router.get("/notices")
async def notices(account: Account = Depends(require_permission("notice:manage"))):
    return ok(await operations.list_notices(all_notices=True))


@router.post("/notices")
async def publish_notice(payload: dict[str, Any], account: Account = Depends(require_permission("notice:manage"))):
    return ok(await operations.publish_notice(account, payload))


@router.post("/notices/{notice_id}/revoke")
async def revoke_notice(notice_id: str, account: Account = Depends(require_permission("notice:manage"))):
    return ok(await operations.revoke_notice(account, notice_id))


@router.get("/knowledge/documents")
async def knowledge_documents(account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await rag_service.list_documents())
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/documents")
async def knowledge_upload(payload: dict[str, Any], account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await rag_service.upload_text(payload.get("title", ""), payload.get("content", "")))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/files")
async def knowledge_upload_file(file: UploadFile = File(...), account: Account = Depends(require_permission("rag:manage"))):
    filename = (file.filename or "").strip()
    if not filename:
        raise DomainError("VALIDATION_ERROR", "缺少文件名", 400)
    data = await file.read(50 * 1024 * 1024 + 1)
    if len(data) > 50 * 1024 * 1024:
        raise DomainError("VALIDATION_ERROR", "文件不能超过 50MB", 413)
    try:
        result = await rag_service.upload_document(filename, data, file.content_type or "application/octet-stream")
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc
    await audit(account.id, "admin", "knowledge.upload", "knowledge_file", filename)
    return ok(result)


@router.get("/knowledge/files/{doc_id}")
async def knowledge_file_detail(doc_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await get_document(doc_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.get("/knowledge/files/{doc_id}/content")
async def knowledge_file_content(doc_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await get_document_content(doc_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/files/{doc_id}/reparse")
async def knowledge_file_reparse(doc_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await reparse_document(doc_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.get("/knowledge/ingest/tasks/{task_id}")
async def knowledge_ingest_task(task_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await get_ingest_task(task_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/ingest/tasks/{task_id}/retry")
async def knowledge_ingest_retry(task_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await retry_ingest_task(task_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/graph/build")
async def knowledge_graph_build(account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await graph_build())
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.get("/knowledge/graph/build/{task_id}")
async def knowledge_graph_build_task(task_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await graph_build_status(task_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.get("/knowledge/graph/stats")
async def knowledge_graph_stats(account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await graph_stats())
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/images/search")
async def knowledge_image_search(payload: dict[str, Any], account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await image_search(str(payload.get("query", "")), int(payload.get("top_k", 5))))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.delete("/knowledge/documents/{doc_id}")
async def knowledge_delete(doc_id: str, account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await rag_service.delete_document(doc_id))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.get("/knowledge/health")
async def knowledge_health(account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await rag_service.health())
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.post("/knowledge/search")
async def knowledge_search(payload: dict[str, Any], account: Account = Depends(require_permission("rag:manage"))):
    try:
        return ok(await rag_service.search(payload.get("query", ""), payload.get("top_k", 5)))
    except ExternalRagError as exc:
        raise _rag_error(exc) from exc


@router.get("/audit/logs")
async def audit_logs(action: str = "", actor_id: str = "", account: Account = Depends(require_permission("audit:read"))):
    return ok(await operations.audit_logs(action, actor_id))


@router.get("/audit/stats")
async def audit_stats(account: Account = Depends(require_permission("audit:read"))):
    items = await operations.audit_logs(limit=1000)
    by_action: dict[str, int] = {}
    for item in items:
        by_action[item["action"]] = by_action.get(item["action"], 0) + 1
    return ok({"total": len(items), "by_action": by_action})


@router.get("/platform/prompts")
async def prompts(account: Account = Depends(require_permission("prompt:read"))):
    """全量提示词版本清单（W5-1）：注册表 + 磁盘扫描，含未版本化模板。"""
    return ok(prompt_registry.list_prompts())


@router.get("/privacy/export")
async def privacy_export(account_id: str = Query(...), account: Account = Depends(require_permission("privacy:manage"))):
    return ok(await operations.privacy_export(account_id, actor=account))


@router.post("/privacy/erase")
async def privacy_erase(payload: dict[str, Any], account: Account = Depends(require_permission("privacy:manage"))):
    return ok(await operations.privacy_erase(payload.get("account_id", ""), payload.get("confirm_token", ""), account))


@router.get("/configs")
async def configs(account: Account = Depends(require_permission("config:manage"))):
    return ok(await operations.config_list())


@router.put("/configs/{key}")
async def config_set(key: str, payload: dict[str, Any], account: Account = Depends(require_permission("config:manage"))):
    return ok(await operations.config_set(key, str(payload.get("value", "")), account, payload.get("version")))


@router.get("/reports/period")
async def report_period(period: str = "day", account: Account = Depends(require_permission("report:read"))):
    return ok(await operations.report_period(period))


@router.get("/reports/funnel")
async def report_funnel(account: Account = Depends(require_permission("report:read"))):
    return ok(await operations.sales_funnel())


@router.get("/reports/trend")
async def report_trend(account: Account = Depends(require_permission("report:read"))):
    return ok(await operations.report_trend())


@router.get("/reports/snapshot")
async def report_snapshot(account: Account = Depends(require_permission("report:read"))):
    return ok(await operations.dashboard())


@router.get("/reports/export")
async def report_export(account: Account = Depends(require_permission("report:read"))):
    return PlainTextResponse(await operations.report_export(), media_type="text/csv")


@router.get("/tools")
async def tools(account: Account = Depends(require_permission("product:read"))):
    from app.platform.operations.tools import list_tools

    return ok(list_tools(account.primary_role))


@router.post("/tools/{tool_name}/invoke")
async def invoke_tool(tool_name: str, payload: dict[str, Any], account: Account = Depends(require_permission("product:read"))):
    result = await operations.invoke_tool(tool_name, payload.get("arguments", payload), account)
    return ok(result)


@router.get("/runtime")
async def runtime(account: Account = Depends(require_permission("monitor:read"))):
    return ok({"ws": manager.stats(), "uptime": "running", "queues": await operations.dashboard(), "llm": get_gateway().health()})


@router.get("/llm/health")
async def llm_health(account: Account = Depends(require_permission("monitor:read"))):
    return ok(get_gateway().health())


@router.get("/llm/usage")
async def llm_usage(scene: str = "", limit: int = 50, account: Account = Depends(require_permission("monitor:read"))):
    query = {"scene": scene} if scene else {}
    cursor = collection("llm_usage").find(query, {"_id": 0}).sort("created_at", -1).limit(min(limit, 200))
    return ok(await cursor.to_list(length=None))


@router.post("/llm/test")
async def llm_test(payload: dict[str, Any], account: Account = Depends(require_permission("monitor:read"))):
    try:
        result = await get_gateway().chat(
            scene=str(payload.get("scene", "test")),
            messages=[{"role": "system", "content": "你是 SaleBot 的连通性检查助手。"}, {"role": "user", "content": str(payload.get("text", "请回复 ok"))}],
            temperature=0.0,
            max_tokens=256,
        )
    except LLMError as exc:
        raise DomainError("LLM_UNAVAILABLE", f"LLM 调用失败: {exc}", 503) from exc
    await audit(account.id, "admin", "llm.test", "llm", result.provider, after={"scene": str(payload.get("scene", "test")), "tokens": result.output_tokens})
    return ok({"text": result.text, "provider": result.provider, "model": result.model, "latency_ms": result.latency_ms})


@router.get("/queues")
async def queues(account: Account = Depends(require_permission("monitor:read"))):
    async with SessionLocal() as db:
        waiting = await db.scalar(select(func.count()).select_from(HandoffTask).where(HandoffTask.status == "queued"))
        offline = await db.scalar(select(func.count()).select_from(OfflineMessage).where(OfflineMessage.status == "pending"))
        return ok({"handoff_waiting": waiting or 0, "offline_messages": offline or 0})


@router.get("/dashboard")
async def dashboard(account: Account = Depends(require_permission("monitor:read"))):
    return ok(await operations.dashboard())


@router.get("/notes")
async def notes(domain: str = "", ref_id: str = "", account: Account = Depends(require_permission("monitor:read"))):
    return ok(await operations.list_notes(domain, ref_id))


@router.post("/notes")
async def create_note(payload: dict[str, Any], account: Account = Depends(require_permission("account:self.write"))):
    return ok(await operations.create_note(account, payload))


@router.get("/memory/timeline")
async def memory_timeline(
    ref_id: str = Query(..., min_length=1),
    domain: str = "",
    limit: int = 50,
    account: Account = Depends(require_permission("monitor:read")),
):
    return ok(await memory.timeline(ref_id, domain=domain, limit=limit))


@router.get("/memory/recall")
async def memory_recall(
    q: str = Query(..., min_length=1),
    ref_id: str = "",
    account_id: str = "",
    limit: int = 10,
    account: Account = Depends(require_permission("monitor:read")),
):
    return ok(await memory.recall(q, ref_id=ref_id, account_id=account_id, limit=limit))


@router.get("/memory/query")
async def memory_query(
    account_id: str = Query(..., min_length=1),
    limit: int = 20,
    account: Account = Depends(require_permission("monitor:read")),
):
    return ok(await memory.query(account_id, limit=limit))


@router.get("/memory/facts")
async def memory_facts(
    account_id: str = Query(..., min_length=1),
    account: Account = Depends(require_permission("monitor:read")),
):
    return ok(await memory.facts(account_id))


@router.post("/memory/facts")
async def memory_upsert_fact(payload: dict[str, Any], account: Account = Depends(require_permission("monitor:read"))):
    account_id = str(payload.get("account_id", "")).strip()
    key = str(payload.get("key", "")).strip()
    value = str(payload.get("value", "")).strip()
    if not account_id or not key or not value:
        raise DomainError("VALIDATION_ERROR", "account_id、key、value 均必填", 422)
    result = await memory.upsert_fact(account_id, key, value, source=f"admin:{account.id}", confidence=float(payload.get("confidence", 1.0)))
    await audit(account.id, "admin", "memory.fact_upsert", "account", account_id, after=result)
    return ok(result)


@router.get("/replay/traces")
async def replay_traces(limit: int = 20, account: Account = Depends(require_permission("monitor:read"))):
    return ok(await operations.replay_traces(limit))


@router.get("/replay/traces/{ref_id}/steps")
async def replay_trace_steps(ref_id: str, limit: int = 200, account: Account = Depends(require_permission("monitor:read"))):
    return ok(await operations.replay_steps(ref_id, limit))
