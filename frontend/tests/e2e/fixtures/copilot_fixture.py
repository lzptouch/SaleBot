"""Copilot 浏览器测试前置：创建归属 agent01 的已接入客服会话 + 转人工任务。

用法：backend/.venv/binpython tests/e2e/fixtures/copilot_fixture.py（从仓库根目录）
输出：会话 id 写入 /tmp/copilot_session_id.txt（供 17-copilot.spec.ts 读取）。
幂等：若已存在 browser_test 任务则复用并打印现有会话 id。
"""

import asyncio

from sqlalchemy import select

from app.bootstrap.models import Account, HandoffTask, ServiceMessage, ServiceSession
from app.shared.db import SessionLocal, gen_id


async def main() -> None:
    async with SessionLocal() as db:
        existing = await db.scalar(select(HandoffTask).where(HandoffTask.source == "browser_test", HandoffTask.status == "accepted"))
        if existing:
            print(existing.ref_id)
            with open("/tmp/copilot_session_id.txt", "w") as fh:
                fh.write(existing.ref_id)
            return
        agent = await db.scalar(select(Account).where(Account.username == "agent01"))
        session = ServiceSession(id=gen_id("sess"), account_id="acc_copilot_browser", stage="human", status="active", assignee_id=agent.id)
        task = HandoffTask(id=gen_id("ho"), domain="service", ref_id=session.id, account_id=session.account_id, reason="browser_test", status="accepted", source="browser_test", assignee_id=agent.id)
        msgs = [
            ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=1, sender_role="user", sender_id=session.account_id, content="我的订单怎么还没发货"),
            ServiceMessage(id=gen_id("msg"), session_id=session.id, seq=2, sender_role="agent", sender_id=agent.id, content="正在为您核实仓库进度"),
        ]
        session.last_seq = 2
        db.add(session)
        db.add(task)
        db.add_all(msgs)
        await db.commit()
        print(session.id)
        with open("/tmp/copilot_session_id.txt", "w") as fh:
            fh.write(session.id)


if __name__ == "__main__":
    asyncio.run(main())
