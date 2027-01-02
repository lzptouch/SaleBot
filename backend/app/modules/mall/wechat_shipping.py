"""微信小程序发货信息录入协议（upload_shipping_info）参数组装。

只负责协议字段与校验，不直接访问网络；由 ``wechat.sync_shipping_info`` 在真实
模式下使用现有小程序 access_token 调用官方接口。订单键固定使用微信支付
``transaction_id``（``order_number_type=2``），不接受手工伪造的交易号。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from app.shared.errors import DomainError

WECHAT_SHIPPING_UPLOAD_PATH = "https://api.weixin.qq.com/wxa/sec/order/upload_shipping_info"
WECHAT_SHIPPING_UPLOAD_URL = WECHAT_SHIPPING_UPLOAD_PATH
SHIPPING_API_URL = WECHAT_SHIPPING_UPLOAD_PATH
SHIPPING_TIMEZONE = ZoneInfo("Asia/Shanghai")

#: 物流模式：1 快递；2 同城配送；3 虚拟商品；4 用户自提
LOGISTICS_TYPE_EXPRESS = 1
#: 发货模式：1 统一发货；2 分拆发货
DELIVERY_MODE_UNIFIED = 1


def _required(value: Any, code: str, message: str, status: int = 409) -> str:
    text = str(value or "").strip()
    if not text:
        raise DomainError(code, message, status)
    return text


def format_upload_time(now: datetime | None = None) -> str:
    """按微信要求的 UTC+8 ISO8601 格式返回上传时间。"""
    current = now or datetime.now(SHIPPING_TIMEZONE)
    if current.tzinfo is None:
        current = current.replace(tzinfo=SHIPPING_TIMEZONE)
    return current.astimezone(SHIPPING_TIMEZONE).isoformat(timespec="seconds")


def build_upload_shipping_info_payload(
    *,
    transaction_id: str,
    openid: str,
    tracking_no: str,
    express_company: str,
    item_desc: str,
    upload_time: str = "",
    logistics_type: int = LOGISTICS_TYPE_EXPRESS,
    delivery_mode: int = DELIVERY_MODE_UNIFIED,
) -> dict[str, Any]:
    """组装官方发货信息录入请求体；缺字段时明确失败，不生成半成品请求。"""
    txn = _required(
        transaction_id,
        "WECHAT_SHIP_TRANSACTION_MISSING",
        "缺少微信支付 transaction_id，无法同步发货信息",
    )
    if txn.lower().startswith("mock"):
        raise DomainError(
            "WECHAT_SHIP_TRANSACTION_INVALID",
            "微信支付交易号不能是 mock 交易号",
            409,
        )
    payer_openid = _required(
        openid,
        "WECHAT_SHIP_OPENID_MISSING",
        "缺少用户小程序 openid，无法同步发货信息",
    )
    tracking = _required(
        tracking_no,
        "WECHAT_SHIP_LOGISTICS_MISSING",
        "缺少物流单号，无法同步发货信息",
    )
    company = _required(
        express_company,
        "WECHAT_SHIP_EXPRESS_COMPANY_MISSING",
        "缺少快递公司编码，无法同步发货信息",
    ).upper()
    description = _required(
        item_desc,
        "WECHAT_SHIP_ITEM_DESC_MISSING",
        "缺少商品描述，无法同步发货信息",
    )[:120]
    return {
        "order_key": {
            "order_number_type": 2,
            "transaction_id": txn,
        },
        "logistics_type": int(logistics_type),
        "delivery_mode": int(delivery_mode),
        "shipping_list": [
            {
                "tracking_no": tracking,
                "express_company": company,
                "item_desc": description,
            }
        ],
        "upload_time": upload_time or format_upload_time(),
        "payer": {"openid": payer_openid},
    }


#: 兼容更短的调用名；对外语义不变。
build_shipping_payload = build_upload_shipping_info_payload


def validate_upload_shipping_info_response(payload: dict[str, Any]) -> dict[str, Any]:
    """校验官方响应：errcode 非 0 即失败，不把未知响应当作成功。"""
    try:
        errcode = int(payload.get("errcode") or 0)
    except (TypeError, ValueError):
        raise DomainError("WECHAT_SHIP_SYNC_FAILED", "微信发货信息接口返回了无法识别的 errcode", 502) from None
    if errcode != 0:
        errmsg = str(payload.get("errmsg") or "").strip()
        raise DomainError(
            "WECHAT_SHIP_SYNC_FAILED",
            f"微信发货信息同步失败: {errmsg or errcode} ({errcode})",
            502,
        )
    return {
        "errcode": 0,
        "errmsg": str(payload.get("errmsg") or "ok"),
    }


__all__ = [
    "DELIVERY_MODE_UNIFIED",
    "LOGISTICS_TYPE_EXPRESS",
    "SHIPPING_API_URL",
    "WECHAT_SHIPPING_UPLOAD_PATH",
    "WECHAT_SHIPPING_UPLOAD_URL",
    "build_shipping_payload",
    "build_upload_shipping_info_payload",
    "format_upload_time",
    "validate_upload_shipping_info_response",
]
