"""timestamp_utc_baseline

时间基准统一：把历史数据里「MySQL server_default 写入的本地时区时间」回拨 8 小时，改成 UTC。

背景
----
MySQL 容器时区为 Asia/Shanghai，而 `TimestampMixin.created_at / updated_at` 用
`server_default=CURRENT_TIMESTAMP(3)` 写入 —— 这些列存的是**服务器本地时区**时间；
同一批数据里 Python 侧 `utcnow()` 写的列（paid_at / shipped_at / completed_at /
last_active / enqueue_time 等）却是 UTC。同一行因此出现两套时间基准，
订单详情页出现「创建时间 10:33:51 · 支付时间 02:33:51」的 8 小时错位。

修复分两步：
1. 引擎侧（app/shared/db.py）：MySQL 会话时区固定 `+00:00`，
   此后 server_default 写入的也是 UTC，与 Python 侧 utcnow() 同基准。
2. 本迁移：把存量数据回拨到同一基准（只影响由 server_default 写入的列）。

注意
----
* 只有带 `TimestampMixin` 的 34 张表的 created_at/updated_at 是 server_default 写入，
  其余表（service_messages / handoff_events / assignment_records / audit_log /
  image_request_logs / image_response_logs / monitor_metric）由 Python 写 UTC，不动。
* 目标区间取「首次部署日 08:00 起、且不晚于 UTC 当前时间」的写入：
  正确写入的 UTC 值不会落在未来，也不会落在当日 08:00 之后的窗口内，
  因此该谓词只命中被写偏的行。历史正确数据与未来数据均不受影响。
* 迁移必须在应用启动前执行（alembic upgrade 在服务之前），
  否则引擎时区修正后新写入的行已是 UTC，会被误回拨。

Revision ID: f1a2b3c4d5e6
Revises: d4e5f6a7b8c9
Create Date: 2026-12-19
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "f1a2b3c4d5e6"
down_revision: str | Sequence[str] | None = "d4e5f6a7b8c9"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# 带 TimestampMixin 的表：created_at / updated_at 均由 server_default 写入
SERVER_DEFAULT_TABLES = (
    "account_balance",
    "accounts",
    "agent_session_history",
    "cart_item",
    "csat_responses",
    "csat_summary",
    "csat_survey",
    "customer_profiles",
    "dashboard_snapshot",
    "handoff_tasks",
    "help_articles",
    "image_analysis",
    "image_reviewed",
    "notes",
    "offline_message",
    "order",
    "order_item",
    "payment",
    "permission",
    "personas",
    "product",
    "product_sku",
    "queue_entries",
    "role",
    "role_permissions",
    "sales_appointments",
    "sales_candidates",
    "sales_followups",
    "sales_quotes",
    "service_sessions",
    "system_config",
    "system_notice",
    "ticket",
    "ticket_comment",
)

# 首次部署日起、本地 08:00 之后的写入（等价于 UTC 当日 00:00 之后的本地时间）
WINDOW_START = "2026-12-19 08:00:00"
WINDOW_END = "2026-12-19 23:59:59.999999"


def upgrade() -> None:
    conn = op.get_bind()
    for table in SERVER_DEFAULT_TABLES:
        conn.execute(
            sa.text(
                f"UPDATE `{table}` "  # noqa: S608 - 表名来自上方固定白名单
                "SET created_at = created_at - INTERVAL 8 HOUR, "
                "updated_at = updated_at - INTERVAL 8 HOUR "
                "WHERE (created_at BETWEEN :start AND :end) OR created_at > UTC_TIMESTAMP()"
            ),
            {"start": WINDOW_START, "end": WINDOW_END},
        )


def downgrade() -> None:
    conn = op.get_bind()
    for table in SERVER_DEFAULT_TABLES:
        conn.execute(
            sa.text(
                f"UPDATE `{table}` "  # noqa: S608 - 表名来自上方固定白名单
                "SET created_at = created_at + INTERVAL 8 HOUR, "
                "updated_at = updated_at + INTERVAL 8 HOUR "
                "WHERE (created_at BETWEEN :start AND :end) OR created_at > UTC_TIMESTAMP()"
            ),
            {"start": "2026-12-19 00:00:00", "end": "2026-12-19 15:59:59.999999"},
        )
