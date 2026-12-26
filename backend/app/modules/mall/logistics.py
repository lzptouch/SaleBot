"""P3 物流轨迹：物流公司字典 + 轨迹查询（mock 实现 + 快递 100 适配）。

- 无 `EXPRESS100_KEY` 时用确定性 mock 轨迹：按订单发货时长推进
  「已发货 → 运输中 → 派送中 → 已签收」四个节点，演示与测试可复现；
- 配置真实密钥后走快递 100 实时查询，失败静默降级 mock；
- 客服域订单卡读取本模块的 `status_label`，只读不耦合。
"""

from __future__ import annotations

import hashlib
from typing import Any

from app.bootstrap.models import Order
from app.modules.mall import states
from app.shared.config import settings
from app.shared.db import SessionLocal, utcnow

COMPANIES: dict[str, str] = {
    "SF": "顺丰速运",
    "YD": "韵达快递",
    "ZT": "中通快递",
    "ST": "申通快递",
    "YT": "圆通速递",
    "EMS": "EMS",
    "JD": "京东物流",
}

STATUS_LABELS = {
    "shipped": "已发货",
    "transit": "运输中",
    "delivering": "派送中",
    "signed": "已签收",
}


def detect_company(logistics_no: str) -> str:
    no = (logistics_no or "").upper()
    if no.startswith("SF"):
        return "SF"
    if no.startswith("JD"):
        return "JD"
    if no.startswith("EMS"):
        return "EMS"
    if no.startswith("77") or no.startswith("31"):
        return "YT"
    if no.startswith("46") or no.startswith("88"):
        return "ST"
    if no.startswith("75") or no.startswith("79"):
        return "ZT"
    if no.startswith("77"):
        return "YD"
    return "SF"


def current_status(order: Order) -> str:
    """按发货时长推导 mock 状态：每 6 小时推进一个节点，24 小时后签收。"""
    if order.status == states.ORDER_COMPLETED:
        return "signed"
    if order.status in {states.ORDER_CANCELLED, states.ORDER_REFUNDED} or not order.shipped_at:
        return "shipped" if order.shipped_at else ""
    elapsed = (utcnow() - order.shipped_at).total_seconds()
    if elapsed >= 24 * 3600:
        return "signed"
    if elapsed >= 18 * 3600:
        return "delivering"
    if elapsed >= 6 * 3600:
        return "transit"
    return "shipped"


def _mock_trail(order: Order) -> list[dict[str, Any]]:
    """确定性 mock 轨迹（同一订单每次返回相同内容，测试可断言）。"""
    status = current_status(order)
    seed = int(hashlib.sha256(order.order_no.encode()).hexdigest()[:8], 16)
    base = [
        ("shipped", "包裹已出库，等待揽收"),
        ("transit", f"干线运输中（分拨中心 {seed % 97}）"),
        ("delivering", "快递员派送中，请保持电话畅通"),
        ("signed", "包裹已签收，感谢购买"),
    ]
    trail = []
    status_keys = [key for key, _text in base]
    reached_index = status_keys.index(status) if status in status_keys else -1
    for index, (key, text) in enumerate(base):
        trail.append({"status": key, "status_label": STATUS_LABELS[key], "text": text, "reached": index <= reached_index})
    return trail


async def _express100_trail(logistics_no: str, company_code: str) -> list[dict[str, Any]] | None:
    key = getattr(settings, "express100_key", "") or ""
    if not key:
        return None
    try:
        import httpx

        resp = await httpx.AsyncClient(timeout=8).post(
            "https://poll.kuaidi100.com/poll/query.do",
            data={"customer": key, "param": '{"com":"%s","num":"%s"}' % (company_code, logistics_no), "sign": ""},
        )
        data = resp.json()
        if str(data.get("status")) != "200":
            return None
        trail = []
        for item in data.get("data") or []:
            trail.append({"status": "", "status_label": str(item.get("context", ""))[:32], "text": item.get("context", ""), "time": item.get("time", ""), "reached": True})
        return trail or None
    except Exception:  # noqa: BLE001
        return None


async def track_order(order_id: str, account_id: str = "", *, admin: bool = False) -> dict[str, Any]:
    async with SessionLocal() as db:
        order = await db.get(Order, order_id)
        if not order or (account_id and not admin and order.account_id != account_id):
            from app.shared.errors import DomainError

            raise DomainError("MALL_ORDER_NOT_FOUND", "订单不存在", 404)
        company = detect_company(order.logistics_no or "")
        trail = None
        if order.logistics_no:
            trail = await _express100_trail(order.logistics_no, company)
        if trail is None:
            trail = _mock_trail(order) if order.shipped_at or order.status == states.ORDER_COMPLETED else []
        status = current_status(order)
        return {
            "order_id": order.id,
            "order_no": order.order_no,
            "logistics_no": order.logistics_no or "",
            "company": company,
            "company_name": COMPANIES.get(company, company),
            "status": status,
            "status_label": STATUS_LABELS.get(status, ""),
            "trail": trail,
        }


__all__ = ["COMPANIES", "detect_company", "current_status", "track_order"]
