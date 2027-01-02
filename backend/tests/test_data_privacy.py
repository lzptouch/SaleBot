"""隐私同意回执、数据导出完整性与跨存储擦除集成测试。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from app.bootstrap.models import Order, OrderItem
from app.modules.mall.models import (
    AccountBalance,
    MallAccountLog,
    MallAddress,
    MallAfterSaleLog,
    MallBargainKnife,
    MallBargainLaunch,
    MallDelivery,
    MallDistributionApply,
    MallDistributionMember,
    MallDistributionRelation,
    MallFavorite,
    MallLuckdrawRecord,
    MallMemberProfile,
    MallNotifyLog,
    MallOrderLog,
    MallPointAccount,
    MallPointFlow,
    MallRefundOrder,
    MallRefundRequest,
    MallReview,
    MallReviewImage,
    MallSignRecord,
    MallSmsLog,
    MallTeamFollow,
    MallUserAuth,
    MallUserCoupon,
    MallWithdrawAccount,
    MallWithdrawLog,
    MallWithdrawRequest,
    Payment,
    UserMessage,
)
from app.modules.sales.models import SalesAppointment, SalesFollowUp, SalesQuote
from app.modules.service.models import (
    AgentSessionHistory,
    AssignmentRecord,
    CsatResponse,
    CsatSummary,
    HandoffEvent,
    HandoffTask,
    QueueEntry,
    ServiceSession,
    Ticket,
    TicketComment,
)
from app.modules.vision.models import ImageAnalysis
from app.platform.identity.auth import encrypt_text
from app.platform.identity.models import (
    Account,
    MobileRefreshToken,
    PrivacyConsentReceipt,
)
from app.platform.privacy.erase import erase_account_data
from app.platform.privacy.export import export_account_data
from app.platform.push.models import MobileDevice, MobileNotificationPreference, MobilePushDelivery
from app.shared.db import SessionLocal, gen_id, utcnow
from app.shared.mongo import collection
from app.shared.redis_client import redis_client
from tests.helpers.mobile_auth import bearer, client, mobile_login, response_data, temp_account


def test_data_classification_manifest_covers_all_tables_and_collections():
    from scripts.check_data_classification import validate

    assert validate() == []


@pytest.mark.asyncio
async def test_mobile_privacy_consent_endpoint_records_receipt():
    async with temp_account() as user, client() as http_client:
        initial = response_data(await mobile_login(http_client, user))
        headers = bearer(initial["access_token"])
        payload = {
            "install_id": user["device_id"],
            "version": "2027-01-01-v2",
            "accepted_at": "2027-01-02T10:00:00Z",
            "source": "mobile",
        }
        try:
            wrong = await http_client.post(
                "/api/v1/mobile/privacy-consent",
                headers=headers,
                json={**payload, "install_id": "wrong-install"},
            )
            assert wrong.status_code == 403
            first = await http_client.post("/api/v1/mobile/privacy-consent", headers=headers, json=payload)
            assert first.status_code == 200, first.text
            assert response_data(first)["version"] == "2027-01-01-v2"
            replay = await http_client.post(
                "/api/v1/mobile/privacy-consent",
                headers=headers,
                json={**payload, "accepted_at": "2027-01-03T10:00:00Z"},
            )
            assert replay.status_code == 200, replay.text
            async with SessionLocal() as db:
                count = await db.scalar(
                    select(func.count())
                    .select_from(PrivacyConsentReceipt)
                    .where(PrivacyConsentReceipt.account_id == user["id"])
                )
            assert count == 1
            exported = await export_account_data(user["id"])
            assert len(exported["mobile"]["privacy_consents"]) == 1
            assert exported["local_only_data"]["user_mobile"]
        finally:
            async with SessionLocal() as db:
                rows = (
                    await db.execute(select(PrivacyConsentReceipt).where(PrivacyConsentReceipt.account_id == user["id"]))
                ).scalars().all()
                for row in rows:
                    await db.delete(row)
                await db.commit()


@pytest.mark.asyncio
async def test_privacy_export_and_erase_cover_all_user_domains():
    phone = "139" + str(int(datetime.now(UTC).timestamp()))[-8:]
    async with temp_account(phone=phone) as user, client() as http_client:
        account_id = user["id"]
        install_id = user["device_id"]
        initial = response_data(await mobile_login(http_client, user))
        mobile_headers = bearer(initial["access_token"])
        await http_client.post(
            "/api/v1/mobile/privacy-consent",
            headers=mobile_headers,
            json={
                "install_id": install_id,
                "version": "2027-01-01-v2",
                "accepted_at": "2027-01-02T10:00:00Z",
                "source": "mobile",
            },
        )
        now = utcnow()
        ids = {key: gen_id(prefix) for key, prefix in {
            "session": "sess",
            "task": "ho",
            "queue": "q",
            "event": "evt",
            "assignment": "asg",
            "ticket": "tk",
            "comment": "tcm",
            "csat": "csr",
            "csat_summary": "csm",
            "quote": "quo",
            "followup": "fup",
            "appointment": "apt",
            "favorite": "fav",
            "address": "addr",
            "point_account": "pact",
            "point_flow": "pflw",
            "sign": "msign",
            "luckdraw": "mluck",
            "team_follow": "mtfol",
            "bargain_launch": "mbla",
            "bargain_knife": "mbkn",
            "dist_apply": "mdapp",
            "dist_member": "mdmem",
            "dist_relation": "mdrel",
            "order": "ord",
            "order_item": "oi",
            "payment": "pay",
            "delivery": "mdele",
            "order_log": "molog",
            "refund_request": "refd",
            "refund_order": "mrord",
            "withdraw_account": "wdacc",
            "withdraw_request": "wdreq",
            "withdraw_log": "wdlog",
            "review": "rev",
            "review_image": "mrimg",
            "user_auth": "muauth",
            "notify_log": "mnlog",
            "sms_log": "msms",
            "account_log": "mlog",
            "member_profile": "mprof",
            "user_coupon": "ucpn",
            "image": "img",
        }.items()}
        image_key = f"img_{gen_id('x')}"
        annotation_id = f"ann-{gen_id('x')}"
        eval_case_id = f"vision_ann_{annotation_id.removeprefix('ann-')}"
        async with SessionLocal() as db:
            db.add_all([
                SalesQuote(
                    id=ids["quote"], quote_no=f"QUO{gen_id('p')}", account_id=account_id,
                    thread_id=f"customer:{account_id}", title="隐私报价", items=[], total_amount=10,
                ),
                SalesFollowUp(
                    id=ids["followup"], account_id=account_id, thread_id=f"customer:{account_id}",
                    title="隐私跟进", due_at=now + timedelta(days=1),
                ),
                SalesAppointment(
                    id=ids["appointment"], account_id=account_id, thread_id=f"customer:{account_id}",
                    title="隐私预约", start_at=now + timedelta(days=1),
                ),
                ServiceSession(id=ids["session"], account_id=account_id, status="active", stage="bot", type="hub"),
                HandoffTask(id=ids["task"], domain="service", ref_id=ids["session"], account_id=account_id, status="pending"),
                QueueEntry(id=ids["queue"], task_id=ids["task"], domain="service", ref_id=ids["session"], status="waiting"),
                HandoffEvent(id=ids["event"], task_id=ids["task"], event_type="queued"),
                AssignmentRecord(id=ids["assignment"], task_id=ids["task"], result="assigned"),
                Ticket(id=ids["ticket"], account_id=account_id, title="隐私测试工单", content="需要处理"),
                TicketComment(id=ids["comment"], ticket_id=ids["ticket"], author_id=account_id, content="补充信息"),
                CsatResponse(id=ids["csat"], domain="service", ref_id=ids["session"], account_id=account_id, score=5, comment="满意"),
                CsatSummary(id=ids["csat_summary"], domain="service", ref_id=ids["session"], score=5, comment="满意", response_id=ids["csat"]),
                MallAddress(id=ids["address"], account_id=account_id, receiver_name="隐私收货人", receiver_phone=phone, region="上海市", detail="测试路 1 号"),
                MallFavorite(id=ids["favorite"], account_id=account_id, product_id=gen_id("prd")),
                MallPointAccount(id=ids["point_account"], account_id=account_id, balance=100),
                MallPointFlow(id=ids["point_flow"], account_id=account_id, change=100, balance_after=100, reason="test", ref_id=gen_id("ref")),
                MallSignRecord(id=ids["sign"], account_id=account_id, sign_date="2027-01-02", days=1, rule_id="rule-test"),
                MallLuckdrawRecord(id=ids["luckdraw"], account_id=account_id, prize_name="测试奖品", result="none"),
                MallTeamFollow(id=ids["team_follow"], found_id=gen_id("mtf"), account_id=account_id, order_id="", status="open"),
                MallBargainLaunch(id=ids["bargain_launch"], bargain_id="bargain-test", account_id=account_id, expire_at=now + timedelta(hours=1)),
                MallBargainKnife(id=ids["bargain_knife"], launch_id=ids["bargain_launch"], helper_account_id=account_id, amount=1),
                MallDistributionApply(id=ids["dist_apply"], account_id=account_id, status="pending"),
                MallDistributionMember(id=ids["dist_member"], account_id=account_id, invite_code=f"INV{gen_id('x')}"[:16]),
                MallDistributionRelation(id=ids["dist_relation"], account_id=account_id, ancestor_account_id=gen_id("acc"), depth=1),
                Order(
                    id=ids["order"], order_no=f"SO{gen_id('p')}", account_id=account_id, status="paid",
                    total_amount=10, pay_amount=10, receiver_name="隐私收货人", receiver_phone=phone,
                    receiver_address="测试路 1 号", address_snapshot="测试路 1 号", remark="隐私备注",
                    admin_remark="内部备注", logistics_no="SF-PRIVATE", verification_code="123456",
                ),
                OrderItem(id=ids["order_item"], order_id=ids["order"], title="测试商品", quantity=1, price=10, subtotal=10),
                Payment(
                    id=ids["payment"], payment_no=f"PAY{gen_id('p')}", order_id=ids["order"], order_no=f"SO{ids['order']}",
                    account_id=account_id, amount=10, method="mock", status="paid", provider_txn_id="TXN-PRIVATE",
                    raw_payload={"secret": "provider-data"}, idempotency_key=gen_id("paykey"),
                ),
                MallDelivery(id=ids["delivery"], order_id=ids["order"], tracking_no="SF-PRIVATE", extra={"name": "收货人"}),
                MallOrderLog(id=ids["order_log"], order_id=ids["order"], action="paid", content="隐私备注"),
                MallSmsLog(id=ids["sms_log"], mobile=phone, purpose="login", status="sent"),
                AccountBalance(id=gen_id("bal"), account_id=account_id, balance=5),
                MallAccountLog(id=ids["account_log"], account_id=account_id, change=5, balance_after=5, reason="test", ref_id=gen_id("ref")),
                MallMemberProfile(id=ids["member_profile"], account_id=account_id, pay_password_hash="hash"),
                MallUserCoupon(id=ids["user_coupon"], account_id=account_id, coupon_id="coupon-definition"),
                MallUserAuth(id=ids["user_auth"], account_id=account_id, provider="wechat_mini", openid=f"openid-{gen_id('x')}"),
                MallWithdrawAccount(id=ids["withdraw_account"], account_id=account_id, channel="manual", account_info="private-bank", account_info_masked="****"),
                MallWithdrawRequest(
                    id=ids["withdraw_request"], withdraw_no=f"WD{gen_id('p')}", account_id=account_id, amount=1,
                    account_info="private-bank", reason="提现备注", withdraw_account_id=ids["withdraw_account"],
                ),
                MallWithdrawLog(id=ids["withdraw_log"], request_id=ids["withdraw_request"], action="apply", note="提现日志"),
                MallNotifyLog(id=ids["notify_log"], account_id=account_id, target=phone, title="通知", content="隐私通知"),
                UserMessage(id=gen_id("umsg"), account_id=account_id, category="system", kind="privacy_test", title="隐私消息", content="内容"),
            ])
            await db.flush()
            refund = MallRefundRequest(
                id=ids["refund_request"], refund_no=f"RF{gen_id('p')}", order_id=ids["order"], order_item_id=ids["order_item"],
                account_id=account_id, amount=1, reason="隐私售后原因", status="applied",
                evidence_images=["/uploads/privacy-test-evidence.png"],
            )
            db.add(refund)
            db.add(MallRefundOrder(
                id=ids["refund_order"], refund_no=f"RFO{gen_id('p')}", request_id=ids["refund_request"], order_id=ids["order"],
                payment_id=ids["payment"], account_id=account_id, amount=1, status="success", channel="mock",
                raw_payload={"secret": "refund-raw"}, channel_refund_no="RF-TXN-PRIVATE",
            ))
            review = MallReview(
                id=ids["review"], order_id=ids["order"], order_item_id=ids["order_item"], product_id="prd-test",
                sku_id="sku-test", account_id=account_id, rating=5, content="隐私评价", images=["/uploads/privacy-test-review.png"],
            )
            db.add(review)
            await db.flush()
            db.add(MallReviewImage(id=ids["review_image"], review_id=ids["review"], url="/uploads/privacy-test-review.png"))
            db.add(MallAfterSaleLog(id=gen_id("maslog"), request_id=ids["refund_request"], action="apply", note="售后备注"))
            db.add(MobileDevice(
                id=gen_id("mdev"), account_id=account_id, install_id=install_id, platform="ios", app_version="1.0.0",
                push_provider="expo", push_token=encrypt_text("ExponentPushToken[privacy-test]"), push_enabled=True,
            ))
            db.add(MobileNotificationPreference(account_id=account_id))
            db.add(MobilePushDelivery(id=gen_id("mpush"), account_id=account_id, device_id=install_id, dedup_key=gen_id("dedup"), title="隐私推送", body="内容"))
            db.add(ImageAnalysis(image_id=image_key, account_id=account_id, trace_id=gen_id("trc")))
            await db.commit()

        await redis_client.lpush(f"mall:search_history:{account_id}", "隐私搜索")
        await redis_client.zadd(f"mall:browse:{account_id}", {"prd-test": 1})
        await collection("sales_messages").insert_one({"msg_id": gen_id("msg"), "thread_id": f"customer:{account_id}", "content": "隐私销售消息"})
        await collection("memory_events").insert_one({"event_id": gen_id("evt"), "account_id": account_id, "content": "隐私记忆"})
        await collection("vision_annotations").insert_one({"annotation_id": annotation_id, "image_id": image_key, "corrections": {"order_no": "SO-PRIVATE"}, "actor_id": "staff"})
        await collection("eval_cases").insert_one({"id": eval_case_id, "annotation_id": annotation_id, "input": "隐私标注"})
        await collection("llm_usage").insert_one({"trace_id": "trace-private", "account_id": account_id, "scene": "privacy_test"})

        exported = await export_account_data(account_id)
        assert exported["identity"]["account"]["username"] == user["username"]
        assert exported["identity"]["account"]["phone"] == phone
        assert exported["sales"]["quotes"]
        assert exported["service"]["handoff_tasks"] and exported["service"]["handoff_events"]
        assert exported["mall"]["orders"] and exported["mall"]["payments"]
        assert all("verification_code" not in row and "idempotency_key" not in row for row in exported["mall"]["orders"])
        assert all("raw_payload" not in row for row in exported["mall"]["payments"])
        assert exported["mall"]["withdraw_accounts"] and "account_info" not in exported["mall"]["withdraw_accounts"][0]
        assert exported["mall"]["addresses"][0]["receiver_name"] == "隐私收货人"
        assert any(item == "隐私搜索" for item in exported["mall"]["search_history"])
        assert exported["vision"]["annotations"]
        assert "actor_id" not in exported["vision"]["annotations"][0]
        assert exported["memory"]["events"]
        assert "push_token" not in exported["mobile"]["devices"][0]
        assert "privacy_consents" not in exported.get("excluded_from_server_export", [])
        assert exported["local_only_data"]["user_web"]

        result = await erase_account_data(account_id, f"ERASE:{account_id}", SimpleNamespace(id="test-admin", primary_role="admin"))
        assert result["erased"] is True
        # 旧会话已撤销：使用擦除前签发的移动令牌必须 401。
        me = await http_client.get("/api/v1/auth/me", headers=mobile_headers)
        assert me.status_code == 401

        async with SessionLocal() as db:
            account = await db.get(Account, account_id)
            assert account is not None and account.status == 0 and account.phone is None and account.email is None
            assert account.mfa_enabled is False and account.password_hash == "!erased!"
            assert await db.get(ServiceSession, ids["session"]) is None
            assert await db.get(HandoffTask, ids["task"]) is None
            assert await db.get(QueueEntry, ids["queue"]) is None
            assert await db.get(HandoffEvent, ids["event"]) is None
            assert await db.get(AssignmentRecord, ids["assignment"]) is None
            assert await db.get(Ticket, ids["ticket"]) is None
            assert await db.get(TicketComment, ids["comment"]) is None
            assert await db.get(CsatResponse, ids["csat"]) is None
            assert await db.get(CsatSummary, ids["csat_summary"]) is None
            assert await db.get(SalesQuote, ids["quote"]) is None
            assert await db.get(SalesFollowUp, ids["followup"]) is None
            assert await db.get(SalesAppointment, ids["appointment"]) is None
            assert await db.get(MallFavorite, ids["favorite"]) is None
            assert await db.get(MallAddress, ids["address"]) is None
            assert await db.get(MallPointAccount, ids["point_account"]) is None
            assert await db.get(MallPointFlow, ids["point_flow"]) is None
            assert await db.get(MallSignRecord, ids["sign"]) is None
            assert await db.get(MallLuckdrawRecord, ids["luckdraw"]) is None
            assert await db.get(MallDistributionMember, ids["dist_member"]) is None
            assert await db.get(MallDistributionApply, ids["dist_apply"]) is None
            assert await db.get(MallDistributionRelation, ids["dist_relation"]) is None
            assert await db.get(MallWithdrawAccount, ids["withdraw_account"]) is None
            assert await db.get(MallReview, ids["review"]) is None
            assert await db.get(MallReviewImage, ids["review_image"]) is None
            assert await db.get(MallNotifyLog, ids["notify_log"]) is None
            assert await db.get(MallSmsLog, ids["sms_log"]) is None
            assert await db.get(MallUserCoupon, ids["user_coupon"]) is None
            assert (await db.execute(select(UserMessage).where(UserMessage.account_id == account_id))).scalars().all() == []
            assert (await db.execute(select(ImageAnalysis).where(ImageAnalysis.account_id == account_id))).scalar_one_or_none() is None
            assert await db.get(MallAccountLog, ids["account_log"]) is None
            assert await db.get(MallMemberProfile, ids["member_profile"]) is None
            assert await db.get(MallOrderLog, ids["order_log"]) is None
            assert await db.get(MallWithdrawLog, ids["withdraw_log"]) is None
            assert (await db.execute(select(MobileDevice).where(MobileDevice.account_id == account_id))).scalars().all() == []
            assert (await db.execute(select(MobileNotificationPreference).where(MobileNotificationPreference.account_id == account_id))).scalars().all() == []
            assert (await db.execute(select(MobilePushDelivery).where(MobilePushDelivery.account_id == account_id))).scalars().all() == []
            assert (await db.execute(select(MobileRefreshToken).where(MobileRefreshToken.account_id == account_id))).scalars().all() == []
            assert (await db.execute(select(PrivacyConsentReceipt).where(PrivacyConsentReceipt.account_id == account_id))).scalars().all() == []
            assert (await db.execute(select(AgentSessionHistory).where(AgentSessionHistory.account_id == account_id))).scalars().all() == []

            order = await db.get(Order, ids["order"])
            assert order is not None and order.receiver_name == "" and order.receiver_phone == "" and order.receiver_address == ""
            assert order.remark == "" and order.logistics_no == "" and order.verification_code == ""
            assert order.total_amount == 10
            payment = await db.get(Payment, ids["payment"])
            assert payment is not None and payment.provider_txn_id == "" and payment.raw_payload is None
            delivery = await db.get(MallDelivery, ids["delivery"])
            assert delivery is not None and delivery.tracking_no == "" and delivery.extra is None
            refund = await db.get(MallRefundRequest, ids["refund_request"])
            assert refund is not None and refund.reason == "" and refund.evidence_images == []
            refund_order = await db.get(MallRefundOrder, ids["refund_order"])
            assert refund_order is not None and refund_order.raw_payload is None and refund_order.channel_refund_no == ""
            withdraw = await db.get(MallWithdrawRequest, ids["withdraw_request"])
            assert withdraw is not None and withdraw.account_info == "" and withdraw.reason == ""

        assert await redis_client.llen(f"mall:search_history:{account_id}") == 0
        assert await redis_client.zcard(f"mall:browse:{account_id}") == 0
        assert await collection("sales_messages").count_documents({"thread_id": f"customer:{account_id}"}) == 0
        assert await collection("memory_events").count_documents({"account_id": account_id}) == 0
        assert await collection("vision_annotations").count_documents({"annotation_id": annotation_id}) == 0
        assert await collection("eval_cases").count_documents({"id": eval_case_id}) == 0
        assert await collection("llm_usage").count_documents({"account_id": account_id}) == 0
