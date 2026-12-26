"""注册各业务域的后台定时补偿任务（保持原有 10 步执行顺序）。"""

from __future__ import annotations

from app.modules.mall import hot as mall_hot
from app.modules.mall import jobs as mall
from app.modules.mall import remind as mall_remind
from app.modules.sales import service as sales
from app.modules.service import delivery, handoff, help_center
from app.modules.service.pool import pool_service
from app.shared import outbox, scheduler


def register_default_jobs() -> None:
    if scheduler.registered_jobs():
        return
    scheduler.register_job("handoff", handoff.scan_handoff_timeouts)
    scheduler.register_job("pool_sweep", pool_service.sweep_offline_agents)
    scheduler.register_job("pool_reclaim", pool_service.reclaim_expired_accept)
    scheduler.register_job("pool_reconcile", pool_service.reconcile_capacity)
    scheduler.register_job("pool_dispatch", pool_service.dispatch_queued)
    scheduler.register_job("sales_delivery", sales.reconcile_undelivered_candidates)
    scheduler.register_job("sla", help_center.scan_sla)
    scheduler.register_job("candidate", sales.expire_candidates)
    scheduler.register_job("offline", delivery.expire_offline)
    scheduler.register_job("replay", delivery.replay_pending)
    scheduler.register_job("mall_order_expire", mall.expire_unpaid_orders)
    scheduler.register_job("mall_payment_reconcile", mall.reconcile_pending_payments)
    # 营销自动化：加购提醒 + 复购唤醒（内部 dedup_key 幂等，每 30 秒扫描无副作用）
    scheduler.register_job("mall_cart_remind", mall_remind.scan_cart_remind)
    scheduler.register_job("mall_repurchase_remind", mall_remind.scan_repurchase_remind)
    # 每日热销榜：定时器每 30 秒跑一遍，幂等判定在 job 内部（Redis 日期键 + 库兜底）
    scheduler.register_job("hot_product_daily", mall_hot.daily_hot_products)
    # W7-6：outbox 消费（事件转发 / 营销事件等 handler 由各域注册，见 shared.outbox.register_handler）
    scheduler.register_job("outbox_consumer", outbox.run_outbox_consumer)
