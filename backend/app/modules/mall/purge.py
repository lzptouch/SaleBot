"""商城隐私擦除处理器。

删除用户私有且非财务留存的记录（购物车、地址、收藏、积分/营销参与、消息、评价等），
并对订单、支付、退款、提现、佣金等财务记录做去标识化保留。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, or_, select, update

from app.bootstrap.models import CartItem, Order
from app.modules.mall.models import (
    AccountBalance,
    MallAccountLog,
    MallAddress,
    MallAfterSaleLog,
    MallBargainKnife,
    MallBargainLaunch,
    MallContentSecurityCheck,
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
from app.shared.db import SessionLocal, utcnow
from app.shared.logger import get_logger
from app.shared.redis_client import redis_client
from app.shared.uploads import delete_upload_files

logger = get_logger(__name__)


def _collect_urls(value: Any, target: set[str]) -> None:
    if isinstance(value, str):
        if value.startswith(("/uploads/", "http://", "https://")):
            target.add(value)
    elif isinstance(value, list):
        for item in value:
            _collect_urls(item, target)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in {"url", "image_url", "voucher_url", "file_url"} and isinstance(item, str):
                target.add(item)
            else:
                _collect_urls(item, target)


async def purge_account_data(account_id: str) -> dict[str, Any]:
    urls: set[str] = set()
    async with SessionLocal() as db:
        order_ids = list((await db.execute(select(Order.id).where(Order.account_id == account_id))).scalars().all())
        review_rows = (await db.execute(select(MallReview).where(MallReview.account_id == account_id))).scalars().all()
        review_ids = [row.id for row in review_rows]
        for row in review_rows:
            _collect_urls(row.images, urls)
        review_image_urls = list(
            (await db.execute(select(MallReviewImage.url).where(MallReviewImage.review_id.in_(review_ids)))).scalars().all()
        ) if review_ids else []
        urls.update(url for url in review_image_urls if url)
        refund_rows = (await db.execute(select(MallRefundRequest).where(MallRefundRequest.account_id == account_id))).scalars().all()
        refund_request_ids = [row.id for row in refund_rows]
        for row in refund_rows:
            _collect_urls(row.evidence_images, urls)
        withdraw_rows = (await db.execute(select(MallWithdrawRequest).where(MallWithdrawRequest.account_id == account_id))).scalars().all()
        withdraw_request_ids = [row.id for row in withdraw_rows]

        # 非财务留存内容：直接删除。
        cart_deleted = (await db.execute(delete(CartItem).where(CartItem.account_id == account_id))).rowcount or 0
        addresses_deleted = (await db.execute(delete(MallAddress).where(MallAddress.account_id == account_id))).rowcount or 0
        favorites_deleted = (await db.execute(delete(MallFavorite).where(MallFavorite.account_id == account_id))).rowcount or 0
        coupons_deleted = (await db.execute(delete(MallUserCoupon).where(MallUserCoupon.account_id == account_id))).rowcount or 0
        messages_deleted = (await db.execute(delete(UserMessage).where(UserMessage.account_id == account_id))).rowcount or 0
        notify_deleted = (await db.execute(delete(MallNotifyLog).where(MallNotifyLog.account_id == account_id))).rowcount or 0
        content_security_deleted = (
            await db.execute(
                delete(MallContentSecurityCheck).where(MallContentSecurityCheck.account_id == account_id)
            )
        ).rowcount or 0
        points_deleted = (await db.execute(delete(MallPointFlow).where(MallPointFlow.account_id == account_id))).rowcount or 0
        point_accounts_deleted = (await db.execute(delete(MallPointAccount).where(MallPointAccount.account_id == account_id))).rowcount or 0
        sign_deleted = (await db.execute(delete(MallSignRecord).where(MallSignRecord.account_id == account_id))).rowcount or 0
        luckdraw_deleted = (await db.execute(delete(MallLuckdrawRecord).where(MallLuckdrawRecord.account_id == account_id))).rowcount or 0
        account_logs_deleted = (await db.execute(delete(MallAccountLog).where(MallAccountLog.account_id == account_id))).rowcount or 0
        member_deleted = (await db.execute(delete(MallMemberProfile).where(MallMemberProfile.account_id == account_id))).rowcount or 0
        user_auth_deleted = (await db.execute(delete(MallUserAuth).where(MallUserAuth.account_id == account_id))).rowcount or 0
        withdraw_accounts_deleted = (await db.execute(delete(MallWithdrawAccount).where(MallWithdrawAccount.account_id == account_id))).rowcount or 0
        balance_deleted = (await db.execute(delete(AccountBalance).where(AccountBalance.account_id == account_id))).rowcount or 0
        reviews_deleted = (await db.execute(delete(MallReview).where(MallReview.account_id == account_id))).rowcount or 0
        review_images_deleted = 0
        if review_ids:
            review_images_deleted = (await db.execute(delete(MallReviewImage).where(MallReviewImage.review_id.in_(review_ids)))).rowcount or 0

        # 拼团：删除本人的参与记录；本人是团长的团购若仍有其他参与者，保留团记录但去掉团长关联并终止，
        # 没有其他参与者的团长团记录一并删除。
        team_follow_deleted = (await db.execute(delete(MallTeamFollow).where(MallTeamFollow.account_id == account_id))).rowcount or 0
        founds = (await db.execute(select(MallTeamFound).where(MallTeamFound.leader_account_id == account_id))).scalars().all()
        found_deleted = 0
        for found in founds:
            remaining = (await db.execute(
                select(MallTeamFollow.id).where(MallTeamFollow.found_id == found.id).limit(1)
            )).scalar_one_or_none()
            if remaining:
                found.leader_account_id = ""
                if found.status == "open":
                    found.status = "failed"
                    found.failed_at = found.failed_at or utcnow()
            else:
                await db.delete(found)
                found_deleted += 1

        # 砍价：删除本人发起的活动及本人作为助力的记录。
        launch_ids = list((await db.execute(select(MallBargainLaunch.id).where(MallBargainLaunch.account_id == account_id))).scalars().all())
        knife_conditions = [MallBargainKnife.helper_account_id == account_id]
        if launch_ids:
            knife_conditions.append(MallBargainKnife.launch_id.in_(launch_ids))
        knives_deleted = (await db.execute(delete(MallBargainKnife).where(or_(*knife_conditions)))).rowcount or 0
        launches_deleted = (await db.execute(delete(MallBargainLaunch).where(MallBargainLaunch.account_id == account_id))).rowcount or 0

        # 分销：删除资格、申请与上下级关系；佣金记录作为财务记录保留。
        distribution_apply_deleted = (await db.execute(delete(MallDistributionApply).where(MallDistributionApply.account_id == account_id))).rowcount or 0
        distribution_member_deleted = (await db.execute(delete(MallDistributionMember).where(MallDistributionMember.account_id == account_id))).rowcount or 0
        distribution_relation_deleted = (await db.execute(
            delete(MallDistributionRelation).where(
                or_(
                    MallDistributionRelation.account_id == account_id,
                    MallDistributionRelation.ancestor_account_id == account_id,
                )
            )
        )).rowcount or 0

        # 订单/支付/退款/充值/提现/佣金的财务事实保留，清除直接个人字段与自由文本。
        if order_ids:
            await db.execute(
                update(Order)
                .where(Order.account_id == account_id)
                .values(
                    receiver_name="",
                    receiver_phone="",
                    receiver_address="",
                    address_snapshot="",
                    remark="",
                    admin_remark="",
                    address_id="",
                    verification_code="",
                    logistics_no="",
                    user_coupon_id="",
                )
            )
            await db.execute(
                update(MallDelivery)
                .where(MallDelivery.order_id.in_(order_ids))
                .values(tracking_no="", extra=None, operator_id="")
            )
            order_logs_deleted = (await db.execute(delete(MallOrderLog).where(MallOrderLog.order_id.in_(order_ids)))).rowcount or 0
            verifications_deleted = (await db.execute(delete(MallVerification).where(MallVerification.order_id.in_(order_ids)))).rowcount or 0
        else:
            order_logs_deleted = 0
            verifications_deleted = 0

        payment_updated = 0
        payments = (await db.execute(select(Payment).where(Payment.account_id == account_id))).scalars().all()
        for payment in payments:
            if payment.provider_txn_id or payment.raw_payload is not None:
                payment.provider_txn_id = ""
                payment.raw_payload = None
                payment_updated += 1
        for row in refund_rows:
            _collect_urls(row.evidence_images, urls)
            row.reason = ""
            row.logistics_no = ""
            row.return_company_code = ""
            row.return_tracking_no = ""
            row.evidence_images = []
            row.operator_note = ""
        refund_orders = (await db.execute(select(MallRefundOrder).where(MallRefundOrder.account_id == account_id))).scalars().all()
        for row in refund_orders:
            row.raw_payload = None
            row.channel_refund_no = ""
            row.failure_reason = ""
        after_sale_logs_deleted = 0
        if refund_request_ids:
            after_sale_logs_deleted = (await db.execute(delete(MallAfterSaleLog).where(MallAfterSaleLog.request_id.in_(refund_request_ids)))).rowcount or 0
        for row in withdraw_rows:
            row.account_info = ""
            row.reason = ""
            row.reviewer_note = ""
            row.voucher_url = ""
            row.last_error = ""
            row.withdraw_account_id = ""
        withdraw_logs_deleted = 0
        if withdraw_request_ids:
            withdraw_logs_deleted = (await db.execute(delete(MallWithdrawLog).where(MallWithdrawLog.request_id.in_(withdraw_request_ids)))).rowcount or 0

        await db.commit()

    files_report = await delete_upload_files(urls)
    for key in (f"mall:search_history:{account_id}", f"mall:browse:{account_id}"):
        try:
            await redis_client.delete(key)
        except Exception as exc:  # noqa: BLE001 - 缓存清理失败不影响数据库擦除
            logger.warning("清理商城 Redis 缓存失败 key=%s: %s", key, exc)

    return {
        "cart_items": cart_deleted,
        "addresses": addresses_deleted,
        "favorites": favorites_deleted,
        "user_coupons": coupons_deleted,
        "user_messages": messages_deleted,
        "notify_logs": notify_deleted,
        "content_security_checks": content_security_deleted,
        "points": points_deleted,
        "point_accounts": point_accounts_deleted,
        "sign_records": sign_deleted,
        "luckdraw_records": luckdraw_deleted,
        "account_logs": account_logs_deleted,
        "member_profiles": member_deleted,
        "user_auth": user_auth_deleted,
        "withdraw_accounts": withdraw_accounts_deleted,
        "withdraw_logs": withdraw_logs_deleted,
        "balances": balance_deleted,
        "reviews": reviews_deleted,
        "review_images": review_images_deleted,
        "team_follows": team_follow_deleted,
        "team_founds_deleted": found_deleted,
        "bargain_launches": launches_deleted,
        "bargain_knives": knives_deleted,
        "distribution_applications": distribution_apply_deleted,
        "distribution_members": distribution_member_deleted,
        "distribution_relations": distribution_relation_deleted,
        "order_logs": order_logs_deleted,
        "verifications": verifications_deleted,
        "payments_redacted": payment_updated,
        "after_sale_logs": after_sale_logs_deleted,
        "orders_retained": True,
        "financial_records_retained": [
            "order", "order_item", "payment", "mall_recharge_order", "mall_refund_request",
            "mall_refund_order", "mall_withdraw_request", "mall_distribution_order_goods",
        ],
        "upload_files": files_report,
    }
