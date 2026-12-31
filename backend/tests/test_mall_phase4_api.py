"""阶段 4 分销/提现 API 路由注册与只读处理函数冒烟。"""

from __future__ import annotations

import pytest

from app.api import mall as user_mall_api
from app.api.admin import mall as admin_mall_api
from app.shared.db import engine
from tests.mall_phase3_helpers import cleanup, make_account


@pytest.fixture(autouse=True)
async def _dispose_engine():
    yield
    await engine.dispose()


def _paths(router) -> set[str]:
    return {getattr(route, "path", "") for route in router.routes}


def test_phase4_routes_registered():
    user_paths = _paths(user_mall_api.router)
    for path in (
        "/api/v1/mall/distribution/status",
        "/api/v1/mall/distribution/overview",
        "/api/v1/mall/distribution/apply",
        "/api/v1/mall/distribution/bind",
        "/api/v1/mall/distribution/code",
        "/api/v1/mall/distribution/levels",
        "/api/v1/mall/distribution/team",
        "/api/v1/mall/distribution/orders",
        "/api/v1/mall/distribution/commissions",
        "/api/v1/mall/distribution/month-bill",
        "/api/v1/mall/distribution/month-bill/{month}",
        "/api/v1/mall/distribution/poster",
        "/api/v1/mall/withdraw/config",
        "/api/v1/mall/withdraw/accounts",
        "/api/v1/mall/withdraw/apply",
        "/api/v1/mall/withdraw/records",
        "/api/v1/mall/withdrawals/{request_id}",
    ):
        assert path in user_paths, path
    admin_paths = _paths(admin_mall_api.router)
    for path in (
        "/api/v1/admin/mall/distribution/settings",
        "/api/v1/admin/mall/distribution/applications",
        "/api/v1/admin/mall/distribution/applications/{application_id}/review",
        "/api/v1/admin/mall/distribution/members",
        "/api/v1/admin/mall/distribution/members/{member_id}/freeze",
        "/api/v1/admin/mall/distribution/members/{member_id}/unfreeze",
        "/api/v1/admin/mall/distribution/levels",
        "/api/v1/admin/mall/distribution/goods",
        "/api/v1/admin/mall/distribution/commissions",
        "/api/v1/admin/mall/distribution/commissions/export",
        "/api/v1/admin/mall/distribution/commissions/settle",
        "/api/v1/admin/mall/distribution/orders/{order_id}/generate",
        "/api/v1/admin/mall/distribution/rebuild-relations",
        "/api/v1/admin/mall/withdrawals/export",
        "/api/v1/admin/mall/withdrawals/{request_id}",
        "/api/v1/admin/mall/withdrawals/{request_id}/process",
        "/api/v1/admin/mall/withdrawals/{request_id}/fail",
        "/api/v1/admin/mall/withdrawals/{request_id}/retry",
    ):
        assert path in admin_paths, path


async def test_phase4_read_handlers_wrapped_ok():
    account = await make_account("api4", "a")
    try:
        for response in (
            await user_mall_api.distribution_status(account=account),
            await user_mall_api.distribution_overview(account=account),
            await user_mall_api.distribution_levels(account=account),
            await user_mall_api.distribution_goods(account=account),
            await user_mall_api.distribution_team(account=account),
            await user_mall_api.distribution_orders(account=account),
            await user_mall_api.distribution_commissions(account=account),
            await user_mall_api.distribution_month_bill(account=account),
            await user_mall_api.distribution_poster(account=account),
            await user_mall_api.withdraw_config(account=account),
            await user_mall_api.withdraw_accounts(account=account),
            await user_mall_api.withdraw_records_alias(account=account),
            await admin_mall_api.admin_distribution_settings(account=account),
            await admin_mall_api.admin_distribution_applications(account=account),
            await admin_mall_api.admin_distribution_members(account=account),
            await admin_mall_api.admin_distribution_levels(account=account),
            await admin_mall_api.admin_distribution_goods(account=account),
            await admin_mall_api.admin_distribution_commissions(account=account),
            await admin_mall_api.admin_withdrawals(account=account),
            await admin_mall_api.admin_withdraw_config(account=account),
        ):
            assert response["code"] == 1 and "data" in response
        commissions_csv = await admin_mall_api.admin_export_distribution_commissions(account=account)
        assert commissions_csv.status_code == 200
        withdrawals_csv = await admin_mall_api.admin_export_withdrawals(account=account)
        assert withdrawals_csv.status_code == 200
    finally:
        await cleanup(account.id)
