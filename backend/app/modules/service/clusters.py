"""问题聚类 Top-N（W2-8）：客服会话问题分布聚类。

聚类口径：
- 会话有 LLM 意图（service graph 意图节点写入 ``intent``）时优先采用；
- 意图为空（如 LLM 上游不可用）回退**关键词规则分桶**：取会话首条用户消息，
  按售后/物流/商品/支付/投诉/账号规则归类，落入「其他」兜底；
- 统计窗口内 closed 会话：计数、占比、平均解决时长、CSAT 均值；
- 规则分桶是确定性兜底（不依赖 LLM 可用性），意图可用时自动切换到更细粒度。
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import CsatResponse, ServiceMessage, ServiceSession
from app.shared.db import SessionLocal

WINDOW_MAX_DAYS = 90
TOP_N_MAX = 20

RULE_BUCKETS: list[tuple[str, tuple[str, ...]]] = [
    ("退款退货", ("退款", "退货", "换货", "退钱", "运费险")),
    ("发货物流", ("发货", "物流", "快递", "单号", "签收", "没收到", "到哪")),
    ("商品咨询", ("价格", "多少钱", "套餐", "规格", "库存", "功能", "参数", "优惠")),
    ("支付问题", ("支付", "付款", "扣款", "余额", "充值", "发票")),
    ("投诉建议", ("投诉", "差评", "客服", "态度", "举报", "赔偿")),
    ("账号问题", ("账号", "登录", "密码", "验证码", "绑定", "手机号")),
]


def classify_content(text: str) -> str:
    for bucket, keywords in RULE_BUCKETS:
        if any(word in text for word in keywords):
            return bucket
    return "其他"


async def build_clusters(days: int = 7, top_n: int = 10) -> dict[str, Any]:
    days = max(1, min(WINDOW_MAX_DAYS, days))
    top_n = max(1, min(TOP_N_MAX, top_n))
    since = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=days)

    async with SessionLocal() as db:
        sessions = (
            await db.execute(
                select(ServiceSession)
                .where(ServiceSession.status == "closed", ServiceSession.created_at >= since)
            )
        ).scalars().all()
        session_ids = [s.id for s in sessions]
        first_user: dict[str, str] = {}
        if session_ids:
            rows = (
                await db.execute(
                    select(ServiceMessage.session_id, ServiceMessage.content)
                    .where(ServiceMessage.session_id.in_(session_ids), ServiceMessage.sender_role == "user")
                    .order_by(ServiceMessage.seq.asc())
                )
            ).all()
            for session_id, content in rows:
                first_user.setdefault(session_id, str(content))
        csat_rows = (
            await db.execute(select(CsatResponse).where(CsatResponse.domain == "service", CsatResponse.created_at >= since))
        ).scalars().all()

    csat_by_session = {c.ref_id: c.score for c in csat_rows}
    total = len(sessions)
    buckets: dict[str, dict[str, Any]] = {}

    for session in sessions:
        cluster = session.intent.strip() if session.intent and session.intent.strip() else classify_content(first_user.get(session.id, ""))
        row = buckets.setdefault(cluster, {"cluster": cluster, "count": 0, "resolution_sum": 0.0, "resolution_n": 0, "csat_scores": []})
        row["count"] += 1
        resolution = max(0.0, ((session.updated_at or session.created_at) - session.created_at).total_seconds())
        row["resolution_sum"] += resolution
        row["resolution_n"] += 1
        csat = csat_by_session.get(session.id)
        if csat is not None:
            row["csat_scores"].append(csat)

    items = []
    for row in buckets.values():
        resolution_n = row.pop("resolution_n")
        csat_scores = row.pop("csat_scores")
        items.append({
            **row,
            "share": round(row["count"] / total, 4) if total else None,
            "avg_resolution_seconds": round(row.pop("resolution_sum") / resolution_n, 2) if resolution_n else None,
            "csat_avg": round(sum(csat_scores) / len(csat_scores), 2) if csat_scores else None,
        })
    items.sort(key=lambda item: (-item["count"], item["cluster"]))
    return {
        "days": days,
        "total_closed": total,
        "classified_by_intent": sum(1 for s in sessions if s.intent and s.intent.strip()),
        "classified_by_rule": total - sum(1 for s in sessions if s.intent and s.intent.strip()),
        "items": items[:top_n],
    }
