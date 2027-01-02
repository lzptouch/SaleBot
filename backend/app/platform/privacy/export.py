"""用户数据导出：服务端用户私有数据的统一快照。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from app.bootstrap.models import CartItem, Order, OrderItem, SalesCandidate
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
    MallDistributionOrderGoods,
    MallDistributionRelation,
    MallFavorite,
    MallLuckdrawRecord,
    MallMemberProfile,
    MallNotifyLog,
    MallOrderLog,
    MallPointAccount,
    MallPointFlow,
    MallRechargeOrder,
    MallRefundOrder,
    MallRefundRequest,
    MallReview,
    MallReviewImage,
    MallSignRecord,
    MallSmsLog,
    MallTeamFollow,
    MallTeamFound,
    MallUserAuth,
    MallUserCoupon,
    MallVerification,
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
    OfflineMessage,
    QueueEntry,
    ServiceMessage,
    ServiceSession,
    Ticket,
    TicketComment,
)
from app.modules.vision.models import ImageAnalysis, ImageRequestLog, ImageResponseLog
from app.platform.audit.service import audit
from app.platform.identity.models import (
    Account,
    AccountDeletionRequest,
    CustomerProfile,
    MobileRefreshToken,
    PrivacyConsentReceipt,
)
from app.platform.operations.models import Note
from app.platform.privacy.registry import EXPORT_EXCLUSIONS, LOCAL_ONLY_DATA
from app.platform.push.models import MobileDevice, MobileNotificationPreference, MobilePushDelivery
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.mongo import collection
from app.shared.redis_client import redis_client
from app.shared.serialization import model_dict


def _clean(doc: dict[str, Any], *exclude: str) -> dict[str, Any]:
    return {key: value for key, value in doc.items() if key not in exclude}


async def _rows(db, model, *conditions) -> list[dict[str, Any]]:
    rows = (await db.execute(select(model).where(*conditions))).scalars().all()
    return [model_dict(row) for row in rows]


async def export_account_data(account_id: str, *, actor: Account | None = None) -> dict[str, Any]:
    async with SessionLocal() as db:
        account = await db.get(Account, account_id)
        if account is None:
            raise DomainError("ACCOUNT_NOT_FOUND", "账号不存在", 404)
        profile = await db.get(CustomerProfile, account_id)
        deletion_request = await db.get(AccountDeletionRequest, account_id)

        session_ids = list((await db.execute(select(ServiceSession.id).where(ServiceSession.account_id == account_id))).scalars().all())
        ticket_ids = list((await db.execute(select(Ticket.id).where(Ticket.account_id == account_id))).scalars().all())
        task_ids = list((await db.execute(select(HandoffTask.id).where(HandoffTask.account_id == account_id))).scalars().all())
        order_ids = list((await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all())
        refund_request_ids = list((await db.execute(select(MallRefundRequest.id).where(MallRefundRequest.account_id == account_id))).scalars().all())
        withdraw_request_ids = list((await db.execute(select(MallWithdrawRequest.id).where(MallWithdrawRequest.account_id == account_id))).scalars().all())
        launch_ids = list((await db.execute(select(MallBargainLaunch.id).where(MallBargainLaunch.account_id == account_id))).scalars().all())
        review_ids = list((await db.execute(select(MallReview.id).where(MallReview.account_id == account_id))).scalars().all())
        csat_ids = list((await db.execute(select(CsatResponse.id).where(CsatResponse.account_id == account_id))).scalars().all())

        image_rows = (await db.execute(select(ImageAnalysis).where(ImageAnalysis.account_id == account_id))).scalars().all()
        image_ids = [row.image_id for row in image_rows]
        image_request_ids = list((await db.execute(select(ImageRequestLog.id).where(ImageRequestLog.account_id == account_id))).scalars().all())
        trace_ids = {row.trace_id for row in image_rows if row.trace_id}

        identity = {
            "account": {
                "id": account.id,
                "username": account.username,
                "email": account.email,
                "phone": account.phone,
                "display_name": account.display_name,
                "avatar": account.avatar,
                "roles": account.roles,
                "primary_role": account.primary_role,
                "status": account.status,
                "work_no": account.work_no,
                "dept_id": account.dept_id,
                "mfa_enabled": account.mfa_enabled,
                "last_login_at": account.last_login_at,
                "last_login_ip": account.last_login_ip,
                "created_at": account.created_at,
                "updated_at": account.updated_at,
            },
            "customer_profile": model_dict(profile) if profile else None,
            "account_deletion_request": model_dict(deletion_request) if deletion_request else None,
        }
        service = {
            "sessions": await _rows(db, ServiceSession, ServiceSession.account_id == account_id),
            "messages": await _rows(db, ServiceMessage, ServiceMessage.session_id.in_(session_ids)) if session_ids else [],
            "handoff_tasks": await _rows(db, HandoffTask, HandoffTask.account_id == account_id),
            "queue_entries": await _rows(db, QueueEntry, QueueEntry.task_id.in_(task_ids)) if task_ids else [],
            "handoff_events": await _rows(db, HandoffEvent, HandoffEvent.task_id.in_(task_ids)) if task_ids else [],
            "assignment_records": await _rows(db, AssignmentRecord, AssignmentRecord.task_id.in_(task_ids)) if task_ids else [],
            "agent_session_history": await _rows(db, AgentSessionHistory, AgentSessionHistory.account_id == account_id),
            "tickets": await _rows(db, Ticket, Ticket.account_id == account_id),
            "ticket_comments": await _rows(db, TicketComment, TicketComment.ticket_id.in_(ticket_ids)) if ticket_ids else [],
            "csat_responses": await _rows(db, CsatResponse, CsatResponse.account_id == account_id),
            "csat_summary": await _rows(db, CsatSummary, CsatSummary.response_id.in_(csat_ids)) if csat_ids else [],
            "offline_messages": await _rows(db, OfflineMessage, OfflineMessage.account_id == account_id),
            "internal_notes": await _rows(db, Note, Note.account_id == account_id),
        }
        sales = {
            "candidates": await _rows(db, SalesCandidate, SalesCandidate.account_id == account_id),
            "quotes": await _rows(db, SalesQuote, SalesQuote.account_id == account_id),
            "followups": await _rows(db, SalesFollowUp, SalesFollowUp.account_id == account_id),
            "appointments": await _rows(db, SalesAppointment, SalesAppointment.account_id == account_id),
        }

        orders = await _rows(db, Order, Order.account_id == account_id)
        for row in orders:
            row.pop("verification_code", None)
            row.pop("idempotency_key", None)
        payments = await _rows(db, Payment, Payment.account_id == account_id)
        for row in payments:
            row.pop("raw_payload", None)
        withdraw_accounts = await _rows(db, MallWithdrawAccount, MallWithdrawAccount.account_id == account_id)
        for row in withdraw_accounts:
            row.pop("account_info", None)
        withdraw_requests = await _rows(db, MallWithdrawRequest, MallWithdrawRequest.account_id == account_id)
        for row in withdraw_requests:
            row["account_info"] = "***（敏感账户信息不导出）"
        reviews = await _rows(db, MallReview, MallReview.account_id == account_id)
        mobile_devices = await _rows(db, MobileDevice, MobileDevice.account_id == account_id)
        for row in mobile_devices:
            row.pop("push_token", None)
        refresh_tokens = await _rows(db, MobileRefreshToken, MobileRefreshToken.account_id == account_id)
        for row in refresh_tokens:
            row.pop("token_hash", None)
        sms_logs = []
        if account.phone:
            sms_logs = await _rows(db, MallSmsLog, MallSmsLog.mobile == account.phone)
            for row in sms_logs:
                row.pop("code_hash", None)
                row.pop("ip", None)

        mall = {
            "cart_items": await _rows(db, CartItem, CartItem.account_id == account_id),
            "addresses": await _rows(db, MallAddress, MallAddress.account_id == account_id),
            "favorites": await _rows(db, MallFavorite, MallFavorite.account_id == account_id),
            "search_history": [str(item) for item in await redis_client.lrange(f"mall:search_history:{account_id}", 0, 49)],
            "browse_history": [str(item) for item in await redis_client.zrevrange(f"mall:browse:{account_id}", 0, 99)],
            "user_coupons": await _rows(db, MallUserCoupon, MallUserCoupon.account_id == account_id),
            "member_profile": await _rows(db, MallMemberProfile, MallMemberProfile.account_id == account_id),
            "account_balances": await _rows(db, AccountBalance, AccountBalance.account_id == account_id),
            "account_logs": await _rows(db, MallAccountLog, MallAccountLog.account_id == account_id),
            "point_accounts": await _rows(db, MallPointAccount, MallPointAccount.account_id == account_id),
            "point_flows": await _rows(db, MallPointFlow, MallPointFlow.account_id == account_id),
            "recharge_orders": await _rows(db, MallRechargeOrder, MallRechargeOrder.account_id == account_id),
            "orders": orders,
            "order_items": await _rows(db, OrderItem, OrderItem.order_id.in_(order_ids)) if order_ids else [],
            "payments": payments,
            "deliveries": await _rows(db, MallDelivery, MallDelivery.order_id.in_(order_ids)) if order_ids else [],
            "refund_requests": await _rows(db, MallRefundRequest, MallRefundRequest.account_id == account_id),
            "refund_orders": await _rows(db, MallRefundOrder, MallRefundOrder.account_id == account_id),
            "after_sale_logs": await _rows(db, MallAfterSaleLog, MallAfterSaleLog.request_id.in_(refund_request_ids)) if refund_request_ids else [],
            "order_logs": await _rows(db, MallOrderLog, MallOrderLog.order_id.in_(order_ids)) if order_ids else [],
            "verifications": await _rows(db, MallVerification, MallVerification.order_id.in_(order_ids)) if order_ids else [],
            "withdraw_accounts": withdraw_accounts,
            "withdraw_requests": withdraw_requests,
            "withdraw_logs": await _rows(db, MallWithdrawLog, MallWithdrawLog.request_id.in_(withdraw_request_ids)) if withdraw_request_ids else [],
            "distribution_applications": await _rows(db, MallDistributionApply, MallDistributionApply.account_id == account_id),
            "distribution_members": await _rows(db, MallDistributionMember, MallDistributionMember.account_id == account_id),
            "distribution_relations": await _rows(db, MallDistributionRelation, MallDistributionRelation.account_id == account_id),
            "distribution_commissions": await _rows(db, MallDistributionOrderGoods, MallDistributionOrderGoods.account_id == account_id),
            "sign_records": await _rows(db, MallSignRecord, MallSignRecord.account_id == account_id),
            "luckdraw_records": await _rows(db, MallLuckdrawRecord, MallLuckdrawRecord.account_id == account_id),
            "team_founds": await _rows(db, MallTeamFound, MallTeamFound.leader_account_id == account_id),
            "team_follows": await _rows(db, MallTeamFollow, MallTeamFollow.account_id == account_id),
            "bargain_launches": await _rows(db, MallBargainLaunch, MallBargainLaunch.account_id == account_id),
            "bargain_knives": await _rows(
                db,
                MallBargainKnife,
                (MallBargainKnife.helper_account_id == account_id) | (MallBargainKnife.launch_id.in_(launch_ids)),
            ) if launch_ids else await _rows(db, MallBargainKnife, MallBargainKnife.helper_account_id == account_id),
            "reviews": reviews,
            "review_images": await _rows(db, MallReviewImage, MallReviewImage.review_id.in_(review_ids)) if review_ids else [],
            "user_auth_bindings": await _rows(db, MallUserAuth, MallUserAuth.account_id == account_id),
            "notify_logs": await _rows(db, MallNotifyLog, MallNotifyLog.account_id == account_id),
            "sms_logs": sms_logs,
        }

        vision = {
            "records": [model_dict(row) for row in image_rows],
            "request_logs": await _rows(db, ImageRequestLog, ImageRequestLog.account_id == account_id),
            "response_logs": await _rows(db, ImageResponseLog, ImageResponseLog.request_id.in_(image_request_ids)) if image_request_ids else [],
            "annotations": [],
        }
        if trace_ids:
            vision["response_logs"] = await _rows(db, ImageResponseLog, ImageResponseLog.trace_id.in_(trace_ids))
        if image_ids:
            async for doc in collection("vision_annotations").find({"image_id": {"$in": image_ids}}, {"_id": 0, "actor_id": 0}):
                vision["annotations"].append(doc)

        mobile = {
            "devices": mobile_devices,
            "notification_preferences": await _rows(db, MobileNotificationPreference, MobileNotificationPreference.account_id == account_id),
            "push_deliveries": await _rows(db, MobilePushDelivery, MobilePushDelivery.account_id == account_id),
            "refresh_tokens": refresh_tokens,
            "privacy_consents": await _rows(db, PrivacyConsentReceipt, PrivacyConsentReceipt.account_id == account_id),
        }
        notifications = {
            "user_messages": await _rows(db, UserMessage, UserMessage.account_id == account_id),
        }

        memory = await _export_memory(account_id)
        sales_thread = f"customer:{account_id}"
        conversations = []
        async for doc in collection("conversations").find({"thread_id": sales_thread}, {"_id": 0}):
            conversations.append(doc)
        sales["conversations"] = conversations
        sales_messages = []
        async for doc in collection("sales_messages").find({"thread_id": sales_thread}, {"_id": 0}):
            sales_messages.append(doc)
        sales["messages"] = sales_messages

        if actor is not None:
            await audit(actor.id, actor.primary_role, "privacy.export", "account", account_id)

        return {
            "account_id": account_id,
            "exported_at": model_dict(account).get("updated_at"),
            "identity": identity,
            "service": service,
            "sales": sales,
            "mall": mall,
            "notifications": notifications,
            "vision": vision,
            "memory": memory,
            "mobile": mobile,
            "local_only_data": LOCAL_ONLY_DATA,
            "excluded_from_server_export": EXPORT_EXCLUSIONS,
        }


async def _export_memory(account_id: str) -> dict[str, Any]:
    from app.platform import memory

    events = []
    async for doc in collection("memory_events").find({"account_id": account_id}, {"_id": 0}):
        events.append(doc)
    summaries = []
    async for doc in collection("memory_summaries").find({"account_id": account_id}, {"_id": 0}):
        summaries.append(doc)
    feedback = []
    async for doc in collection("message_feedback").find({"account_id": account_id}, {"_id": 0}):
        feedback.append(doc)
    unified_facts = []
    async for doc in collection("unified_facts").find({"fans_id": account_id}, {"_id": 0}):
        unified_facts.append(doc)
    return {
        "events": events,
        "facts": await memory.facts(account_id, limit=200),
        "summaries": summaries,
        "unified_facts": unified_facts,
        "message_feedback": feedback,
    }
