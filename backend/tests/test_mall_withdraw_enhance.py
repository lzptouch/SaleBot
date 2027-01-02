"""阶段 4 提现扩展测试：账户加密/脱敏、每日限额、手续费、处理/失败/重试、并发不超提与导出。"""

from __future__ import annotations

import asyncio
import copy

import pytest
from sqlalchemy import select

from app.modules.mall import checkout, member, withdraw
from app.modules.mall.models import MallWithdrawAccount, MallWithdrawLog, MallWithdrawRequest
from app.platform.identity.auth import decrypt_text
from app.shared.db import SessionLocal, engine
from app.shared.errors import DomainError
from tests.helpers.mall_phase3 import cleanup, make_account, tag


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


@pytest.fixture(autouse=True)
async def _restore_withdraw_config():
    original = copy.deepcopy(await withdraw.get_config())
    yield
    await withdraw.save_config(original)


async def _account(balance: str = "1000") -> object:
    account = await make_account("wd", "u")
    await checkout.recharge_balance(account.id, balance)
    await member.set_pay_password(account.id, "123456")
    return account


async def test_accounts_encrypted_masked_default_and_apply_with_saved_account():
    account = await _account("500")
    try:
        first = await withdraw.save_account(
            account.id,
            {"channel": "wechat_qr", "account_info": "张三 6222000011112222", "is_default": True},
        )
        assert first["account_info"] == "张三******2222" and first["is_default"] is True
        async with SessionLocal() as db:
            row = await db.get(MallWithdrawAccount, first["id"])
            assert row.account_info != "张三 6222000011112222"
            assert decrypt_text(row.account_info) == "张三 6222000011112222"
        second = await withdraw.save_account(
            account.id, {"channel": "alipay_qr", "account_info": "李四 alipay@example.com", "is_default": True}
        )
        accounts = await withdraw.list_accounts(account.id)
        by_id = {row["id"]: row for row in accounts}
        assert by_id[first["id"]]["is_default"] is False
        assert by_id[second["id"]]["is_default"] is True
        assert all("6222000011112222" not in row["account_info"] for row in accounts)

        rid = f"wd-acc-{tag()}"
        applied = await withdraw.apply(
            account.id,
            50,
            pay_password="123456",
            channel="manual",
            account_info="should-be-ignored",
            request_id=rid,
            withdraw_account_id=second["id"],
        )
        assert applied["channel"] == "alipay_qr"
        assert applied["withdraw_account_id"] == second["id"]
        assert "alipay@example.com" not in applied["account_info"]
        assert "****" in applied["account_info"]
        # 重复 request_id 幂等：返回同一申请、不重复冻结
        replay = await withdraw.apply(
            account.id,
            50,
            pay_password="123456",
            channel="manual",
            account_info="ignored",
            request_id=rid,
            withdraw_account_id=second["id"],
        )
        assert replay["id"] == applied["id"] and replay["idempotent"] is True
        assert (await checkout.get_balance(account.id))["frozen"] == 50.0
        # 取消后删除保存账户（软删）
        removed = await withdraw.delete_account(account.id, first["id"])
        assert removed["deleted"] is True
        assert all(row["id"] != first["id"] for row in await withdraw.list_accounts(account.id))
    finally:
        await cleanup(account.id)


async def test_daily_limit_fee_min_max_and_cancel_releases_count():
    account = await _account("1000")
    try:
        await withdraw.save_config(
            {"enabled": True, "min_amount": 10, "max_amount": 500, "fee_rate": 0.01, "daily_limit": 2,
             "channels": ["manual", "wechat_qr"], "sandbox_fail_channels": []}
        )
        with pytest.raises(DomainError) as exc:
            await withdraw.apply(account.id, 5, pay_password="123456", channel="manual", account_info="银行卡 1")
        assert exc.value.code == "MALL_WITHDRAW_AMOUNT_INVALID"
        with pytest.raises(DomainError) as exc:
            await withdraw.apply(account.id, 600, pay_password="123456", channel="manual", account_info="银行卡 1")
        assert exc.value.code == "MALL_WITHDRAW_AMOUNT_INVALID"
        with pytest.raises(DomainError) as exc:
            await withdraw.apply(account.id, 60, pay_password="123456", channel="bank", account_info="银行卡 1")
        assert exc.value.status == 422
        rid = f"fee1-{tag()}"
        first = await withdraw.apply(
            account.id, 100, pay_password="123456", channel="manual", account_info="银行卡 6222000011112222",
            request_id=rid,
        )
        assert first["fee_amount"] == 1.0 and first["actual_amount"] == 99.0
        second = await withdraw.apply(
            account.id, 50, pay_password="123456", channel="wechat_qr", account_info="微信 13800000000",
            request_id=f"fee2-{tag()}",
        )
        assert second["fee_amount"] == 0.5 and second["actual_amount"] == 49.5
        with pytest.raises(DomainError) as exc:
            await withdraw.apply(
                account.id, 20, pay_password="123456", channel="manual", account_info="银行卡",
                request_id=f"fee3-{tag()}",
            )
        assert exc.value.code == "MALL_WITHDRAW_DAILY_LIMIT"
        # 重复 request_id 幂等返回原申请（不重复冻结/不占当日次数）
        replay = await withdraw.apply(
            account.id, 100, pay_password="123456", channel="manual", account_info="银行卡 6222000011112222",
            request_id=rid,
        )
        assert replay["id"] == first["id"] and replay["idempotent"] is True
        frozen = (await checkout.get_balance(account.id))["frozen"]
        assert frozen == 150.0
        # 取消一笔后释放当日次数
        await withdraw.cancel(account.id, second["id"])
        third = await withdraw.apply(
            account.id, 20, pay_password="123456", channel="manual", account_info="银行卡",
            request_id=f"fee4-{tag()}",
        )
        assert third["status"] == "pending"
        assert (await checkout.get_balance(account.id))["frozen"] == 120.0
    finally:
        await cleanup(account.id)


async def test_process_fail_retry_sandbox_failure_and_pay_logs():
    account = await _account("500")
    try:
        await withdraw.save_config(
            {"enabled": True, "daily_limit": 0, "channels": ["manual", "wechat_qr"],
             "sandbox_fail_channels": ["wechat_qr"]}
        )
        saved = await withdraw.save_account(
            account.id, {"channel": "wechat_qr", "account_info": "微信 13800000000", "is_default": True}
        )
        request = await withdraw.apply(
            account.id, 100, pay_password="123456", withdraw_account_id=saved["id"],
            request_id=f"proc-{tag()}",
        )
        await withdraw.review(request["id"], "approve", reviewer_id="admin_1", note="ok")
        processing = await withdraw.start_processing(request["id"], operator_id="admin_1")
        assert processing["status"] == "processing"
        assert (await withdraw.start_processing(request["id"], operator_id="admin_1"))["idempotent"] is True
        failed = await withdraw.pay(request["id"], operator_id="admin_1", note="沙箱出款")
        assert failed["status"] == "failed"
        assert "失败" in failed["last_error"]
        assert failed["payout_attempts"] == 1
        # 失败后已解冻
        assert (await checkout.get_balance(account.id))["frozen"] == 0.0
        assert (await checkout.get_balance(account.id))["balance"] == 500.0
        retried = await withdraw.retry(request["id"], operator_id="admin_1", note="重试")
        assert retried["status"] == "approved"
        assert (await checkout.get_balance(account.id))["frozen"] == 100.0
        # 再失败一次走人工 fail 接口
        failed2 = await withdraw.fail(request["id"], operator_id="admin_1", reason="渠道维护")
        assert failed2["status"] == "failed" and failed2["last_error"] == "渠道维护"
        assert (await checkout.get_balance(account.id))["frozen"] == 0.0
        retried2 = await withdraw.retry(request["id"], operator_id="admin_1")
        assert retried2["status"] == "approved"
        # 移除沙箱失败渠道后真实出款成功
        await withdraw.save_config({"sandbox_fail_channels": []})
        paid = await withdraw.pay(request["id"], operator_id="admin_1", note="打款完成")
        assert paid["status"] == "paid"
        assert paid["payment_no"].startswith("PO")
        assert paid["voucher_url"].startswith("sandbox://withdraw/")
        assert (await checkout.get_balance(account.id))["frozen"] == 0.0
        assert (await checkout.get_balance(account.id))["balance"] == 400.0
        replay = await withdraw.pay(request["id"], operator_id="admin_1", note="重复")
        assert replay["idempotent"] is True

        detail = await withdraw.get_request(account.id, request["id"])
        actions = [log["action"] for log in detail["logs"]]
        for expected in ("apply", "approve", "processing", "failed", "retry", "paid"):
            assert expected in actions, actions
        async with SessionLocal() as db:
            count = len(
                (await db.execute(select(MallWithdrawLog).where(MallWithdrawLog.request_id == request["id"]))).scalars().all()
            )
            assert count >= 7
    finally:
        await cleanup(account.id)


async def test_concurrent_withdraw_never_exceeds_balance():
    account = await _account("100")
    try:
        await withdraw.save_config({"enabled": True, "daily_limit": 0, "fee_rate": 0, "min_amount": 1, "max_amount": 1000})
        results = await asyncio.gather(
            *[
                withdraw.apply(
                    account.id, 30, pay_password="123456", channel="manual", account_info="银行卡 6222",
                    request_id=f"cc-{i}-{tag()}",
                )
                for i in range(10)
            ],
            return_exceptions=True,
        )
        wins = [r for r in results if isinstance(r, dict)]
        losers = [r for r in results if isinstance(r, DomainError)]
        assert len(wins) == 3, f"wins={len(wins)} errors={[getattr(e, 'code', str(e)) for e in losers]}"
        assert all(e.code == "MALL_BALANCE_NOT_ENOUGH" for e in losers)
        balance = await checkout.get_balance(account.id)
        assert balance["frozen"] == 90.0 and balance["balance"] == 100.0
        async with SessionLocal() as db:
            rows = (
                await db.execute(select(MallWithdrawRequest).where(MallWithdrawRequest.account_id == account.id))
            ).scalars().all()
            assert len(rows) == 3
    finally:
        await cleanup(account.id)


async def test_export_csv_masks_account_and_includes_status():
    account = await _account("500")
    other = await _account("10")
    try:
        await withdraw.save_config({"enabled": True, "daily_limit": 0, "channels": ["manual"]})
        request = await withdraw.apply(
            account.id, 50, pay_password="123456", channel="manual", account_info="招商银行 6222000011112222",
            request_id=f"csv-{tag()}",
        )
        await withdraw.review(request["id"], "approve", reviewer_id="admin_1")
        csv_text = await withdraw.export_csv()
        assert request["withdraw_no"] in csv_text
        assert "6222000011112222" not in csv_text
        assert "提现单号" in csv_text and "approved" in csv_text
        # 越权读取详情
        with pytest.raises(DomainError) as exc:
            await withdraw.get_request(other.id, request["id"])
        assert exc.value.status == 404
        admin_detail = await withdraw.get_request("", request["id"], admin_view=True)
        assert admin_detail["withdraw_no"] == request["withdraw_no"]
    finally:
        await cleanup(account.id, other.id)
