"""阶段 3 营销 API 路由注册与处理函数冒烟（不依赖 HTTP 会话）。"""

from __future__ import annotations

import pytest

from app.api import mall as user_mall_api
from app.api.admin import mall as admin_mall_api
from app.shared.db import engine
from tests.helpers.mall_phase3 import cleanup, make_account


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _paths(router) -> set[str]:
    return {getattr(route, "path", "") for route in router.routes}


def test_phase3_routes_registered():
    user_paths = _paths(user_mall_api.router)
    for path in (
        "/api/v1/mall/team/activities",
        "/api/v1/mall/team/activities/{activity_id}",
        "/api/v1/mall/team/orders",
        "/api/v1/mall/team/found/{found_id}",
        "/api/v1/mall/team/my",
        "/api/v1/mall/bargain/activities",
        "/api/v1/mall/bargain/sponsor",
        "/api/v1/mall/bargain/launch/{launch_id}",
        "/api/v1/mall/bargain/launch/{launch_id}/knife",
        "/api/v1/mall/bargain/orders",
        "/api/v1/mall/sign",
        "/api/v1/mall/sign/calendar",
        "/api/v1/mall/sign/rules",
        "/api/v1/mall/luckdraw/prizes",
        "/api/v1/mall/luckdraw/draw",
        "/api/v1/mall/luckdraw/records",
        "/api/v1/mall/luckdraw/winners",
        "/api/v1/mall/marketing/config",
        "/api/v1/mall/marketing/invite",
        "/api/v1/mall/activity-areas/{area_id}",
    ):
        assert path in user_paths, path
    admin_paths = _paths(admin_mall_api.router)
    for path in (
        "/api/v1/admin/mall/coupons",
        "/api/v1/admin/mall/coupons/grants",
        "/api/v1/admin/mall/seckill/items/batch-status",
        "/api/v1/admin/mall/team/activities",
        "/api/v1/admin/mall/team/founds",
        "/api/v1/admin/mall/team/founds/{found_id}/close",
        "/api/v1/admin/mall/bargain/activities",
        "/api/v1/admin/mall/bargain/launches",
        "/api/v1/admin/mall/sign/rules",
        "/api/v1/admin/mall/sign/records",
        "/api/v1/admin/mall/luckdraw/prizes",
        "/api/v1/admin/mall/luckdraw/config",
        "/api/v1/admin/mall/marketing/config",
    ):
        assert path in admin_paths, path


async def test_phase3_read_handlers_wrapped_ok():
    account = await make_account("api", "a")
    try:
        for response in (
            await user_mall_api.team_activities(account=account),
            await user_mall_api.bargain_activities(account=account),
            await user_mall_api.sign_rules(account=account),
            await user_mall_api.sign_calendar(account=account),
            await user_mall_api.luckdraw_prizes(account=account),
            await user_mall_api.luckdraw_winners(account=account),
            await user_mall_api.marketing_config(account=account),
            await user_mall_api.marketing_mine(account=account),
            await admin_mall_api.admin_list_coupons(account=account),
            await admin_mall_api.admin_coupon_grants(account=account),
            await admin_mall_api.admin_team_activities(account=account),
            await admin_mall_api.admin_team_founds(account=account),
            await admin_mall_api.admin_bargain_activities(account=account),
            await admin_mall_api.admin_bargain_launches(account=account),
            await admin_mall_api.admin_sign_rules(account=account),
            await admin_mall_api.admin_sign_records(account=account),
            await admin_mall_api.admin_luckdraw_prizes(account=account),
            await admin_mall_api.admin_luckdraw_config(account=account),
            await admin_mall_api.admin_marketing_config(account=account),
        ):
            assert response["code"] == 1 and "data" in response
    finally:
        await cleanup(account.id)
