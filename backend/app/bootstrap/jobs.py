"""注册各业务域的后台定时补偿任务（保持原有 10 步执行顺序）。"""

from __future__ import annotations

from app.modules.mall import content_security as _mall_content_security  # noqa: F401 - 注册内容安全 outbox handler
from app.modules.mall import hot as mall_hot
from app.modules.mall import jobs as mall
from app.modules.mall import ops as mall_ops
from app.modules.mall import remind as mall_remind
from app.modules.sales import service as sales
from app.modules.service import delivery, handoff, help_center
from app.modules.service.pool import pool_service
from app.platform.identity import lifecycle as identity_lifecycle
from app.shared import outbox, scheduler


def _guarded(name: str, func) -> object:
    """白名单任务包装：启用/停用、cron 到期判断与 Redis 任务锁（mall_cron_job）。"""

    async def runner():
        return await mall_ops.guarded_job(name, func)

    return runner


def register_default_jobs() -> None:
    if scheduler.registered_jobs():
        return
    scheduler.register_job("handoff", _guarded("handoff", handoff.scan_handoff_timeouts))
    scheduler.register_job("pool_sweep", _guarded("pool_sweep", pool_service.sweep_offline_agents))
    scheduler.register_job("pool_reclaim", _guarded("pool_reclaim", pool_service.reclaim_expired_accept))
    scheduler.register_job("pool_reconcile", _guarded("pool_reconcile", pool_service.reconcile_capacity))
    scheduler.register_job("pool_dispatch", _guarded("pool_dispatch", pool_service.dispatch_queued))
    scheduler.register_job("sales_delivery", _guarded("sales_delivery", sales.reconcile_undelivered_candidates))
    scheduler.register_job("sla", _guarded("sla", help_center.scan_sla))
    scheduler.register_job("candidate", _guarded("candidate", sales.expire_candidates))
    scheduler.register_job("offline", _guarded("offline", delivery.expire_offline))
    scheduler.register_job("replay", _guarded("replay", delivery.replay_pending))
    scheduler.register_job("mall_order_expire", _guarded("mall_order_expire", mall.expire_unpaid_orders))
    scheduler.register_job("mall_payment_reconcile", _guarded("mall_payment_reconcile", mall.reconcile_pending_payments))
    # 阶段 3 营销补偿：拼团过期失败退款、砍价过期、用户券过期（内部幂等）
    scheduler.register_job("mall_marketing_expire", _guarded("mall_marketing_expire", mall.expire_marketing_activities))
    # 阶段 4 分销：补生成佣金 + 到期/已完成订单结算（内部幂等）
    scheduler.register_job("mall_distribution_jobs", _guarded("mall_distribution_jobs", mall.run_distribution_jobs))
    # 阶段 5 履约：自动确认收货、失败退款重试、小程序发货信息同步（默认关闭/内部幂等）
    scheduler.register_job("mall_fulfillment_jobs", _guarded("mall_fulfillment_jobs", mall.run_fulfillment_jobs))
    # 营销自动化：加购提醒 + 复购唤醒（内部 dedup_key 幂等，每 30 秒扫描无副作用）
    scheduler.register_job("mall_cart_remind", _guarded("mall_cart_remind", mall_remind.scan_cart_remind))
    scheduler.register_job("mall_repurchase_remind", _guarded("mall_repurchase_remind", mall_remind.scan_repurchase_remind))
    # 每日热销榜：定时器每 30 秒跑一遍，幂等判定在 job 内部（Redis 日期键 + 库兜底）
    scheduler.register_job("hot_product_daily", _guarded("hot_product_daily", mall_hot.daily_hot_products))
    # W7-6：outbox 消费（事件转发 / 营销事件等 handler 由各域注册，见 shared.outbox.register_handler）
    scheduler.register_job("outbox_consumer", _guarded("outbox_consumer", outbox.run_outbox_consumer))
    # 账号生命周期：7 天冷静期到期的注销申请（内部幂等，执行前复核阻断项）。
    scheduler.register_job("account_deletion", _guarded("account_deletion", identity_lifecycle.execute_due_deletions))
