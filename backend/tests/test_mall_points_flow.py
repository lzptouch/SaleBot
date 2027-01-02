"""积分流水列表的数据库结构回归测试。"""

from __future__ import annotations

from sqlalchemy import delete, select

from app.bootstrap.models import Account
from app.modules.mall import points
from app.modules.mall.models import MallPointAccount, MallPointFlow
from app.shared.db import SessionLocal
from tests.helpers.mall_phase3 import make_account, tag


async def test_list_point_flows_uses_ledger_columns() -> None:
    account = await make_account("ptflow", "ledger")
    ref_id = f"points-flow-regression-{tag()}"
    try:
        await points.grant(account.id, 25, reason="回归测试", ref_id=ref_id)
        page = await points.list_flows(account.id, page=1, page_size=20)

        assert page["total"] == 1
        assert page["items"][0]["change"] == 25
        assert page["items"][0]["balance_after"] == 25
        assert page["items"][0]["reason"] == "回归测试"
        assert page["items"][0]["ref_id"] == ref_id
        assert page["items"][0]["created_at"] is not None
    finally:
        async with SessionLocal() as db:
            async with db.begin():
                flow = await db.scalar(select(MallPointFlow).where(MallPointFlow.ref_id == ref_id))
                if flow is not None:
                    await db.delete(flow)
                point_account = await db.scalar(
                    select(MallPointAccount).where(MallPointAccount.account_id == account.id)
                )
                if point_account is not None:
                    await db.delete(point_account)
                await db.execute(delete(Account).where(Account.id == account.id))
