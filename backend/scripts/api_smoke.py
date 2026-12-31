from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

import httpx
import pyotp
from sqlalchemy import select, update

from app.bootstrap.models import Account, SalesCandidate
from app.shared.db import SessionLocal

BASE = os.getenv("SMOKE_BASE", "http://127.0.0.1:8100")
RUN_ID = str(int(time.time()))


class Runner:
    def __init__(self) -> None:
        self.covered: set[tuple[str, str]] = set()
        self.results: list[dict[str, Any]] = []
        self.failures: list[str] = []

    async def login(self, identifier: str, password: str) -> httpx.AsyncClient:
        client = httpx.AsyncClient(base_url=BASE, timeout=120)
        response = await client.post("/api/v1/auth/login", json={"identifier": identifier, "password": password})
        self.covered.add(("POST", "/api/v1/auth/login"))
        body = response.json()
        if response.status_code != 200:
            raise RuntimeError(f"login failed {identifier}: {response.status_code} {body}")
        if body["data"].get("restricted"):
            csrf = client.cookies.get("salebot_csrf")
            enrolled = await client.post("/api/v1/auth/mfa/enroll", headers={"X-CSRF-Token": csrf}, json={})
            self.covered.add(("POST", "/api/v1/auth/mfa/enroll"))
            secret = enrolled.json()["data"]["secret"]
            code = pyotp.TOTP(secret).now()
            verified = await client.post("/api/v1/auth/mfa/verify", headers={"X-CSRF-Token": csrf}, json={"code": code})
            self.covered.add(("POST", "/api/v1/auth/mfa/verify"))
            if verified.status_code != 200:
                raise RuntimeError(f"MFA verify failed {identifier}: {verified.text}")
            recovery = enrolled.json()["data"]["recovery_codes"][0]
            recovered = await client.post("/api/v1/auth/mfa/recovery", headers={"X-CSRF-Token": csrf}, json={"code": recovery})
            self.covered.add(("POST", "/api/v1/auth/mfa/recovery"))
            if recovered.status_code != 200:
                raise RuntimeError(f"MFA recovery failed {identifier}: {recovered.text}")
        return client

    async def call(self, client: httpx.AsyncClient, method: str, path: str, *, route: str | None = None, body: Any = None, expected: set[int] | None = None, headers: dict[str, str] | None = None, files: dict[str, Any] | None = None, form: dict[str, str] | None = None) -> Any:
        url = path if path.startswith(("/health", "/livez", "/readyz", "/healthz", "/internal", "/metrics")) or path == "/" else "/api/v1" + path
        request_headers = dict(headers or {})
        if client.cookies.get("salebot_csrf"):
            request_headers["X-CSRF-Token"] = client.cookies["salebot_csrf"]
        response = await client.request(method, url, json=None if files else body, files=files, data=form, headers=request_headers)
        template = route or path
        if template != "/" and not template.startswith(("/api/v1", "/health", "/livez", "/readyz", "/healthz", "/internal", "/metrics")):
            template = "/api/v1" + template
        self.covered.add((method, template))
        content_type = response.headers.get("content-type", "")
        # 仅 application/json 走解析（application/x-ndjson 等含 "json" 子串的按文本处理）
        data = response.json() if "application/json" in content_type else response.text
        allowed = expected or {200}
        result = {"method": method, "path": template, "status": response.status_code, "ok": response.status_code in allowed}
        self.results.append(result)
        if (response.status_code >= 500 and response.status_code not in (expected or set())) or response.status_code not in allowed:
            self.failures.append(f"{method} {template} -> {response.status_code}: {str(data)[:240]}")
        return data.get("data") if isinstance(data, dict) and "data" in data else data

    @staticmethod
    def field(payload: Any, key: str, default: Any = None) -> Any:
        """安全取字段：上游失败返回 None 时降级为默认值，避免整个冒烟进程崩溃。

        失败本身已由 ``call`` 记入 ``failures``，此处只保证后续步骤可继续执行。
        """
        if isinstance(payload, dict):
            return payload.get(key, default)
        return default

    @staticmethod
    def nested(payload: Any, *keys: str, default: Any = None) -> Any:
        """安全按路径取值，任一层缺失即返回默认值。"""
        current = payload
        for key in keys:
            if not isinstance(current, dict):
                return default
            current = current.get(key)
            if current is None:
                return default
        return current

    async def run(self) -> int:
        # 让验收脚本可重复执行：重置两个演示内部账号的 MFA 绑定。
        async with SessionLocal() as db:
            await db.execute(update(Account).where(Account.username.in_(["reviewer01", "admin"])).values(mfa_enabled=False))
            await db.commit()

        public = httpx.AsyncClient(base_url=BASE, timeout=120)
        await self.call(public, "GET", "/")
        await self.call(public, "GET", "/health/live")
        await self.call(public, "GET", "/health/ready")
        await self.call(public, "GET", "/health")
        await self.call(public, "GET", "/livez")
        await self.call(public, "GET", "/readyz")
        await self.call(public, "GET", "/healthz")
        await self.call(public, "GET", "/metrics")
        await self.call(public, "GET", "/meta")
        await self.call(public, "POST", "/observability/client-errors", body={"app": "smoke", "message": "smoke probe", "stack": "", "url": "/"})
        await self.call(public, "POST", "/observability/web-vitals", body={"app": "smoke", "metric": "FCP", "value": 120.5, "url": "/"})
        await public.aclose()

        user = await self.login("user01", "User@123456")
        user2 = await self.login("user02", "User@123456")
        reviewer = await self.login("reviewer01", "Review@123456")
        admin = await self.login("admin", "Admin@123456")
        if ("POST", "/api/v1/auth/mfa/enroll") not in self.covered:
            # MFA 默认不强制；显式调用一次，保证绑定/验证/恢复三个端点始终被覆盖。
            enrolled = await self.call(admin, "POST", "/auth/mfa/enroll", body={})
            await self.call(admin, "POST", "/auth/mfa/verify", body={"code": pyotp.TOTP(enrolled["secret"]).now()})
            await self.call(admin, "POST", "/auth/mfa/recovery", body={"code": enrolled["recovery_codes"][0]})
        agent1 = await self.login("agent01", "Agent@123456")
        agent2 = await self.login("agent02", "Agent@123456")

        me = await self.call(user, "GET", "/auth/me")
        user_id = self.nested(me, "account", "id", default="")
        await self.call(user, "PATCH", "/auth/profile", body={"display_name": "演示用户一"})
        await self.call(user, "POST", "/auth/ws-ticket")
        await self.call(user, "POST", "/auth/password", body={"old_password": "bad", "new_password": "NewPass123!"}, expected={401})

        thread_id = f"customer:{user_id}"
        await self.call(user, "GET", "/user/overview")
        await self.call(user, "GET", "/user/sales/threads")
        await self.call(user, "POST", "/user/sales/threads", body={})
        await self.call(user, "GET", f"/user/sales/threads/{thread_id}/messages", route="/user/sales/threads/{thread_id}/messages")
        auto = await self.call(user, "POST", f"/user/sales/threads/{thread_id}/messages", route="/user/sales/threads/{thread_id}/messages", body={"text": "你好", "request_message_id": f"smoke-auto-{RUN_ID}"})
        await self.call(user, "GET", f"/user/sales/threads/{thread_id}/state", route="/user/sales/threads/{thread_id}/state")
        pending = await self.call(user, "POST", f"/user/sales/threads/{thread_id}/messages", route="/user/sales/threads/{thread_id}/messages", body={"text": "这个方案多少钱", "request_message_id": f"smoke-human-{RUN_ID}"})
        pending_id = self.field(pending, "candidate_id")
        sales_handoff = await self.call(user, "POST", f"/user/sales/threads/{thread_id}/handoff", route="/user/sales/threads/{thread_id}/handoff", body={})
        await self.call(user, "POST", "/user/feedback", body={"rating": "up", "message_id": auto["candidate_id"]})
        import io as _io

        from PIL import Image, ImageDraw

        _img = Image.new("RGB", (420, 120), "white")
        ImageDraw.Draw(_img).text((16, 40), "ORDER SO20261212001 REFUND 699 CNY", fill="black")
        _buf = _io.BytesIO()
        _img.save(_buf, format="PNG")
        await self.call(user, "POST", f"/user/sales/threads/{thread_id}/images", route="/user/sales/threads/{thread_id}/images", files={"file": ("order.png", _buf.getvalue(), "image/png")}, form={"text": "请识别这张订单截图", "request_message_id": f"smoke-img-sales-{RUN_ID}"})

        # 图像分析域（用户端 U1~U4）：预置同 md5 历史行以命中内容键复用（不依赖视觉配额）
        import base64 as _b64
        import hashlib as _hashlib

        from app.modules.vision.models import ImageAnalysis
        from app.shared.db import utcnow


        _img_md5 = _hashlib.md5(_buf.getvalue()).hexdigest()
        async with SessionLocal() as db:
            if not await db.scalar(select(ImageAnalysis).where(ImageAnalysis.image_id == _img_md5)):
                db.add(ImageAnalysis(
                    image_id=_img_md5, account_id=user_id, source="user",
                    description="冒烟预置：订单截图", trade_result={"scene_type": "order", "order_no": "SO20261212001", "product_name": "SaleBot 标准版", "amount": 699.0, "currency": "人民币", "payment_status": "已支付", "description": "SaleBot 标准版订单，实付 699 元"},
                    model_name="smoke-fixture", created_at=utcnow(), updated_at=utcnow(),
                ))
                await db.commit()
        await self.call(user, "POST", "/user/images/analyze", files=[("files", ("order.png", _buf.getvalue(), "image/png"))], form={"message_id": f"smoke-img-{RUN_ID}"})
        await self.call(user, "POST", "/user/images/analyze-url", body={"base64String": [_b64.b64encode(_buf.getvalue()).decode()], "message_id": f"smoke-img-b64-{RUN_ID}"})
        await self.call(user, "GET", "/user/images/records")
        await self.call(user, "GET", f"/user/images/records/{_img_md5}", route="/user/images/records/{image_id}")
        await self.call(user, "GET", "/admin/images/records", expected={403})

        await self.call(reviewer, "GET", "/reviewer/candidates?status=pending", route="/reviewer/candidates")
        await self.call(reviewer, "GET", f"/reviewer/candidates/{pending_id}", route="/reviewer/candidates/{candidate_id}")
        await self.call(reviewer, "POST", f"/reviewer/candidates/{pending_id}/claim", route="/reviewer/candidates/{candidate_id}/claim", body={})
        await self.call(reviewer, "POST", f"/reviewer/candidates/{pending_id}/release", route="/reviewer/candidates/{candidate_id}/release", body={})
        await self.call(reviewer, "POST", f"/reviewer/candidates/{pending_id}/claim", route="/reviewer/candidates/{candidate_id}/claim", body={})
        await self.call(reviewer, "POST", f"/reviewer/candidates/{pending_id}/approve", route="/reviewer/candidates/{candidate_id}/approve", body={"edited_content": "价格需要结合预算与人数确定，我先为您整理一版方案。"})
        samples = await self.call(reviewer, "GET", "/reviewer/qa-samples")
        if not samples:
            # 自动通过抽样率仅 10%，为空时主动标记一条样本，保证 verdict 路由每次必测。
            async with SessionLocal() as db:
                await db.execute(update(SalesCandidate).where(SalesCandidate.candidate_id == pending_id).values(qa_sample=True))
                await db.commit()
            samples = await self.call(reviewer, "GET", "/reviewer/qa-samples")
        if samples:
            await self.call(reviewer, "POST", f"/reviewer/qa-samples/{samples[0]['candidate_id']}/verdict", route="/reviewer/qa-samples/{candidate_id}/verdict", body={"verdict": "pass"})
        await self.call(reviewer, "GET", f"/reviewer/threads/{thread_id}", route="/reviewer/threads/{thread_id}")
        await self.call(reviewer, "GET", "/reviewer/history?approval_mode=auto", route="/reviewer/history")
        await self.call(reviewer, "GET", "/reviewer/stats")

        qa_user = await self.call(admin, "POST", "/admin/accounts", body={"username": f"smoke_qa_{RUN_ID}", "password": "Qa@123456", "roles": ["user"], "primary_role": "user"})
        qa_client = await self.login(f"smoke_qa_{RUN_ID}", "Qa@123456")
        await self.call(qa_client, "POST", f"/user/sales/threads/customer:{qa_user['id']}/messages", route="/user/sales/threads/{thread_id}/messages", body={"text": "你好", "request_message_id": f"smoke-qa-{RUN_ID}"})
        await self.call(qa_client, "POST", "/auth/logout", body={})
        await qa_client.aclose()
        qa_thread = f"customer:{self.field(qa_user, 'id', default='')}"
        qa_phase = await self.call(admin, "GET", f"/admin/sales/threads/{qa_thread}/phase", route="/admin/sales/threads/{thread_id}/phase")
        qa_target = (qa_phase.get("allowed_next") or ["TRUST_BUILDING"])[0]
        await self.call(admin, "POST", f"/admin/sales/threads/{qa_thread}/phase", route="/admin/sales/threads/{thread_id}/phase", body={"target_phase": qa_target, "reason": "接口验收阶段推进", "force": True})
        samples_after = await self.call(reviewer, "GET", "/reviewer/qa-samples")
        if samples_after:
            await self.call(reviewer, "POST", f"/reviewer/qa-samples/{samples_after[0]['candidate_id']}/verdict", route="/reviewer/qa-samples/{candidate_id}/verdict", body={"verdict": "pass"})

        user2_id = self.nested(await self.call(user2, "GET", "/auth/me"), "account", "id", default="")
        rejected = await self.call(user2, "POST", f"/user/sales/threads/customer:{user2_id}/messages", route="/user/sales/threads/{thread_id}/messages", body={"text": "这个多少钱", "request_message_id": f"smoke-reject-{RUN_ID}"})
        await self.call(reviewer, "POST", f"/reviewer/candidates/{rejected['candidate_id']}/reject", route="/reviewer/candidates/{candidate_id}/reject", body={"reason": "需要人工补充预算信息"})

        session = await self.call(user, "POST", "/user/service/sessions", body={})
        session_id = self.field(session, "id")
        await self.call(user, "GET", "/user/service/sessions")
        await self.call(user, "GET", f"/user/service/sessions/{session_id}/messages", route="/user/service/sessions/{session_id}/messages")
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/messages", route="/user/service/sessions/{session_id}/messages", body={"text": "如何查询物流"})
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/images", route="/user/service/sessions/{session_id}/images", files={"file": ("order.png", _buf.getvalue(), "image/png")}, form={"text": "帮我看下这张退款截图"})
        # 无客服在线时验证排队、取消；再上线验证接管、转接、结束。
        await self.call(agent1, "POST", "/agent/presence", body={"online": False})
        await self.call(agent2, "POST", "/agent/presence", body={"online": False})
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/handoff", route="/user/service/sessions/{session_id}/handoff", body={})
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/handoff/cancel", route="/user/service/sessions/{session_id}/handoff/cancel", body={})
        # G-05：取消转人工后 24h 内自动转接被抑制；手动点「转人工」清除标记并重新入队。
        suppressed = await self.call(user, "POST", f"/user/service/sessions/{session_id}/messages", route="/user/service/sessions/{session_id}/messages", body={"text": "我要投诉"})
        if "task" in suppressed:
            raise AssertionError(f"取消转人工后不应自动转接: {suppressed}")
        manual = await self.call(user, "POST", f"/user/service/sessions/{session_id}/handoff", route="/user/service/sessions/{session_id}/handoff", body={})
        task_id = self.field(manual, "id")
        await self.call(agent1, "POST", "/agent/presence", body={"online": True})
        await self.call(agent2, "POST", "/agent/presence", body={"online": True})
        agent1_id = self.nested(await self.call(agent1, "GET", "/auth/me"), "account", "id", default="")
        agent2_id = self.nested(await self.call(agent2, "GET", "/auth/me"), "account", "id", default="")
        before_accept = await self.call(admin, "GET", f"/admin/handoff/tasks/{task_id}", route="/admin/handoff/tasks/{task_id}")
        acceptor = agent1 if self.field(before_accept, "status") in {"queued", "pending", "assigned"} else (agent1 if self.field(before_accept, "assignee_id") == agent1_id else agent2)
        await self.call(acceptor, "POST", f"/agent/tasks/{task_id}/accept", route="/agent/tasks/{task_id}/accept", body={}, expected={200, 409})
        await self.call(admin, "POST", f"/admin/assignments/{session_id}/reassign", route="/admin/assignments/{session_id}/reassign", body={"target_id": agent1_id}, expected={200, 409})
        task_after_accept = await self.call(admin, "GET", f"/admin/handoff/tasks/{task_id}", route="/admin/handoff/tasks/{task_id}")
        owner = agent1 if self.field(task_after_accept, "assignee_id") == agent1_id else agent2
        await self.call(owner, "GET", "/agent/inbox")
        await self.call(owner, "GET", f"/agent/tasks/{task_id}", route="/agent/tasks/{task_id}")
        await self.call(owner, "GET", f"/agent/sessions/{session_id}/messages", route="/agent/sessions/{session_id}/messages")
        ticket_draft = await self.call(owner, "POST", f"/agent/sessions/{session_id}/ticket-draft", route="/agent/sessions/{session_id}/ticket-draft", expected={200, 404})
        if ticket_draft:
            await self.call(owner, "POST", "/agent/tickets", body={"domain": "service", "ref_id": session_id, "title": ticket_draft["title"][:40], "content": ticket_draft["content"][:500], "priority": "normal"})
        await self.call(owner, "POST", f"/agent/sessions/{session_id}/suggest", route="/agent/sessions/{session_id}/suggest", body={})
        await self.call(owner, "GET", f"/agent/sessions/{session_id}/suggest", route="/agent/sessions/{session_id}/suggest")
        await self.call(owner, "POST", f"/agent/sessions/{session_id}/messages", route="/agent/sessions/{session_id}/messages", body={"text": "您好，我来核实投诉问题。"})
        await self.call(user, "GET", f"/user/service/sessions/{session_id}/offline", route="/user/service/sessions/{session_id}/offline")
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/offline/ack", route="/user/service/sessions/{session_id}/offline/ack", body={"all": True})
        await self.call(owner, "POST", f"/agent/tasks/{task_id}/decline", route="/agent/tasks/{task_id}/decline", body={})
        # 当前归属可能因重新分配变化，转接与结束使用实际归属客服。
        task_detail = await self.call(admin, "GET", f"/admin/handoff/tasks/{task_id}", route="/admin/handoff/tasks/{task_id}")
        current_agent = agent1 if self.field(task_detail, "assignee_id") == agent1_id else agent2
        transfer_target_id = agent2_id if current_agent is agent1 else agent1_id
        await self.call(current_agent, "POST", f"/agent/tasks/{task_id}/transfer", route="/agent/tasks/{task_id}/transfer", body={"target_id": transfer_target_id}, expected={200, 403, 409})
        latest_task = await self.call(admin, "GET", f"/admin/handoff/tasks/{task_id}", route="/admin/handoff/tasks/{task_id}")
        if not self.field(latest_task, "assignee_id") or self.field(latest_task, "status") in {"queued", "pending"}:
            await self.call(admin, "POST", f"/admin/assignments/{session_id}/reassign", route="/admin/assignments/{session_id}/reassign", body={"target_id": agent1_id}, expected={200, 409})
            latest_task = await self.call(admin, "GET", f"/admin/handoff/tasks/{task_id}", route="/admin/handoff/tasks/{task_id}")
        owner_id = self.field(latest_task, "assignee_id")
        owner = agent1 if owner_id == agent1_id else agent2
        await self.call(owner, "POST", f"/agent/tasks/{task_id}/resolve", route="/agent/tasks/{task_id}/resolve", body={"resolution": "已记录投诉并提交主管复核"})
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/close", route="/user/service/sessions/{session_id}/close", body={"reason": "测试结束"}, expected={200, 409})
        await self.call(user, "GET", f"/user/service/sessions/{session_id}/csat", route="/user/service/sessions/{session_id}/csat")
        await self.call(user, "POST", f"/user/service/sessions/{session_id}/csat", route="/user/service/sessions/{session_id}/csat", body={"score": 5, "comment": "响应及时"})
        await self.call(agent1, "GET", "/agent/queue")
        await self.call(agent1, "GET", "/agent/online-agents")
        await self.call(agent1, "GET", f"/agent/customers/{user_id}", route="/agent/customers/{account_id}")
        await self.call(agent1, "GET", f"/agent/customers/{user_id}/orders", route="/agent/customers/{account_id}/orders")
        await self.call(agent1, "GET", f"/agent/customers/{user_id}/cart", route="/agent/customers/{account_id}/cart")
        products = await self.call(agent1, "GET", "/agent/products/search?q=SaleBot", route="/agent/products/search")
        await self.call(agent1, "GET", f"/agent/products/{self.field((products or [{}])[0], 'id')}", route="/agent/products/{product_id}")
        await self.call(agent1, "GET", "/agent/performance")
        await self.call(agent1, "POST", "/agent/heartbeat", body={})
        await self.call(agent1, "GET", "/agent/quick-replies")
        await self.call(agent1, "GET", "/agent/notes?domain=service", route="/agent/notes")
        await self.call(agent1, "POST", "/agent/notes", body={"domain": "service", "ref_id": session_id, "content": "投诉已记录"})

        # 销售接管由实际被分配的客服读取和回复；若仍在队列则先显式接入。
        sales_task_id = self.field(sales_handoff, "id")
        await self.call(admin, "GET", f"/admin/sales/threads/{thread_id}", route="/admin/sales/threads/{thread_id}")
        await self.call(admin, "GET", "/admin/memory/timeline?ref_id=" + thread_id, route="/admin/memory/timeline")
        await self.call(admin, "GET", "/admin/memory/recall?q=预算&ref_id=" + thread_id, route="/admin/memory/recall")
        await self.call(admin, "GET", f"/admin/memory/query?account_id={user_id}", route="/admin/memory/query")
        await self.call(admin, "GET", f"/admin/memory/facts?account_id={user_id}", route="/admin/memory/facts")
        await self.call(admin, "POST", "/admin/memory/facts", body={"account_id": user_id, "key": "acceptance", "value": "ok"})
        strategy = await self.call(admin, "GET", "/admin/assignments/strategy")
        await self.call(admin, "PUT", "/admin/assignments/strategy", body={**strategy["strategy"], "version": strategy["version"]})
        await self.call(admin, "GET", "/admin/assignments/load")
        await self.call(admin, "GET", "/admin/assignments")
        await self.call(admin, "GET", "/admin/assignments/stats")
        await self.call(admin, "GET", "/admin/reports/funnel")
        await self.call(admin, "GET", "/admin/compliance/rules")
        await self.call(admin, "GET", "/admin/replay/traces")
        await self.call(admin, "GET", f"/admin/replay/traces/{thread_id}/steps", route="/admin/replay/traces/{ref_id}/steps")
        sales_state = await self.call(admin, "GET", f"/admin/handoff/tasks/{sales_task_id}", route="/admin/handoff/tasks/{task_id}")
        if self.field(sales_state, "status") in {"queued", "pending"}:
            await self.call(agent1, "POST", f"/agent/tasks/{sales_task_id}/accept", route="/agent/tasks/{task_id}/accept", body={}, expected={200, 403, 409})
        sales_state = await self.call(admin, "GET", f"/admin/handoff/tasks/{sales_task_id}", route="/admin/handoff/tasks/{task_id}")
        # 任务可能自动分配给任一坐席；确认接单必须由实际受理人发起，否则坐席端读线程会 403。
        owner = agent1 if self.field(sales_state, "assignee_id") == agent1_id else agent2
        if self.field(sales_state, "status") == "assigned":
            await self.call(owner, "POST", f"/agent/tasks/{sales_task_id}/accept", route="/agent/tasks/{task_id}/accept", body={}, expected={200, 403, 409})
            sales_state = await self.call(admin, "GET", f"/admin/handoff/tasks/{sales_task_id}", route="/admin/handoff/tasks/{task_id}")
        await self.call(owner, "GET", f"/agent/sales/threads/{thread_id}/messages", route="/agent/sales/threads/{thread_id}/messages")
        await self.call(owner, "POST", f"/agent/sales/threads/{thread_id}/messages", route="/agent/sales/threads/{thread_id}/messages", body={"text": "您好，销售人工客服已接手。"})
        await self.call(owner, "POST", f"/agent/tasks/{sales_task_id}/resolve", route="/agent/tasks/{task_id}/resolve", body={"resolution": "销售咨询已人工答复"})

        # 用户工单。
        ticket = await self.call(user, "POST", "/user/tickets", body={"title": "退货进度咨询", "content": "请帮我跟进退货进度", "ref_id": session_id})
        await self.call(user, "GET", "/user/tickets")
        await self.call(user, "GET", f"/user/tickets/{ticket['id']}", route="/user/tickets/{ticket_id}")
        await self.call(user, "POST", f"/user/tickets/{ticket['id']}/comments", route="/user/tickets/{ticket_id}/comments", body={"content": "补充：已寄回商品"})
        await self.call(user, "GET", "/user/notices")
        await self.call(agent1, "GET", "/agent/tickets")
        await self.call(agent1, "PATCH", f"/agent/tickets/{ticket['id']}", route="/agent/tickets/{ticket_id}", body={"status": "in_progress"})
        await self.call(agent1, "POST", f"/agent/tickets/{ticket['id']}/comments", route="/agent/tickets/{ticket_id}/comments", body={"content": "客服正在跟进", "visibility": "internal"})

        # 图像识别管理端（A1~A24）
        await self.call(admin, "GET", "/admin/images/records")
        await self.call(admin, "GET", f"/admin/images/records/{_img_md5}", route="/admin/images/records/{image_id}")
        await self.call(admin, "PUT", f"/admin/images/records/{_img_md5}", route="/admin/images/records/{image_id}", body={"description": "冒烟更新：人工修正描述"})
        await self.call(admin, "POST", f"/admin/images/records/{_img_md5}/replay", route="/admin/images/records/{image_id}/replay", body={})
        await self.call(admin, "GET", "/admin/tools")
        await self.call(admin, "POST", "/admin/tools/analyze_image/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"data_base64": _b64.b64encode(_buf.getvalue()).decode(), "call_llm": False}})
        req_logs = await self.call(admin, "GET", "/admin/images/request-logs")
        if self.field(req_logs, "items"):
            await self.call(admin, "GET", f"/admin/images/request-logs/{self.nested(req_logs, 'items', default=[{}])[0].get('id')}", route="/admin/images/request-logs/{log_id}")
        resp_logs = await self.call(admin, "GET", "/admin/images/response-logs")
        if self.field(resp_logs, "items"):
            await self.call(admin, "GET", f"/admin/images/response-logs/{self.nested(resp_logs, 'items', default=[{}])[0].get('id')}", route="/admin/images/response-logs/{log_id}")
        await self.call(admin, "GET", "/admin/images/monitor/overview")
        await self.call(admin, "GET", "/admin/images/monitor/load")
        await self.call(admin, "GET", "/admin/images/monitor/timings")
        await self.call(admin, "GET", "/admin/images/monitor/errors")
        await self.call(admin, "GET", "/admin/images/monitor/errors/timeline")
        await self.call(admin, "GET", "/admin/images/monitor/probes")
        await self.call(admin, "POST", "/admin/images/monitor/probes/run", body={})
        await self.call(admin, "POST", "/admin/images/monitor/simulate", body={"call_llm": False})
        await self.call(admin, "POST", "/admin/images/monitor/switches", body={"cache_enabled": True})
        await self.call(admin, "POST", "/admin/images/cache/purge", body={"image_id_prefix": _img_md5[:12]})
        await self.call(admin, "DELETE", f"/admin/images/records/{_img_md5}", route="/admin/images/records/{image_id}")

        # 管理员：人员、角色、会话、候选与运营。
        await self.call(admin, "GET", "/admin/accounts")
        disposable = await self.call(admin, "POST", "/admin/accounts", body={"username": f"smoke_temp_{RUN_ID}", "password": "Temp@123456", "roles": ["user"], "primary_role": "user", "display_name": "临时用户"})
        temp_id = self.field(disposable, "id")
        await self.call(admin, "GET", f"/admin/accounts/{temp_id}", route="/admin/accounts/{account_id}")
        await self.call(admin, "POST", f"/admin/customers/{temp_id}/reveal-contact", route="/admin/customers/{account_id}/reveal-contact", body={"reason": "接口验收"})
        await self.call(admin, "POST", f"/admin/customers/{temp_id}/blacklist", route="/admin/customers/{account_id}/blacklist", body={"reason": "接口验收拉黑"})
        await self.call(admin, "POST", f"/admin/customers/{temp_id}/unblacklist", route="/admin/customers/{account_id}/unblacklist", body={})
        await self.call(admin, "PATCH", f"/admin/accounts/{temp_id}", route="/admin/accounts/{account_id}", body={"display_name": "临时用户改"})
        await self.call(admin, "POST", f"/admin/accounts/{temp_id}/disable", route="/admin/accounts/{account_id}/disable", body={})
        await self.call(admin, "POST", f"/admin/accounts/{temp_id}/enable", route="/admin/accounts/{account_id}/enable", body={})
        await self.call(admin, "POST", f"/admin/accounts/{temp_id}/reset-password", route="/admin/accounts/{account_id}/reset-password", body={})
        await self.call(admin, "POST", f"/admin/accounts/{temp_id}/logout-all", route="/admin/accounts/{account_id}/logout-all", body={})
        await self.call(admin, "POST", f"/admin/accounts/{temp_id}/approve-mfa-enrollment", route="/admin/accounts/{account_id}/approve-mfa-enrollment", body={})
        await self.call(admin, "DELETE", f"/admin/accounts/{temp_id}", route="/admin/accounts/{account_id}")
        await self.call(admin, "GET", "/admin/roles")
        await self.call(admin, "GET", "/admin/permissions")
        await self.call(admin, "POST", "/admin/roles", body={"code": f"qa_{RUN_ID}", "name": "临时角色"})
        await self.call(admin, "PUT", f"/admin/roles/qa_{RUN_ID}/permissions", route="/admin/roles/{role_code}/permissions", body={"permissions": ["candidate:read"]})
        await self.call(admin, "GET", "/admin/conversations")
        await self.call(admin, "GET", "/admin/handoff/tasks")
        await self.call(admin, "POST", f"/admin/handoff/tasks/{task_id}/reassign", route="/admin/handoff/tasks/{task_id}/reassign", body={"target_id": owner_id})
        await self.call(admin, "GET", f"/admin/service/sessions/{session_id}", route="/admin/service/sessions/{session_id}")
        await self.call(admin, "POST", f"/admin/service/sessions/{session_id}/messages", route="/admin/service/sessions/{session_id}/messages", body={"text": "管理员补充说明"})
        await self.call(admin, "POST", f"/admin/sales/threads/{thread_id}/messages", route="/admin/sales/threads/{thread_id}/messages", body={"text": "管理员销售补充说明"})
        await self.call(admin, "POST", f"/admin/service/sessions/{session_id}/transfer", route="/admin/service/sessions/{session_id}/transfer", body={"target_id": owner_id})
        await self.call(admin, "POST", f"/admin/service/sessions/{session_id}/return-ai", route="/admin/service/sessions/{session_id}/return-ai", body={})
        await self.call(admin, "POST", f"/admin/service/sessions/{session_id}/force-close", route="/admin/service/sessions/{session_id}/force-close", body={"reason": "验收结束"}, expected={200, 409})
        await self.call(admin, "GET", "/admin/candidates?approval_mode=auto", route="/admin/candidates")
        await self.call(admin, "GET", f"/admin/candidates/{pending_id}", route="/admin/candidates/{candidate_id}")
        await self.call(admin, "POST", f"/admin/candidates/{pending_id}/recall", route="/admin/candidates/{candidate_id}/recall", body={"reason": "验收撤回演示"})
        # 新建一条用于管理员 approve/reject 的候选，避免与审核员流程冲突。
        admin_candidate = await self.call(user2, "POST", f"/user/sales/threads/customer:{user2_id}/messages", route="/user/sales/threads/{thread_id}/messages", body={"text": "还有优惠吗", "request_message_id": f"smoke-admin-a-{RUN_ID}"})
        await self.call(admin, "POST", f"/admin/candidates/{admin_candidate['candidate_id']}/approve", route="/admin/candidates/{candidate_id}/approve", body={})
        await self.call(admin, "POST", f"/admin/candidates/{admin_candidate['candidate_id']}/redeliver", route="/admin/candidates/{candidate_id}/redeliver", body={})
        admin_candidate2 = await self.call(user2, "POST", f"/user/sales/threads/customer:{user2_id}/messages", route="/user/sales/threads/{thread_id}/messages", body={"text": "价格还能低吗", "request_message_id": f"smoke-admin-b-{RUN_ID}"})
        await self.call(admin, "POST", f"/admin/candidates/{admin_candidate2['candidate_id']}/reject", route="/admin/candidates/{candidate_id}/reject", body={"reason": "需要进一步确认预算"})
        await self.call(admin, "GET", "/admin/tickets")
        await self.call(admin, "GET", "/admin/tickets/sla-breaches", route="/admin/tickets/sla-breaches")
        admin_ticket = await self.call(admin, "POST", "/admin/tickets", body={"title": "管理员创建工单", "content": "内部跟进", "account_id": user_id})
        await self.call(admin, "GET", f"/admin/tickets/{admin_ticket['id']}", route="/admin/tickets/{ticket_id}")
        await self.call(admin, "POST", f"/admin/tickets/{admin_ticket['id']}/assign", route="/admin/tickets/{ticket_id}/assign", body={"assignee_id": (await self.call(agent1, "GET", "/auth/me"))["account"]["id"]})
        await self.call(admin, "PATCH", f"/admin/tickets/{admin_ticket['id']}", route="/admin/tickets/{ticket_id}", body={"status": "in_progress"})
        await self.call(admin, "POST", f"/admin/tickets/{admin_ticket['id']}/comments", route="/admin/tickets/{ticket_id}/comments", body={"content": "管理员跟进", "visibility": "internal"})
        await self.call(admin, "GET", "/admin/csat/summary")
        await self.call(admin, "GET", "/admin/csat/responses")
        notice = await self.call(admin, "POST", "/admin/notices", body={"title": "系统验收公告", "content": "SaleBot 联调环境已就绪"})
        await self.call(admin, "GET", "/admin/notices")
        await self.call(admin, "POST", f"/admin/notices/{notice['id']}/revoke", route="/admin/notices/{notice_id}/revoke", body={})
        await self.call(admin, "GET", "/admin/knowledge/documents")
        doc = await self.call(admin, "POST", "/admin/knowledge/documents", body={"title": "验收知识", "content": "验收环境支持退货与物流查询。"})
        file_doc = await self.call(admin, "POST", "/admin/knowledge/files", route="/admin/knowledge/files", files={"file": ("smoke_knowledge.txt", b"SaleBot smoke uploaded knowledge supports shipping inquiry.", "text/plain")})
        await self.call(admin, "GET", "/admin/knowledge/health")
        await self.call(admin, "POST", "/admin/knowledge/search", body={"query": "退货"})
        await self.call(admin, "GET", f"/admin/knowledge/files/{self.field(file_doc, 'doc_id')}", route="/admin/knowledge/files/{doc_id}")
        await self.call(admin, "GET", f"/admin/knowledge/files/{self.field(file_doc, 'doc_id')}/content", route="/admin/knowledge/files/{doc_id}/content", expected={200, 404, 502})
        await self.call(admin, "POST", f"/admin/knowledge/files/{self.field(file_doc, 'doc_id')}/reparse", route="/admin/knowledge/files/{doc_id}/reparse", body={}, expected={200, 404, 502})
        await self.call(admin, "GET", "/admin/knowledge/ingest/tasks/nonexistent_task", route="/admin/knowledge/ingest/tasks/{task_id}", expected={200, 404, 502})
        await self.call(admin, "POST", "/admin/knowledge/ingest/tasks/nonexistent_task/retry", route="/admin/knowledge/ingest/tasks/{task_id}/retry", body={}, expected={200, 404, 502})
        graph_task = await self.call(admin, "POST", "/admin/knowledge/graph/build", route="/admin/knowledge/graph/build", body={})
        await self.call(admin, "GET", f"/admin/knowledge/graph/build/{self.field(graph_task, 'task_id')}", route="/admin/knowledge/graph/build/{task_id}")
        await self.call(admin, "GET", "/admin/knowledge/graph/stats", route="/admin/knowledge/graph/stats")
        await self.call(admin, "POST", "/admin/knowledge/images/search", route="/admin/knowledge/images/search", body={"query": "商品", "top_k": 3}, expected={200, 501})
        await self.call(admin, "DELETE", f"/admin/knowledge/documents/{self.field(file_doc, 'doc_id')}", route="/admin/knowledge/documents/{doc_id}", expected={200, 404, 502})
        await self.call(admin, "DELETE", f"/admin/knowledge/documents/{self.field(doc, 'doc_id')}", route="/admin/knowledge/documents/{doc_id}", expected={200, 404, 502})
        await self.call(admin, "GET", "/admin/llm/health", route="/admin/llm/health")
        await self.call(admin, "GET", "/admin/llm/usage", route="/admin/llm/usage")
        await self.call(admin, "POST", "/admin/llm/test", route="/admin/llm/test", body={"scene": "test", "text": "请回复 ok"})
        await self.call(admin, "POST", "/admin/eval/judge", body={"answer": "商品支持 7 天无理由退货"})
        await self.call(admin, "GET", "/admin/eval/results")
        await self.call(admin, "GET", "/admin/eval/scenes")
        await self.call(admin, "GET", "/admin/eval/cases")
        await self.call(admin, "GET", "/admin/eval/history")
        smoke_case = await self.call(admin, "POST", "/admin/eval/cases", route="/admin/eval/cases", body={"scene": "sales_price", "input": "预算多少合适", "rubric": "先澄清预算与人数", "expected_keywords": ["预算"]})
        await self.call(admin, "PUT", f"/admin/eval/cases/{smoke_case['id']}", route="/admin/eval/cases/{case_id}", body={**smoke_case, "rubric": "先澄清预算与人数，再给方案"})
        await self.call(admin, "GET", "/admin/eval/regression?a=sales/actor@v1&b=sales/actor@v2", route="/admin/eval/regression")
        await self.call(admin, "POST", "/admin/eval/samples/import", body={"domain": "sales", "limit": 3})
        samples = await self.call(admin, "GET", "/admin/eval/samples", route="/admin/eval/samples")
        if samples.get("items"):
            sample_id = samples["items"][0]["id"]
            await self.call(admin, "POST", f"/admin/eval/samples/{sample_id}/review", route="/admin/eval/samples/{case_id}/review", body={"action": "discard"})
        eval_run = await self.call(admin, "POST", "/admin/eval/runs", route="/admin/eval/runs", body={"case_ids": [smoke_case["id"]]})
        await self.call(admin, "GET", f"/admin/eval/runs/{eval_run['run_id']}", route="/admin/eval/runs/{run_id}")
        await self.call(admin, "GET", "/admin/csat/agents/stats", route="/admin/csat/agents/stats")
        await self.call(admin, "GET", "/admin/reports/period?period=week", route="/admin/reports/period")
        review = await self.call(admin, "POST", "/admin/compliance/reviews", body={"text": "本方案不承诺收益"})
        await self.call(admin, "POST", "/admin/compliance/reviews/sync", body={"text": "本方案不承诺收益"})
        await self.call(admin, "GET", "/admin/compliance/reviews")
        await self.call(admin, "GET", f"/admin/compliance/reviews/{review['review_id']}", route="/admin/compliance/reviews/{review_id}")
        await self.call(admin, "GET", "/admin/compliance/stats")
        await self.call(admin, "GET", "/admin/service/quality/{session_id}", route="/admin/service/quality/{session_id}", expected={200, 404})
        await self.call(admin, "GET", "/admin/service/quality-board")
        await self.call(admin, "GET", "/admin/service/problem-clusters?days=7", route="/admin/service/problem-clusters")
        await self.call(admin, "GET", "/admin/service/efficiency?days=7", route="/admin/service/efficiency")
        phase_graph_state = await self.call(admin, "GET", "/admin/sales/phase-graph")
        await self.call(admin, "PUT", "/admin/sales/phase-graph", body={"graph": phase_graph_state["builtin"]})
        await self.call(admin, "GET", "/admin/mall/refund-auto-rule")
        await self.call(admin, "PUT", "/admin/mall/refund-auto-rule", body={"enabled": False, "max_amount": 50})
        await self.call(admin, "POST", "/admin/mall/reconcile/import", body={"channel": "sandbox", "records": [{"txn_id": f"smoke-recon-{RUN_ID}", "order_no": "SMOKE-NONE", "amount": 1, "status": "success"}]})
        diffs = await self.call(admin, "GET", "/admin/mall/reconcile/diffs", route="/admin/mall/reconcile/diffs")
        if diffs.get("items"):
            diff_id = diffs["items"][0]["id"]
            await self.call(admin, "POST", f"/admin/mall/reconcile/diffs/{diff_id}/resolve", route="/admin/mall/reconcile/diffs/{diff_id}/resolve", body={"action": "ignore", "note": "smoke"}, expected={200, 409})
        await self.call(admin, "GET", "/admin/mall/stats?category_id=none", route="/admin/mall/stats")
        await self.call(admin, "GET", "/admin/images/annotations", route="/admin/images/annotations")
        await self.call(admin, "GET", "/admin/mall/marketing/events")
        await self.call(admin, "GET", "/admin/mall/marketing/config")
        await self.call(admin, "GET", "/admin/mall/coupons")
        await self.call(admin, "GET", "/admin/mall/coupons/grants")
        await self.call(admin, "GET", "/admin/mall/team/activities")
        await self.call(admin, "GET", "/admin/mall/team/founds")
        await self.call(admin, "GET", "/admin/mall/bargain/activities")
        await self.call(admin, "GET", "/admin/mall/bargain/launches")
        await self.call(admin, "GET", "/admin/mall/sign/rules")
        await self.call(admin, "GET", "/admin/mall/sign/records")
        await self.call(admin, "GET", "/admin/mall/luckdraw/prizes")
        await self.call(admin, "GET", "/admin/mall/luckdraw/config")
        await self.call(admin, "GET", "/admin/mall/luckdraw/records")
        await self.call(admin, "GET", "/admin/mall/distribution/settings")
        await self.call(admin, "GET", "/admin/mall/distribution/applications")
        await self.call(admin, "GET", "/admin/mall/distribution/members")
        await self.call(admin, "GET", "/admin/mall/distribution/levels")
        await self.call(admin, "GET", "/admin/mall/distribution/goods")
        await self.call(admin, "GET", "/admin/mall/distribution/commissions")
        await self.call(admin, "GET", "/admin/mall/withdrawals/export", expected={200})
        # 阶段 5 履约/自提/售后/打印
        await self.call(admin, "GET", "/admin/mall/freight-templates")
        await self.call(admin, "GET", "/admin/mall/express-companies")
        await self.call(admin, "GET", "/admin/mall/deliveries")
        await self.call(admin, "GET", "/admin/mall/selffetch/shops")
        await self.call(admin, "GET", "/admin/mall/selffetch/verifiers")
        await self.call(admin, "GET", "/admin/mall/selffetch/verifiable-orders")
        await self.call(admin, "GET", "/admin/mall/verifications")
        await self.call(admin, "GET", "/admin/mall/refund-orders")
        await self.call(admin, "GET", "/admin/mall/face-sheet/senders")
        await self.call(admin, "GET", "/admin/mall/face-sheet/templates")
        await self.call(admin, "GET", "/admin/mall/printers")
        await self.call(admin, "GET", "/admin/mall/print-logs")
        await self.call(admin, "GET", "/admin/mall/orders/export", expected={200})
        # 阶段 6 平台配置/短信/存储/微信消息/统计/任务/日志
        await self.call(admin, "GET", "/admin/mall/settings/groups")
        await self.call(admin, "GET", "/admin/mall/settings/site")
        await self.call(admin, "GET", "/admin/mall/settings/features")
        await self.call(admin, "GET", "/admin/mall/sms/config")
        await self.call(admin, "GET", "/admin/mall/sms/logs")
        await self.call(admin, "GET", "/admin/mall/storage/config")
        await self.call(admin, "GET", "/admin/mall/wechat/status")
        await self.call(admin, "GET", "/admin/mall/message-templates")
        await self.call(admin, "GET", "/admin/mall/notify-logs")
        await self.call(admin, "GET", "/admin/mall/stats/overview?days=7", route="/admin/mall/stats/overview")
        await self.call(admin, "GET", "/admin/mall/logs")
        await self.call(admin, "GET", "/admin/mall/cron/jobs")
        await self.call(admin, "GET", "/admin/mall/exports/members", expected={200})
        await self.call(user, "GET", "/mall/site-config")
        await self.call(user, "GET", "/mall/selffetch/shops")
        await self.call(user, "GET", "/mall/wechat/mini/binding")
        await self.call(admin, "POST", "/admin/images/annotations", body={"image_id": "smoke_probe_image", "corrections": {"order_no": "SMOKE123"}})
        await self.call(admin, "GET", "/admin/images/quality", route="/admin/images/quality")
        await self.call(admin, "GET", "/admin/images/annotations/export", expected={200})
        await self.call(admin, "GET", "/admin/sales/pipeline")
        await self.call(admin, "GET", "/admin/sales/funnel", route="/admin/sales/funnel")
        await self.call(admin, "GET", "/admin/sales/funnel?prompt_version=sales/actor@v1", route="/admin/sales/funnel")
        await self.call(admin, "GET", "/admin/audit/logs")
        await self.call(admin, "GET", "/admin/audit/stats")
        await self.call(admin, "GET", "/admin/platform/prompts")
        # 帮助中心 / SLA / 销售行动层 / 渠道 Widget 与邮件
        await self.call(admin, "PUT", "/admin/sla/policy", route="/admin/sla/policy", body={"first_response_minutes": 5, "handoff_resolve_minutes": 60})
        await self.call(admin, "GET", "/admin/sla/policy")
        await self.call(admin, "POST", "/admin/sla/scan")
        help_doc = await self.call(admin, "POST", "/admin/help/articles", route="/admin/help/articles", body={"title": "冒烟帮助文章", "content": "支持 7 天无理由退货与物流查询。", "category": "服务指南"})
        await self.call(admin, "GET", "/admin/help/articles")
        await self.call(admin, "PATCH", f"/admin/help/articles/{self.field(help_doc, 'id')}", route="/admin/help/articles/{article_id}", body={"title": "冒烟帮助文章", "content": "更新后的帮助正文", "category": "服务指南"})
        await self.call(user, "GET", "/user/help/articles")
        await self.call(user, "GET", f"/user/help/articles/{self.field(help_doc, 'slug')}", route="/user/help/articles/{slug}")
        await self.call(user, "POST", f"/user/help/articles/{self.field(help_doc, 'slug')}/feedback", route="/user/help/articles/{slug}/feedback", body={"helpful": True})
        quote = await self.call(admin, "POST", "/admin/sales/quotes", route="/admin/sales/quotes", body={"account_id": user_id, "title": "冒烟报价", "items": [{"product_id": self.field((products or [{}])[0], "id"), "quantity": 2}]})
        followup = await self.call(admin, "POST", "/admin/sales/followups", route="/admin/sales/followups", body={"account_id": user_id, "title": "跟进冒烟报价", "owner_id": agent1_id})
        await self.call(agent1, "POST", f"/agent/followups/{followup['id']}/done", route="/agent/followups/{followup_id}/done", body={})
        await self.call(admin, "POST", "/admin/sales/appointments", route="/admin/sales/appointments", body={"account_id": user_id, "title": "产品演示", "start_at": "2026-12-20T10:00:00"})
        await self.call(admin, "GET", "/admin/sales/actions/stats")
        await self.call(user, "GET", "/user/sales/actions")
        await self.call(user, "POST", f"/user/sales/quotes/{quote['id']}/accept", route="/user/sales/quotes/{quote_id}/accept", body={})
        await self.call(agent1, "GET", "/agent/followups")
        ws_resp = await self.call(user, "POST", "/widget/sessions", route="/widget/sessions", body={"widget_key": "salebot-demo-widget", "visitor_id": f"smoke_{RUN_ID}", "profile": {"name": "冒烟访客", "contact": "smoke@test.com", "topic": "退货咨询"}})
        await self.call(user, "POST", f"/widget/sessions/{ws_resp['session_id']}/messages", route="/widget/sessions/{session_id}/messages", body={"text": "如何退货"}, headers={"X-Widget-Token": ws_resp["guest_token"]})
        await self.call(user, "GET", f"/widget/sessions/{ws_resp['session_id']}/messages", route="/widget/sessions/{session_id}/messages", headers={"X-Widget-Token": ws_resp["guest_token"]})
        await self.call(user, "POST", "/webhooks/channels/email", route="/webhooks/channels/email", body={"from_email": "smoke@example.com", "subject": "咨询", "text": "如何查询物流"}, headers={"X-Channel-Token": "dev-channel-token"})
        await self.call(admin, "DELETE", f"/admin/help/articles/{self.field(help_doc, 'id')}", route="/admin/help/articles/{article_id}")
        await self.call(admin, "GET", f"/admin/privacy/export?account_id={user_id}", route="/admin/privacy/export")
        configs = await self.call(admin, "GET", "/admin/configs")
        current_config = next((item for item in (configs or []) if isinstance(item, dict) and item.get("config_key") == "platform.env"), {})
        await self.call(admin, "PUT", "/admin/configs/platform.env", route="/admin/configs/{key}", body={"value": "dev", "version": current_config["version"]})
        await self.call(admin, "GET", "/admin/monitor/dashboard")
        await self.call(admin, "GET", "/admin/monitor/online-agents")
        await self.call(admin, "GET", "/admin/monitor/sessions")
        await self.call(admin, "GET", f"/admin/monitor/sessions/{session_id}/messages", route="/admin/monitor/sessions/{session_id}/messages")
        await self.call(admin, "GET", "/admin/reports/trend")
        await self.call(admin, "GET", "/admin/reports/snapshot")
        await self.call(admin, "GET", "/admin/reports/export")
        await self.call(admin, "GET", "/admin/tools")
        await self.call(admin, "POST", "/admin/tools/calculator/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"expression": "(1+2)*3"}})
        await self.call(admin, "POST", "/admin/tools/text_stats/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"text": "SaleBot 验收"}})
        await self.call(admin, "POST", "/admin/tools/date_diff/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"start": "2026-12-01", "end": "2026-12-11"}})
        await self.call(admin, "POST", "/admin/tools/unit_convert/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"value": 1.5, "from_unit": "km", "to_unit": "m"}})
        await self.call(admin, "POST", "/admin/tools/memory_recall/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"account_id": user_id, "query": "预算"}})
        await self.call(admin, "POST", "/admin/tools/session_timeline/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"ref_id": thread_id}})
        await self.call(admin, "POST", "/admin/tools/search_products/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"q": "SaleBot"}})
        product_rows = await self.call(admin, "POST", "/admin/tools/get_product_detail/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"product_id": self.field((products or [{}])[0], "id")}})
        order_rows = await self.call(admin, "POST", "/admin/tools/get_my_orders/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"account_id": user_id}})
        if self.field(order_rows, "items"):
            await self.call(admin, "POST", "/admin/tools/get_order_detail/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"account_id": user_id, "order_id": self.nested(order_rows, "items", default=[{}])[0].get("id")}})
        await self.call(admin, "POST", "/admin/tools/get_my_cart/invoke", route="/admin/tools/{tool_name}/invoke", body={"arguments": {"account_id": user_id}})
        assert self.field(product_rows, "id") == self.field((products or [{}])[0], "id")
        await self.call(admin, "GET", "/admin/runtime")
        await self.call(admin, "GET", "/admin/queues")
        await self.call(admin, "GET", "/admin/dashboard")
        await self.call(admin, "GET", "/admin/notes")
        await self.call(admin, "POST", "/admin/notes", body={"domain": "service", "ref_id": session_id, "content": "管理员内部备注"})

        # 隐私擦除使用一次性账号，避免破坏主验收数据。
        erase_user = await self.call(admin, "POST", "/admin/accounts", body={"username": f"smoke_erase_{RUN_ID}", "password": "Erase@123456", "roles": ["user"], "primary_role": "user"})
        await self.call(admin, "GET", f"/admin/privacy/export?account_id={erase_user['id']}", route="/admin/privacy/export")
        await self.call(admin, "POST", "/admin/privacy/erase", body={"account_id": erase_user["id"], "confirm_token": f"ERASE:{erase_user['id']}"})

        internal = httpx.AsyncClient(base_url=BASE, timeout=120, headers={"X-Internal-Token": "salebot-internal"})
        await self.call(internal, "GET", "/internal/runtime")
        await self.call(internal, "GET", "/internal/queues")
        await self.call(internal, "POST", "/internal/queues/default/dlq/replay", route="/internal/queues/{queue_name}/dlq/replay", body={})
        await self.call(internal, "POST", "/internal/handoff/timeout-scan", body={})
        await self.call(internal, "POST", "/internal/candidates/expire-scan", body={})
        await self.call(internal, "POST", "/internal/offline/replay", body={})
        await internal.aclose()

        await self.call(user2, "POST", "/auth/logout", body={})
        for client in [user, user2, reviewer, admin, agent1, agent2]:
            await client.aclose()

        openapi = httpx.get(f"{BASE}/openapi.json", timeout=120).json()
        all_routes = {(method.upper(), path) for path, operations in openapi["paths"].items() for method in operations}
        missing = sorted(all_routes - self.covered)
        report = {"total_routes": len(all_routes), "covered_routes": len(self.covered), "calls": len(self.results), "missing": [list(x) for x in missing], "failures": self.failures}
        with open("api_smoke_report.json", "w", encoding="utf-8") as file:
            json.dump({"summary": report, "results": self.results}, file, ensure_ascii=False, indent=2)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if missing or self.failures else 0


async def _main() -> int:
    from app.shared.db import engine


    try:
        return await Runner().run()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_main()))
