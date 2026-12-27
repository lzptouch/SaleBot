from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy import select

from app.bootstrap.models import Account, HandoffTask, QueueEntry, ServiceSession
from app.modules.sales import actions as sales_actions
from app.modules.sales import service as sales
from app.modules.service import service
from app.platform.identity.auth import require_permission
from app.platform.operations import service as operations
from app.shared.db import SessionLocal
from app.shared.errors import DomainError, ok

router = APIRouter(prefix="/api/v1/agent", tags=["客服端"])


@router.get("/inbox")
async def inbox(domain: str = "", status: str = "", account: Account = Depends(require_permission("service:session.read.assigned"))):
    return ok(await service.agent_inbox(account, domain, status))


@router.get("/tasks/{task_id}")
async def task_detail(task_id: str, account: Account = Depends(require_permission("service:session.read.assigned"))):
    async with SessionLocal() as db:
        task = await db.get(HandoffTask, task_id)
        if not task:
            raise DomainError("HANDOFF_NOT_FOUND", "任务不存在", 404)
        if task.status != "queued" and task.assignee_id != account.id:
            raise DomainError("SERVICE_NOT_ASSIGNED", "任务未分配给你", 403)
        result = service.model_dict(task)
        if task.domain == "service":
            session = await db.get(ServiceSession, task.ref_id)
            result["session"] = service.model_dict(session) if session else None
        else:
            result["messages"] = await sales.thread_messages(task.ref_id, internal=True)
        return ok(result)


@router.post("/tasks/{task_id}/accept")
async def accept(task_id: str, account: Account = Depends(require_permission("service:session.accept"))):
    return ok(await service.accept_task(account, task_id))


@router.post("/tasks/{task_id}/decline")
async def decline(task_id: str, account: Account = Depends(require_permission("service:session.accept"))):
    return ok(await service.decline_task(account, task_id))


@router.post("/tasks/{task_id}/transfer")
async def transfer(task_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.transfer"))):
    return ok(await service.transfer_task(account, task_id, payload.get("target_id", "")))


@router.post("/tasks/{task_id}/resolve")
async def resolve(task_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.close"))):
    return ok(await service.resolve_task(account, task_id, payload.get("resolution", "")))


@router.get("/sessions/{session_id}/messages")
async def messages(session_id: str, since_seq: int = 0, account: Account = Depends(require_permission("service:session.read.assigned"))):
    return ok(await service.session_messages(session_id, account, agent=True, since_seq=since_seq))


@router.post("/sessions/{session_id}/messages")
async def send(session_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("service:session.write"))):
    return ok(await service.send_agent_message(account, session_id, payload.get("text", payload.get("content", ""))))


@router.get("/sales/threads/{thread_id}/messages")
async def sales_messages(thread_id: str, account: Account = Depends(require_permission("sales:thread.read.assigned"))):
    async with SessionLocal() as db:
        task = await db.scalar(select(HandoffTask).where(HandoffTask.domain == "sales", HandoffTask.ref_id == thread_id, HandoffTask.assignee_id == account.id, HandoffTask.status == "accepted"))
        if not task:
            raise DomainError("SERVICE_NOT_ASSIGNED", "该销售线程未分配给你", 403)
    return ok(await sales.thread_messages(thread_id, internal=True))


@router.post("/sales/threads/{thread_id}/messages")
async def send_sales(thread_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("sales:handoff.write"))):
    return ok(await sales.send_sales_agent_message(account, thread_id, payload.get("text", payload.get("content", ""))))


@router.get("/queue")
async def queue(account: Account = Depends(require_permission("service:queue.read"))):
    async with SessionLocal() as db:
        result = await db.execute(select(QueueEntry).where(QueueEntry.status == "waiting").order_by(QueueEntry.enqueue_time))
        return ok([service.model_dict(x) for x in result.scalars().all()])


@router.get("/online-agents")
async def online(account: Account = Depends(require_permission("service:queue.read"))):
    return ok(await service.online_agents())


@router.get("/customers/{account_id}")
async def customer(account_id: str, account: Account = Depends(require_permission("product:read"))):
    return ok(await operations.customer_detail(account_id))


@router.get("/customers/{account_id}/orders")
async def customer_orders(account_id: str, account: Account = Depends(require_permission("product:read"))):
    return ok((await operations.customer_detail(account_id))["orders"])


@router.get("/customers/{account_id}/cart")
async def customer_cart(account_id: str, account: Account = Depends(require_permission("product:read"))):
    return ok((await operations.customer_detail(account_id))["cart"])


@router.get("/products/search")
async def products(q: str = "", account: Account = Depends(require_permission("product:read"))):
    return ok(await operations.search_products(q))


@router.get("/products/{product_id}")
async def product(product_id: str, account: Account = Depends(require_permission("product:read"))):
    items = await operations.search_products(product_id)
    if not items:
        items = [x for x in await operations.search_products("") if x["id"] == product_id]
    if not items:
        raise DomainError("PRODUCT_NOT_FOUND", "商品不存在", 404)
    return ok(items[0])


@router.get("/tickets")
async def tickets(account: Account = Depends(require_permission("ticket:read"))):
    return ok(await operations.list_tickets(account, agent=True))


@router.patch("/tickets/{ticket_id}")
async def update_ticket(ticket_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("ticket:update"))):
    return ok(service.model_dict(await operations.update_ticket(ticket_id, account, payload)))


@router.post("/tickets/{ticket_id}/comments")
async def ticket_comment(ticket_id: str, payload: dict[str, Any], account: Account = Depends(require_permission("ticket:update"))):
    return ok(await operations.add_ticket_comment(ticket_id, account, payload.get("content", ""), payload.get("visibility", "internal")))


@router.get("/performance")
async def performance(account: Account = Depends(require_permission("account:self.read"))):
    return ok(await service.performance(account))


@router.post("/presence")
async def presence(payload: dict[str, Any], account: Account = Depends(require_permission("account:self.write"))):
    return ok(await service.set_presence(account, payload.get("online"), payload.get("status")))


@router.post("/heartbeat")
async def heartbeat(account: Account = Depends(require_permission("account:self.write"))):
    return ok(await service.heartbeat(account))


@router.get("/quick-replies")
async def quick_replies(account: Account = Depends(require_permission("account:self.read"))):
    return ok(["您好，请问有什么可以帮您？", "我已经记录您的问题，正在核实。", "请提供订单号，我来查询。", "感谢您的耐心等待。"])


@router.get("/notes")
async def notes(domain: str = "", ref_id: str = "", account: Account = Depends(require_permission("account:self.read"))):
    return ok(await operations.list_notes(domain, ref_id))


@router.get("/followups")
async def my_followups(status: str = "pending", account: Account = Depends(require_permission("account:self.read"))):
    from sqlalchemy import select

    from app.bootstrap.models import SalesFollowUp
    from app.shared.db import SessionLocal


    async with SessionLocal() as db:
        stmt = select(SalesFollowUp).where(SalesFollowUp.owner_id == account.id)
        if status:
            stmt = stmt.where(SalesFollowUp.status == status)
        rows = (await db.execute(stmt.order_by(SalesFollowUp.due_at).limit(50))).scalars().all()
        return ok([service.model_dict(x) for x in rows])


@router.post("/followups/{followup_id}/done")
async def done_followup(followup_id: str, account: Account = Depends(require_permission("account:self.write"))):
    return ok(await sales_actions.complete_follow_up(account, followup_id))


@router.post("/notes")
async def create_note(payload: dict[str, Any], account: Account = Depends(require_permission("account:self.write"))):
    return ok(await operations.create_note(account, payload))


@router.post("/sessions/{session_id}/suggest")
async def request_suggestion(session_id: str, account: Account = Depends(require_permission("service:session.write"))):
    """坐席 Copilot：触发建议生成（W2-5）；新鲜建议幂等复用。"""
    from app.modules.service import copilot

    return ok(await copilot.request_suggestion(session_id, account.id, account))


@router.get("/sessions/{session_id}/suggest")
async def get_suggestion(session_id: str, account: Account = Depends(require_permission("service:session.write"))):
    """坐席 Copilot：轮询当前建议状态（generating/ok/error）。"""
    from app.modules.service import copilot

    return ok(await copilot.get_suggestion(session_id))


@router.post("/sessions/{session_id}/ticket-draft")
async def session_ticket_draft(session_id: str, account: Account = Depends(require_permission("ticket:create"))):
    """W2-6：基于会话摘要生成工单草稿（坐席确认后可提交创建）。"""
    from app.modules.service import quality

    draft = await quality.generate_ticket_draft(session_id)
    if draft is None:
        raise DomainError("NOT_FOUND", "会话不存在或无消息可摘要", 404)
    return ok(draft)


@router.post("/tickets")
async def create_ticket(payload: dict[str, Any], account: Account = Depends(require_permission("ticket:create"))):
    """W2-6：坐席端创建工单（草稿预填后提交）。"""
    from app.platform.operations import service as operations

    ticket = await operations.create_ticket(account, payload)
    from app.platform.audit.service import audit

    await audit(account.id, account.primary_role, "ticket.create", "ticket", ticket.id, after={"title": ticket.title})
    return ok({"id": ticket.id, "title": ticket.title, "status": ticket.status})
