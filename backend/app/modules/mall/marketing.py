"""营销奖励配置与活动开关（阶段 3）。

配置存 `SystemConfig` 的 `mall_marketing` 键，按分组保存：
- 注册奖励：积分 / 成长值 / 赠券；
- 下单奖励：固定值 + 按实付金额比例；
- 邀请奖励：邀请人与被邀请人各自的积分 / 成长值 / 赠券；
- 活动开关：team / bargain / sign / luckdraw。

所有奖励发放均走 `wallet`/`points`/`member` 的幂等键（`register:{account}`、
`order_paid:{order_no}`、`invite:{inviter}:{invitee}`），失败不阻断注册/支付主链路。
"""

from __future__ import annotations

import copy
import json
from typing import Any

from sqlalchemy import func, select

from app.bootstrap.models import Account, Order, SystemConfig
from app.modules.mall import member, points, promotion
from app.modules.mall.models import MallMemberProfile
from app.shared.db import SessionLocal
from app.shared.errors import DomainError
from app.shared.logger import get_logger

CONFIG_KEY = "mall_marketing"
LOGGER = get_logger("mall.marketing")


def default_config() -> dict[str, Any]:
    return {
        "enabled": True,
        "team_enabled": True,
        "bargain_enabled": True,
        "sign_enabled": True,
        "luckdraw_enabled": True,
        "register": {"enabled": False, "points": 0, "growth": 0, "coupon_ids": []},
        "order": {
            "enabled": False,
            "points_fixed": 0,
            "points_per_yuan": 0,
            "growth_fixed": 0,
            "growth_per_yuan": 0,
        },
        "invite": {
            "enabled": False,
            "inviter_points": 0,
            "invitee_points": 0,
            "inviter_growth": 0,
            "invitee_growth": 0,
            "inviter_coupon_ids": [],
            "invitee_coupon_ids": [],
        },
    }


def _merge(base: dict[str, Any], stored: dict[str, Any]) -> dict[str, Any]:
    for key, value in stored.items():
        if key not in base:
            continue
        if isinstance(base[key], dict):
            if isinstance(value, dict):
                _merge(base[key], value)
        else:
            base[key] = value
    return base


async def get_config() -> dict[str, Any]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
    config = default_config()
    if row and row.config_value:
        try:
            stored = json.loads(row.config_value)
            if isinstance(stored, dict):
                _merge(config, stored)
        except (ValueError, TypeError) as exc:
            LOGGER.warning("marketing config parse failed: %s", exc)
    return config


async def save_config(payload: dict[str, Any]) -> dict[str, Any]:
    current = await get_config()
    draft = copy.deepcopy(current)
    for key in ("enabled", "team_enabled", "bargain_enabled", "sign_enabled", "luckdraw_enabled"):
        if key in payload:
            draft[key] = bool(payload[key])

    def _non_negative_int(section: dict[str, Any], field: str, value: Any) -> None:
        number = int(value)
        if number < 0:
            raise DomainError("VALIDATION_ERROR", f"{field} 不能为负数", 422)
        section[field] = number

    if "register" in payload:
        patch = payload["register"]
        if not isinstance(patch, dict):
            raise DomainError("VALIDATION_ERROR", "register 必须为对象", 422)
        section = draft["register"]
        if "enabled" in patch:
            section["enabled"] = bool(patch["enabled"])
        for field in ("points", "growth"):
            if field in patch:
                _non_negative_int(section, field, patch[field])
        if "coupon_ids" in patch:
            section["coupon_ids"] = [str(x) for x in (patch["coupon_ids"] or []) if str(x).strip()][:50]

    if "order" in payload:
        patch = payload["order"]
        if not isinstance(patch, dict):
            raise DomainError("VALIDATION_ERROR", "order 必须为对象", 422)
        section = draft["order"]
        if "enabled" in patch:
            section["enabled"] = bool(patch["enabled"])
        for field in ("points_fixed", "points_per_yuan", "growth_fixed", "growth_per_yuan"):
            if field in patch:
                _non_negative_int(section, field, patch[field])

    if "invite" in payload:
        patch = payload["invite"]
        if not isinstance(patch, dict):
            raise DomainError("VALIDATION_ERROR", "invite 必须为对象", 422)
        section = draft["invite"]
        if "enabled" in patch:
            section["enabled"] = bool(patch["enabled"])
        for field in ("inviter_points", "invitee_points", "inviter_growth", "invitee_growth"):
            if field in patch:
                _non_negative_int(section, field, patch[field])
        for field in ("inviter_coupon_ids", "invitee_coupon_ids"):
            if field in patch:
                section[field] = [str(x) for x in (patch[field] or []) if str(x).strip()][:50]

    await _validate_coupon_ids(
        [
            *draft["register"]["coupon_ids"],
            *draft["invite"]["inviter_coupon_ids"],
            *draft["invite"]["invitee_coupon_ids"],
        ]
    )
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            text = json.dumps(draft, ensure_ascii=False)
            if row is None:
                row = SystemConfig(
                    config_key=CONFIG_KEY,
                    config_value=text,
                    value_type="json",
                    category="mall",
                    description="商城营销奖励与活动开关",
                )
                db.add(row)
            else:
                row.config_value = text
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
    return draft


async def _validate_coupon_ids(coupon_ids: list[str]) -> None:
    if not coupon_ids:
        return
    from app.bootstrap.models import MallCoupon

    async with SessionLocal() as db:
        for coupon_id in set(coupon_ids):
            if await db.get(MallCoupon, coupon_id) is None:
                raise DomainError("MALL_COUPON_NOT_FOUND", f"优惠券不存在：{coupon_id}", 422)


async def feature_enabled(feature: str) -> bool:
    config = await get_config()
    if not config.get("enabled", True):
        return False
    return bool(config.get(f"{feature}_enabled", True))


async def _grant_coupon_safe(account_id: str, coupon_id: str, source: str) -> bool:
    try:
        result = await promotion.grant_coupon(
            coupon_id, [account_id], source=source, granted_by="system", dedupe=True
        )
        return bool(result.get("granted"))
    except Exception as exc:  # noqa: BLE001 —— 赠券失败不影响主链路
        LOGGER.warning("grant coupon failed account=%s coupon=%s: %s", account_id, coupon_id, exc)
        return False


async def on_registered(account_id: str, inviter_id: str = "") -> dict[str, Any]:
    """注册触发：发放注册奖励，并（可选）绑定邀请关系并发邀请奖励。"""
    config = await get_config()
    summary: dict[str, Any] = {"account_id": account_id, "register": None, "invite": None}
    if not config.get("enabled", True):
        return summary
    register = config["register"]
    if register.get("enabled"):
        granted_points = int(register.get("points") or 0)
        granted_growth = int(register.get("growth") or 0)
        async with SessionLocal() as db:
            async with db.begin():
                if granted_points > 0:
                    await points.grant_in_session(
                        db, account_id, granted_points, reason="register", ref_id=f"register:{account_id}"
                    )
                if granted_growth > 0:
                    await member.change_growth_in_session(
                        db, account_id, granted_growth, reason="register", ref_id=f"register:{account_id}"
                    )
        coupons = []
        for coupon_id in register.get("coupon_ids") or []:
            if await _grant_coupon_safe(account_id, coupon_id, "register"):
                coupons.append(coupon_id)
        summary["register"] = {
            "points": granted_points,
            "growth": granted_growth,
            "coupon_ids": coupons,
        }
    if inviter_id and inviter_id != account_id:
        try:
            summary["invite"] = await bind_invite(account_id, inviter_id)
        except DomainError as exc:
            LOGGER.info("register invite bind skipped account=%s inviter=%s: %s", account_id, inviter_id, exc.code)
    return summary


async def bind_invite(account_id: str, inviter_id: str) -> dict[str, Any]:
    """绑定邀请关系并发邀请奖励；同一邀请人重复调用幂等。"""
    if not account_id or not inviter_id:
        raise DomainError("VALIDATION_ERROR", "缺少被邀请人/邀请人", 422)
    if account_id == inviter_id:
        raise DomainError("MALL_INVITE_SELF", "不能邀请自己", 422)
    config = await get_config()
    invite = config["invite"]
    already_bound = False
    async with SessionLocal() as db:
        async with db.begin():
            inviter = await db.get(Account, inviter_id)
            if inviter is None:
                raise DomainError("MALL_INVITE_NOT_FOUND", "邀请人不存在", 404)
            await member._ensure_profile(db, account_id)
            profile = await db.scalar(
                select(MallMemberProfile).where(MallMemberProfile.account_id == account_id).with_for_update()
            )
            if profile is None:
                raise DomainError("MALL_MEMBER_NOT_FOUND", "会员档案不存在", 404)
            if profile.invited_by:
                if profile.invited_by == inviter_id:
                    already_bound = True
                else:
                    raise DomainError("MALL_INVITE_BOUND", "已绑定其他邀请人，不能重复绑定", 409)
            if not already_bound:
                profile.invited_by = inviter_id
            rewards: list[dict[str, Any]] = []
            if not already_bound and config.get("enabled", True) and invite.get("enabled"):
                ref_id = f"invite:{inviter_id}:{account_id}"
                for target, points_field, growth_field, label in (
                    (inviter_id, "inviter_points", "inviter_growth", "inviter"),
                    (account_id, "invitee_points", "invitee_growth", "invitee"),
                ):
                    p = int(invite.get(points_field) or 0)
                    g = int(invite.get(growth_field) or 0)
                    if p > 0:
                        await points.grant_in_session(db, target, p, reason="invite", ref_id=ref_id)
                        rewards.append({"role": label, "type": "points", "amount": p})
                    if g > 0:
                        await member.change_growth_in_session(db, target, g, reason="invite", ref_id=ref_id)
                        rewards.append({"role": label, "type": "growth", "amount": g})
    distribution_binding = None
    try:
        from app.modules.mall import distribution

        if (await distribution.get_config()).get("enabled"):
            distribution_binding = await distribution.bind_invite(account_id, inviter_id=inviter_id)
    except Exception as exc:  # noqa: BLE001 —— 分销绑定失败不影响邀请奖励与注册主链路
        LOGGER.warning("distribution bind on invite failed account=%s: %s", account_id, exc)
    coupon_targets = []
    if not already_bound and config.get("enabled", True) and invite.get("enabled"):
        for coupon_id in invite.get("inviter_coupon_ids") or []:
            if await _grant_coupon_safe(inviter_id, coupon_id, "invite"):
                coupon_targets.append({"role": "inviter", "coupon_id": coupon_id})
        for coupon_id in invite.get("invitee_coupon_ids") or []:
            if await _grant_coupon_safe(account_id, coupon_id, "invite"):
                coupon_targets.append({"role": "invitee", "coupon_id": coupon_id})
    return {
        "account_id": account_id,
        "inviter_id": inviter_id,
        "idempotent": already_bound,
        "rewards": rewards,
        "coupons": coupon_targets,
        "distribution": distribution_binding,
    }


async def reward_order(account_id: str, order_id: str) -> dict[str, Any] | None:
    """下单奖励：按实付金额（固定 + 每元）发积分/成长值，幂等键 order_paid:{order_no}。"""
    config = await get_config()
    if not config.get("enabled", True) or not config["order"].get("enabled"):
        return None
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        if order is None or order.account_id != account_id:
            raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
        order_no = order.order_no
        amount = int(order.pay_amount or order.total_amount or 0)
    rule = config["order"]
    earned_points = int(rule.get("points_fixed") or 0) + amount * int(rule.get("points_per_yuan") or 0)
    earned_growth = int(rule.get("growth_fixed") or 0) + amount * int(rule.get("growth_per_yuan") or 0)
    ref_id = f"order_paid:{order_no}"
    async with SessionLocal() as db:
        async with db.begin():
            if earned_points > 0:
                await points.grant_in_session(db, account_id, earned_points, reason="order_reward", ref_id=ref_id)
            if earned_growth > 0:
                await member.change_growth_in_session(db, account_id, earned_growth, reason="order_reward", ref_id=ref_id)
    if earned_points == 0 and earned_growth == 0:
        return None
    return {"order_id": order_id, "points": earned_points, "growth": earned_growth, "ref_id": ref_id}


async def public_reward_overview(account_id: str) -> dict[str, Any]:
    config = await get_config()
    return {
        "enabled": config.get("enabled", True),
        "register": config["register"],
        "order": config["order"],
        "invite": config["invite"],
        "activities": {
            "team": config.get("team_enabled", True),
            "bargain": config.get("bargain_enabled", True),
            "sign": config.get("sign_enabled", True),
            "luckdraw": config.get("luckdraw_enabled", True),
        },
    }


async def mine_invite(account_id: str) -> dict[str, Any]:
    async with SessionLocal() as db:
        profile = await db.scalar(select(MallMemberProfile).where(MallMemberProfile.account_id == account_id))
        invited_count = await db.scalar(
            select(func.count())
            .select_from(MallMemberProfile)
            .where(MallMemberProfile.invited_by == account_id)
        )
    return {"invited_by": profile.invited_by if profile else "", "invite_count": int(invited_count or 0)}


__all__ = [
    "CONFIG_KEY",
    "bind_invite",
    "default_config",
    "feature_enabled",
    "get_config",
    "mine_invite",
    "on_registered",
    "public_reward_overview",
    "reward_order",
    "save_config",
]
