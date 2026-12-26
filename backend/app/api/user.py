from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile

from app.bootstrap.models import Account
from app.modules.mall import hot, notify
from app.modules.sales import actions as sales_actions
from app.modules.sales import phase
from app.modules.sales import service as sales
from app.modules.service import delivery, help_center, service
from app.modules.vision import chat_ocr as multimodal
from app.platform.identity.auth import require_permission
from app.platform.operations import service as operations
from app.shared.errors import DomainError, ok
from app.shared.mongo import collection

router = APIRouter(prefix="/api/v1/user", tags=["用户端"])


@router.get("/overview")
async def overview(account: Account = Depends(require_permission("account:self.read"))):
    sales_threads = await sales.list_threads(account.id)
    service_sessions = await service.list_sessions(account)
    notices = await operations.list_notices()
    return ok({
        "sales_threads": sales_threads,
        "service_sessions": service_sessions,
        "notices": notices[:5],
        "unread_messages": await hot.unread_count(account.id),
    })


@router.get("/messages/hot-products")
async def hot_products(account: Account = Depends(require_permission("mall:product.read"))):
    """当前生效的昨日热销榜。

    榜单与「个人已读状态」正交 —— 榜单是当前公共内容，不因某人读过而消失，
    因此单独一个端点，不塞进 /messages。

    注意：本路由必须声明在 `/messages/{message_id}/read` 之前，
    否则 `hot-products` 会被当成 message_id 匹配掉。
    """
    return ok(await hot.current_hot_products())


@router.get("/messages/summary")
async def messages_summary(account: Account = Depends(require_permission("message:read.own"))):
    """三类会话未读聚合与最后一条消息预览（供左侧会话栏与全局侧栏角标使用）。"""
    inbox = await notify.inbox_counts(account.id)
    sales_unread = await sales.sales_unread_count(account.id)
    service_unread = await service.service_unread_count(account.id)
    sales_threads = await sales.list_threads(account.id, limit=1)
    service_sessions = await service.list_sessions(account)
    sales_thread = sales_threads[0] if sales_threads else None
    service_session = service_sessions[0] if service_sessions else None
    previews = {
        "system": await notify.latest_message_preview(account.id, "system"),
        "promotion": await notify.latest_message_preview(account.id, "promotion"),
        "sales": (
            {
                "title": "专属销售顾问",
                "last_text": sales_thread.get("last_message", ""),
                "last_at": sales_thread.get("last_message_at"),
                "unread": sales_unread,
            }
            if sales_thread
            else None
        ),
        "service": (
            {
                "title": "售后客服",
                "last_text": service_session.get("last_message", ""),
                "last_at": service_session.get("last_message_at"),
                "session_id": service_session.get("id"),
                "unread": service_unread,
            }
            if service_session
            else None
        ),
    }
    total_unread = inbox["system_unread"] + inbox["promotion_unread"] + sales_unread + service_unread
    return ok(
        {
            **inbox,
            "sales_unread": sales_unread,
            "service_unread": service_unread,
            "promotion_total_unread": inbox["promotion_unread"] + sales_unread,
            "total_unread": total_unread,
            "previews": previews,
        }
    )


@router.post("/messages/read-all")
async def read_all_messages(payload: dict[str, Any], account: Account = Depends(require_permission("message:read.own"))):
    category = str(payload.get("category") or "system")
    if category not in {"system", "promotion"}:
        raise DomainError("VALIDATION_ERROR", "category 只能是 system 或 promotion", 422)
    return ok(await hot.mark_category_read(account.id, category))


@router.get("/messages")
async def user_messages(
    limit: int = 20,
    only_unread: bool = False,
    category: str = "",
    before: str = "",
    paged: bool = False,
    account: Account = Depends(require_permission("message:read.own")),
):
    """我的站内消息列表（支持 category 过滤与游标分页）。"""
    if category and category not in {"system", "promotion", "service"}:
        raise DomainError("VALIDATION_ERROR", "不支持的 category", 422)
    return ok(
        await hot.list_user_messages(
            account.id,
            limit=max(1, min(limit, 50)),
            only_unread=only_unread,
            category=category,
            before=before,
            paged=paged,
        )
    )


@router.post("/messages/{message_id}/read")
async def read_message(
    message_id: str,
    account: Account = Depends(require_permission("message:read.own")),
):
    """标记消息已读（只允许标记推给自己的消息）。"""
    return ok(await hot.mark_message_read(account.id, message_id))


@router.get("/sales/threads")
async def sales_threads(account: Account = Depends(require_permission("sales:thread.read.own"))):
    return ok(await sales.list_threads(account.id))


@router.post("/sales/threads")
async def create_sales_thread(account: Account = Depends(require_permission("sales:chat"))):
    return ok(await sales.ensure_thread(account))


@router.get("/sales/threads/{thread_id}/messages")
async def sales_messages(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.own"))):
    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能访问他人的销售会话", 403)
    return ok(await sales.thread_messages(thread_id))


@router.post("/sales/threads/{thread_id}/messages")
async def send_sales(thread_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("sales:chat"))):
    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能在他人的销售会话发言", 403)
    return ok(await sales.send_sales_message(account, payload.get("text", payload.get("message", "")), payload.get("request_message_id", "")))


@router.post("/sales/threads/{thread_id}/read")
async def read_sales_thread(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.own"))):
    return ok(await sales.mark_thread_read(thread_id, account.id))


@router.get("/sales/threads/{thread_id}/state")
async def sales_state(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.own"))):
    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能访问他人的销售会话", 403)
    doc = await collection("conversations").find_one({"thread_id": thread_id})
    if doc:
        doc.pop("_id", None)
    current = phase.normalize((doc or {}).get("phase"))
    return ok({
        **(doc or {"thread_id": thread_id}),
        "phase": current,
        "phase_label": phase.PHASE_LABELS.get(current, current),
        "allowed_next": phase.allowed_next(current),
    })


@router.post("/sales/threads/{thread_id}/handoff")
async def sales_handoff(thread_id: str, account: Account = Depends(require_permission("sales:chat"))):
    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能操作他人的销售会话", 403)
    return ok(await sales.create_sales_handoff(account, thread_id))


@router.post("/sales/threads/{thread_id}/quick-order")
async def sales_quick_order(thread_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("mall:order.create"))):
    """对话式下单：用户显式确认商品卡后创建订单，订单卡回写销售会话。"""
    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能在他人的销售会话下单", 403)
    return ok(await sales.quick_order(account, thread_id, payload))


@router.get("/service/sessions")
async def service_sessions(account: Account = Depends(require_permission("service:session.read.own"))):
    return ok(await service.list_sessions(account))


@router.post("/service/sessions")
async def create_service_session(account: Account = Depends(require_permission("service:chat"))):
    return ok(service.model_dict(await service.create_session(account)))


@router.get("/service/sessions/{session_id}/messages")
async def service_messages(session_id: str, since_seq: int = 0, account: Account = Depends(require_permission("service:session.read.own"))):
    return ok(await service.session_messages(session_id, account, since_seq=since_seq))


@router.post("/service/sessions/{session_id}/read")
async def read_service_session(session_id: str, account: Account = Depends(require_permission("service:session.read.own"))):
    return ok(await service.mark_session_read(session_id, account))


@router.post("/service/sessions/{session_id}/messages")
async def send_service(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:chat"))):
    return ok(await service.request_service_message(account, session_id, payload.get("text", payload.get("content", ""))))


@router.post("/service/sessions/{session_id}/close")
async def close_service(session_id: str, payload: dict[str, Any] | None = None, account: Account = Depends(require_permission("service:chat"))):
    return ok(await service.close_session(account, session_id, (payload or {}).get("reason", "用户结束")))


@router.post("/service/sessions/{session_id}/handoff")
async def service_handoff(session_id: str, account: Account = Depends(require_permission("service:chat"))):
    session = await service.get_session(session_id)
    service.assert_user_session(session, account)
    return ok(service.model_dict(await service.create_handoff(session, account, "user_request")))


@router.post("/service/sessions/{session_id}/handoff/cancel")
async def cancel_service_handoff(session_id: str, account: Account = Depends(require_permission("service:chat"))):
    return ok(await service.cancel_handoff(account, session_id))


async def _analyze_chat_upload(account: Account, file: UploadFile, text: str, *, ref_id: str, message_id: str = "") -> dict[str, Any]:
    """聊天发图统一入口：保存图片 → 调用 analyze_image 工具 → 组装结构化对话上下文。

    视觉模型暂不可用时降级保留图片消息，避免用户上传被直接拒绝。
    """
    from app.platform.operations.tools import execute_tool

    raw = await multimodal.read_upload_limited(file)
    saved = await multimodal.save_upload_image(raw, file.filename or "image.png", file.content_type or "")
    try:
        tool_result = await execute_tool(
            "analyze_image",
            {"file_path": saved["file_path"], "user_text": text, "thread_id": ref_id, "message_id": message_id or None},
            account,
        )
        return multimodal.build_image_analysis(saved, tool_result)
    except DomainError as exc:
        if exc.status >= 500:
            return {**saved, "scene_type": "other", "summary": "", "ocr_text": "", "key_fields": {}, "analysis_error": exc.message}
        raise


@router.post("/sales/threads/{thread_id}/images")
async def send_sales_image(
    thread_id: str,
    file: UploadFile = File(...),
    text: str = Form(default=""),
    request_message_id: str = Form(default=""),
    account: Account = Depends(require_permission("sales:chat")),
):
    if thread_id != f"customer:{account.id}":
        raise DomainError("FORBIDDEN", "不能在他人的销售会话发言", 403)
    analysis = await _analyze_chat_upload(account, file, text, ref_id=thread_id, message_id=request_message_id)
    return ok(await sales.send_sales_message(account, text, request_message_id, image=analysis))


@router.post("/service/sessions/{session_id}/images")
async def send_service_image(
    session_id: str,
    file: UploadFile = File(...),
    text: str = Form(default=""),
    account: Account = Depends(require_permission("service:chat")),
):
    analysis = await _analyze_chat_upload(account, file, text, ref_id=session_id)
    return ok(await service.request_service_message(account, session_id, text, image=analysis))


@router.get("/service/sessions/{session_id}/csat")
async def csat_invite(session_id: str, account: Account = Depends(require_permission("service:session.read.own"))):
    session = await service.get_session(session_id)
    service.assert_user_session(session, account)
    return ok(await operations.csat_invite("service", session_id, account))


@router.post("/service/sessions/{session_id}/csat")
async def csat_submit(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("csat:submit"))):
    return ok(await operations.submit_csat(account, "service", session_id, int(payload.get("score", 0)), payload.get("comment", "")))


@router.get("/service/sessions/{session_id}/offline")
async def offline_messages(session_id: str, account: Account = Depends(require_permission("service:session.read.own"))):
    session = await service.get_session(session_id)
    service.assert_user_session(session, account)
    return ok(await delivery.pending(account.id, ref_id=session_id, domain="service"))


@router.post("/service/sessions/{session_id}/offline/ack")
async def ack_offline(session_id: str, payload: dict[str, Any] | None = None, account: Account = Depends(require_permission("service:chat"))):
    session = await service.get_session(session_id)
    service.assert_user_session(session, account)
    body = payload or {}
    ids = [str(x) for x in body.get("ids", [])] if isinstance(body.get("ids"), list) else []
    return ok(await delivery.acknowledge(account.id, ids, ref_id=session_id, all_pending=bool(body.get("all", False))))


@router.get("/tickets")
async def tickets(account: Account = Depends(require_permission("ticket:read.own"))):
    return ok(await operations.list_tickets(account))


@router.post("/tickets")
async def create_ticket(payload: dict[str, Any], account: Account = Depends(require_permission("ticket:create"))):
    return ok(service.model_dict(await operations.create_ticket(account, payload)))


@router.get("/tickets/{ticket_id}")
async def ticket_detail(ticket_id: str, account: Account = Depends(require_permission("ticket:read.own"))):
    return ok(await operations.ticket_detail(ticket_id, account))


@router.post("/tickets/{ticket_id}/comments")
async def ticket_comment(ticket_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("ticket:create"))):
    return ok(await operations.add_ticket_comment(ticket_id, account, payload.get("content", "")))


@router.get("/notices")
async def notices(account: Account = Depends(require_permission("notice:read"))):
    return ok(await operations.list_notices())


@router.post("/feedback")
async def feedback(payload: dict[str, Any], account: Account = Depends(require_permission("account:self.write"))):
    allowed = {"message_id", "thread_id", "session_id", "rating", "comment"}
    clean = {k: v for k, v in payload.items() if k in allowed}
    result = {**clean, "id": f"fb_{account.id[-8:]}", "account_id": account.id}
    await collection("message_feedback").insert_one(result.copy())
    return ok(result)


@router.get("/help/articles")
async def help_articles(q: str = "", category: str = "", page: int = 1, page_size: int = 20, account: Account = Depends(require_permission("account:self.read"))):
    return ok(await help_center.list_articles(q=q, category=category, page=page, page_size=page_size))


@router.get("/help/articles/{slug}")
async def help_article_detail(slug: str, account: Account = Depends(require_permission("account:self.read"))):
    return ok(await help_center.get_article(slug, count_view=True))


@router.post("/help/articles/{slug}/feedback")
async def help_article_feedback(slug: str, payload: dict[str, Any], account: Account = Depends(require_permission("account:self.read"))):
    return ok(await help_center.article_feedback(slug, bool(payload.get("helpful", True))))


@router.get("/sales/actions")
async def my_sales_actions(account: Account = Depends(require_permission("sales:thread.read.own"))):
    return ok(await sales_actions.list_customer_actions(account.id))


@router.post("/sales/quotes/{quote_id}/accept")
async def accept_sales_quote(quote_id: str, account: Account = Depends(require_permission("sales:chat"))):
    return ok(await sales_actions.accept_quote(account, quote_id))
