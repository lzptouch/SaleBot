"""商城支付方式配置：启停、排序、使用场景与展示信息。

配置存 `SystemConfig`，不保存任何渠道密钥；真实密钥仍走环境变量。后台保存后下一次
下单/充值会重新读取，所以关闭某渠道无需重启进程。
"""

from __future__ import annotations

import json
import logging as _logging
from dataclasses import dataclass
from dataclasses import field as _dc_field
from typing import Any

from sqlalchemy import select

from app.bootstrap.models import SystemConfig
from app.shared.db import SessionLocal
from app.shared.db import SessionLocal as _ConfigSession
from app.shared.errors import DomainError
from app.shared.logger import get_logger

CONFIG_KEY = "mall_pay_methods"

DEFAULT_PAY_METHODS: tuple[dict[str, Any], ...] = (
    {
        "code": "balance",
        "name": "余额支付",
        "enabled": True,
        "sort_order": 10,
        "icon": "",
        "scenes": ["order"],
        "description": "使用商城余额支付订单",
    },
    {
        "code": "mock",
        "name": "模拟支付",
        "enabled": True,
        "sort_order": 20,
        "icon": "",
        "scenes": ["order", "recharge"],
        "description": "仅用于演示与联调的模拟渠道",
    },
    {
        "code": "wechat",
        "name": "微信支付（沙箱）",
        "enabled": True,
        "sort_order": 30,
        "icon": "",
        "scenes": ["order", "recharge"],
        "description": "异步渠道，未配置真实商户时按沙箱回调",
    },
    {
        "code": "alipay",
        "name": "支付宝（沙箱）",
        "enabled": True,
        "sort_order": 40,
        "icon": "",
        "scenes": ["order", "recharge"],
        "description": "异步渠道，未配置真实商户时按沙箱回调",
    },
    {
        "code": "wechat_pay",
        "name": "微信支付（小程序）",
        "enabled": True,
        "sort_order": 35,
        "icon": "",
        "scenes": ["order"],
        "description": "微信支付 v3 小程序 JSAPI，需配置真实商户资料",
    },
    {
        "code": "cod",
        "name": "货到付款",
        "enabled": True,
        "sort_order": 50,
        "icon": "",
        "scenes": ["order"],
        "description": "下单后待发货，不发起在线扣款",
    },
)


def _defaults() -> list[dict[str, Any]]:
    return [dict(item) for item in DEFAULT_PAY_METHODS]


def _merged(stored: Any) -> list[dict[str, Any]]:
    defaults = _defaults()
    if not isinstance(stored, list):
        return defaults
    saved = {
        str(item.get("code") or ""): item
        for item in stored
        if isinstance(item, dict) and item.get("code")
    }
    merged: list[dict[str, Any]] = []
    for base in defaults:
        item = dict(base)
        override = saved.get(base["code"])
        if override:
            item["name"] = str(override.get("name") or item["name"])
            item["enabled"] = bool(override.get("enabled", item["enabled"]))
            item["sort_order"] = int(override.get("sort_order", item["sort_order"]))
            item["icon"] = str(override.get("icon") or "")[:512]
            item["description"] = str(override.get("description") or item["description"])[:255]
            scenes = override.get("scenes")
            if isinstance(scenes, list):
                item["scenes"] = [str(scene) for scene in scenes if scene in {"order", "recharge"}]
        merged.append(item)
    merged.sort(key=lambda item: (int(item.get("sort_order") or 0), item["code"]))
    return merged


async def get_pay_methods(*, scene: str = "", enabled_only: bool = False) -> list[dict[str, Any]]:
    async with SessionLocal() as db:
        row = await db.get(SystemConfig, CONFIG_KEY)
        stored: Any = None
        if row and row.config_value:
            try:
                stored = json.loads(row.config_value)
            except (TypeError, ValueError) as exc:
                get_logger("mall.config").warning(
                    "config parse failed key=%s: %s", CONFIG_KEY, exc
                )
    methods = _merged(stored)
    result = []
    for item in methods:
        if scene and scene not in item.get("scenes", []):
            continue
        if enabled_only and not item.get("enabled", False):
            continue
        result.append(item)
    return result


async def save_pay_methods(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    raw = payload.get("methods") if isinstance(payload, dict) else payload
    if not isinstance(raw, list):
        raise DomainError("VALIDATION_ERROR", "methods 必须为数组", 422)
    known = {item["code"] for item in DEFAULT_PAY_METHODS}
    current = {item["code"]: item for item in await get_pay_methods()}
    for entry in raw:
        if not isinstance(entry, dict) or entry.get("code") not in known:
            raise DomainError("VALIDATION_ERROR", "包含不支持的支付方式", 422)
        item = current[entry["code"]]
        item["enabled"] = bool(entry.get("enabled", item["enabled"]))
        if "name" in entry:
            name = str(entry.get("name") or "").strip()
            if not name:
                raise DomainError("VALIDATION_ERROR", "支付方式名称不能为空", 422)
            item["name"] = name[:64]
        if "sort_order" in entry:
            item["sort_order"] = int(entry.get("sort_order", item["sort_order"]))
        if "icon" in entry:
            item["icon"] = str(entry.get("icon") or "")[:512]
        if "description" in entry:
            item["description"] = str(entry.get("description") or "")[:255]
        if "scenes" in entry:
            scenes = entry.get("scenes")
            if not isinstance(scenes, list):
                raise DomainError("VALIDATION_ERROR", "scenes 必须为数组", 422)
            item["scenes"] = [str(s) for s in scenes if s in {"order", "recharge"}]
    methods = sorted(current.values(), key=lambda x: (int(x.get("sort_order") or 0), x["code"]))
    async with SessionLocal() as db:
        async with db.begin():
            row = await db.get(SystemConfig, CONFIG_KEY)
            value = json.dumps(methods, ensure_ascii=False)
            if row is None:
                row = SystemConfig(
                    config_key=CONFIG_KEY,
                    config_value=value,
                    value_type="json",
                    category="mall",
                    description="商城支付方式配置",
                )
                db.add(row)
            else:
                row.config_value = value
                row.value_type = "json"
                row.version = int(row.version or 1) + 1
            await db.flush()
    return methods


async def assert_method_enabled(method: str, scene: str = "order") -> None:
    methods = await get_pay_methods(scene=scene, enabled_only=True)
    if method not in {item["code"] for item in methods}:
        raise DomainError(
            "MALL_PAYMENT_METHOD_DISABLED",
            f"支付方式 {method} 未启用或不适用于当前场景",
            409,
        )


__all__ = [
    "CONFIG_KEY",
    "DEFAULT_PAY_METHODS",
    "assert_method_enabled",
    "get_pay_methods",
    "save_pay_methods",
]


# ============================================================================
# 阶段 6：分组配置注册表（SystemConfig 存储，敏感值加密、展示打码、写审计）
# ============================================================================

_logger = _logging.getLogger("mall.settings")
_KEEP = "<KEEP_EXISTING>"
_CLEAR = "__CLEAR__"
_ENC_PREFIX = "enc:v1:"


@dataclass(frozen=True)
class ConfigField:
    key: str
    label: str
    type: str = "string"  # string/text/bool/int/float/select/json/secret/url
    default: Any = ""
    options: tuple[str, ...] = ()
    min_value: float | None = None
    max_value: float | None = None
    sensitive: bool = False
    description: str = ""
    extra: dict[str, Any] = _dc_field(default_factory=dict)


@dataclass(frozen=True)
class ConfigGroup:
    key: str
    label: str
    description: str
    fields: tuple[ConfigField, ...]


CONFIG_GROUPS: dict[str, ConfigGroup] = {}


def _group(key: str, label: str, description: str, *fields: ConfigField) -> None:
    CONFIG_GROUPS[key] = ConfigGroup(key, label, description, tuple(fields))


_group("site", "站点设置", "站点基础信息、分享与下载入口",
       ConfigField("site.name", "站点名称", "string", "SaleBot 商城"),
       ConfigField("site.logo", "站点 Logo", "url", ""),
       ConfigField("site.copyright", "版权信息", "string", "© SaleBot"),
       ConfigField("site.share_title", "分享标题", "string", "SaleBot 商城"),
       ConfigField("site.share_image", "分享图片", "url", ""),
       ConfigField("site.app_download_url", "App 下载地址", "url", ""),
       )
_group("trading", "商城交易", "下单、履约与自动完成策略",
       ConfigField("mall.trading.auto_complete_enabled", "自动确认收货", "bool", False, description="发货后超过指定天数自动完成"),
       ConfigField("mall.trading.auto_complete_days", "自动确认收货天数", "int", 7, min_value=1, max_value=60),
       ConfigField("mall.trading.order_export_limit", "订单导出行数上限", "int", 5000, min_value=100, max_value=50000),
       ConfigField("mall.trading.selffetch_code_valid_days", "自提核销码有效天数", "int", 7, min_value=0, max_value=90, description="自支付起算，0 表示不按时间过期"),
       )
_group("message", "消息与通知", "站内信/短信/微信渠道开关与发送策略",
       ConfigField("mall.message.site_enabled", "站内信开关", "bool", True),
       ConfigField("mall.message.sms_enabled", "通知短信开关", "bool", False, description="与 sms.enabled 同时开启才会发送通知短信"),
       ConfigField("mall.message.wechat_enabled", "微信通知开关", "bool", False),
       )
_group("features", "功能开关", "新能力灰度开关（默认关闭）",
       ConfigField("mall.features.selffetch", "自提与核销", "bool", False),
       ConfigField("mall.features.face_sheet", "电子面单", "bool", False),
       ConfigField("mall.features.print", "云打印", "bool", False),
       ConfigField("mall.features.wechat_ship_sync", "小程序发货信息同步", "bool", False),
       ConfigField(
           "mall.features.wechat_content_security",
           "微信内容安全校验",
           "bool",
           False,
           description="开启后用户聊天文本/图片、工单与评价会接入微信内容安全；生产环境禁止 mock",
       ),
       ConfigField("mall.features.live", "直播间", "bool", True),
       ConfigField("mall.features.sms_login", "短信验证码登录", "bool", False, description="预留；当前仅开放已登录账号发送验证码，不开放免密登录"),
       )
_group("sms", "短信服务", "阿里云/腾讯云/mock 短信通道与验证码策略",
       ConfigField("sms.enabled", "启用短信", "bool", False),
       ConfigField("sms.provider", "短信服务商", "select", "mock", options=("mock", "aliyun", "tencent")),
       ConfigField("sms.sign_name", "短信签名", "string", "SaleBot"),
       ConfigField("sms.template_code", "验证码模板 ID", "string", "SMS_000000001"),
       ConfigField("sms.access_key_id", "AccessKeyId / SecretId", "string", ""),
       ConfigField("sms.access_key_secret", "AccessKeySecret / SecretKey", "secret", "", sensitive=True),
       ConfigField("sms.sdk_app_id", "腾讯云 SmsSdkAppId", "string", ""),
       ConfigField("sms.region", "地域", "string", "cn-hangzhou"),
       ConfigField("sms.endpoint", "自定义接入点（可选）", "url", ""),
       ConfigField("sms.rate_limit_seconds", "同手机号发送间隔（秒）", "int", 60, min_value=10, max_value=3600),
       ConfigField("sms.daily_limit", "每日每手机号上限", "int", 10, min_value=1, max_value=100),
       ConfigField("sms.code_ttl_seconds", "验证码有效期（秒）", "int", 300, min_value=60, max_value=1800),
       )
_group("storage", "对象存储与 CDN", "本地/阿里云 OSS/腾讯云 COS/七牛，未配置时使用本地存储",
       ConfigField("storage.provider", "存储服务商", "select", "local", options=("local", "aliyun_oss", "tencent_cos", "qiniu")),
       ConfigField("storage.bucket", "Bucket", "string", ""),
       ConfigField("storage.region", "Region", "string", ""),
       ConfigField("storage.endpoint", "Endpoint", "string", ""),
       ConfigField("storage.access_key_id", "AccessKeyId", "string", ""),
       ConfigField("storage.access_key_secret", "AccessKeySecret", "secret", "", sensitive=True),
       ConfigField("storage.cdn_domain", "CDN 域名", "string", ""),
       ConfigField("storage.cdn_enabled", "使用 CDN 前缀", "bool", False),
       ConfigField("storage.path_prefix", "对象路径前缀", "string", "mall"),
       ConfigField("storage.public_base_url", "本地文件对外地址", "string", "", description="留空回退 APP_PUBLIC_BASE_URL"),
       ConfigField("storage.max_upload_mb", "上传大小上限（MB）", "int", 20, min_value=1, max_value=100),
       )
_group("wechat", "微信开放能力", "公众号、小程序与微信支付消息（按资质配置；未配置不阻塞主链路）",
       ConfigField("wechat.appid", "公众号 AppID", "string", ""),
       ConfigField("wechat.secret", "公众号 AppSecret", "secret", "", sensitive=True),
       ConfigField("wechat.token", "公众号服务器 Token", "secret", "", sensitive=True),
       ConfigField("wechat.aes_key", "公众号 EncodingAESKey", "secret", "", sensitive=True),
       ConfigField("wechat.mock", "公众号使用 mock", "bool", False),
       ConfigField("oa.auto_reply", "公众号自动回复规则", "json", [], description='[{"keyword":"人工","reply":"请留言"}]'),
       ConfigField("oa.menu", "公众号菜单配置", "json", {}, description="微信自定义菜单结构"),
       ConfigField("oa.welcome", "公众号关注欢迎语", "string", "欢迎关注"),
       ConfigField("mnp.appid", "小程序 AppID", "string", ""),
       ConfigField("mnp.secret", "小程序 AppSecret", "secret", "", sensitive=True),
       ConfigField("mnp.mock", "小程序使用 mock", "bool", False),
       ConfigField("mnp.content_security_enabled", "小程序内容安全检查", "bool", False),
       ConfigField("mnp.security_token", "内容安全回调 Token", "secret", "", sensitive=True, description="小程序消息推送服务器配置的 Token，用于回调验签"),
       ConfigField("mnp.security_aes_key", "内容安全回调 EncodingAESKey", "secret", "", sensitive=True, description="安全模式下使用；43 位，留空则仅支持明文模式"),
       ConfigField("mnp.subscribe_template_id", "订阅消息模板 ID", "string", ""),
       ConfigField(
           "mnp.subscribe_templates",
           "订阅消息场景模板",
           "json",
           {},
           description='{"order_shipped":{"template_id":"模板ID","page":"packages/order/detail?order_id={order_id}","fields":{"thing1":"{title}","character_string2":"{order_no}"}}}',
       ),
       ConfigField("mnp.ship_template_id", "发货信息同步模板 ID", "string", ""),
       ConfigField("mnp.ship_sync_enabled", "小程序发货信息同步", "bool", False),
       )
_group("map_service", "地图与客服", "地图组件与客服入口（未配置地图时展示地址文本）",
       ConfigField("map.provider", "地图服务商", "select", "none", options=("none", "amap", "tencent")),
       ConfigField("map.key", "地图 Key", "string", "", description="前端地图组件使用，未配置时隐藏地图"),
       ConfigField("service.phone", "客服电话", "string", ""),
       ConfigField("service.url", "客服链接", "url", ""),
       ConfigField("service.work_hours", "客服工作时间", "string", "9:00-18:00"),
       ConfigField("service.description", "客服说明", "text", ""),
       ConfigField("service.online_chat_enabled", "启用在线客服入口", "bool", True),
       )
_group("live", "直播配置", "直播间开关与微信直播适配",
       ConfigField("live.enabled", "直播开关", "bool", True),
       ConfigField("live.provider", "直播来源", "select", "local", options=("local", "wechat")),
       ConfigField("live.wechat_api_enabled", "微信小程序直播接口", "bool", False, description="需微信资质，未开启时走本地直播间降级"),
       )
_group("policy", "政策文本", "服务条款、隐私政策、售后政策（Markdown）",
       ConfigField("policy.service_content", "服务条款", "text", ""),
       ConfigField("policy.privacy_content", "隐私政策", "text", ""),
       ConfigField("policy.after_sale_content", "售后政策", "text", ""),
       )

_FIELDS_BY_KEY: dict[str, ConfigField] = {
    f.key: f for g in CONFIG_GROUPS.values() for f in g.fields
}


def _encode_value(field_def: ConfigField, value: Any) -> str:
    from app.platform.identity.auth import encrypt_text

    if field_def.type == "bool":
        raw = "true" if _coerce_bool(value) else "false"
    elif field_def.type == "json":
        raw = json.dumps(value if value is not None else field_def.default, ensure_ascii=False)
    elif field_def.type in {"int", "float"}:
        raw = str(value)
    else:
        raw = "" if value is None else str(value)
    if field_def.sensitive and raw:
        return _ENC_PREFIX + encrypt_text(raw)
    return raw


def _decode_value(field_def: ConfigField, raw: str | None, *, decrypt: bool = True) -> Any:
    from app.platform.identity.auth import decrypt_text

    if raw is None or raw == "":
        return field_def.default if field_def.type != "json" else field_def.default
    text = raw
    if text.startswith(_ENC_PREFIX):
        text = decrypt_text(text[len(_ENC_PREFIX):]) if decrypt else ""
    try:
        if field_def.type == "bool":
            return text.strip().lower() in {"1", "true", "yes", "on"}
        if field_def.type == "int":
            return int(float(text))
        if field_def.type == "float":
            return float(text)
        if field_def.type == "json":
            return json.loads(text) if text else field_def.default
    except (TypeError, ValueError):
        return field_def.default
    return text


def _coerce_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value or "").strip().lower() in {"1", "true", "yes", "on"}


def _validate_value(field_def: ConfigField, value: Any) -> Any:
    from app.shared.errors import DomainError

    if field_def.type == "bool":
        result: Any = _coerce_bool(value)
    elif field_def.type == "int":
        try:
            result = int(value)
        except (TypeError, ValueError):
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 必须是整数", 422) from None
    elif field_def.type == "float":
        try:
            result = float(value)
        except (TypeError, ValueError):
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 必须是数字", 422) from None
    elif field_def.type == "select":
        result = str(value or "")
        if result not in field_def.options:
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 只能取 {', '.join(field_def.options)}", 422)
    elif field_def.type == "json":
        if isinstance(value, str):
            try:
                value = json.loads(value) if value.strip() else field_def.default
            except ValueError:
                raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 不是合法 JSON", 422) from None
        if field_def.default is not None and type(value) is not type(field_def.default):
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 类型与默认值不一致", 422)
        result = value
    elif field_def.type == "url":
        result = str(value or "").strip()[:512]
        if result and not (result.startswith("http://") or result.startswith("https://") or result.startswith("/")):
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 必须是 http(s) 或站内路径", 422)
    else:
        limit = 20000 if field_def.type == "text" else 512
        result = str(value if value is not None else "").strip()[:limit]
    if field_def.type in {"int", "float"}:
        if field_def.min_value is not None and result < field_def.min_value:
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 不能小于 {field_def.min_value}", 422)
        if field_def.max_value is not None and result > field_def.max_value:
            raise DomainError("MALL_CONFIG_INVALID", f"{field_def.label} 不能大于 {field_def.max_value}", 422)
    return result


async def _read_rows(*, decrypt: bool = True) -> dict[str, str]:
    from app.bootstrap.models import SystemConfig

    keys = list(_FIELDS_BY_KEY.keys())
    async with _ConfigSession() as db:
        rows = (await db.execute(select(SystemConfig).where(SystemConfig.config_key.in_(keys)))).scalars().all()
    return {row.config_key: _decode_value(_FIELDS_BY_KEY[row.config_key], row.config_value, decrypt=True) for row in rows if row.config_key in _FIELDS_BY_KEY} | ({})


async def get_setting(key: str, default: Any = None) -> Any:
    field_def = _FIELDS_BY_KEY.get(key)
    if field_def is None:
        raise DomainError("MALL_CONFIG_UNKNOWN", f"未知配置键 {key}", 422)
    from app.bootstrap.models import SystemConfig

    async with _ConfigSession() as db:
        row = await db.get(SystemConfig, key)
    if row is None:
        return field_def.default if default is None else default
    return _decode_value(field_def, row.config_value)


async def get_group_settings(group: str) -> dict[str, Any]:
    definition = CONFIG_GROUPS.get(group)
    if definition is None:
        raise DomainError("MALL_CONFIG_UNKNOWN", f"未知配置分组 {group}", 404)
    from app.bootstrap.models import SystemConfig

    keys = [f.key for f in definition.fields]
    async with _ConfigSession() as db:
        rows = (await db.execute(select(SystemConfig).where(SystemConfig.config_key.in_(keys)))).scalars().all()
    stored = {row.config_key: row for row in rows}
    items: list[dict[str, Any]] = []
    values: dict[str, Any] = {}
    for field_def in definition.fields:
        row = stored.get(field_def.key)
        value = _decode_value(field_def, row.config_value if row else None)
        values[field_def.key] = value
        shown: Any = value
        if field_def.sensitive:
            shown = "******" if (row and row.config_value) else ""
        items.append({
            "key": field_def.key, "label": field_def.label, "type": field_def.type,
            "value": shown, "sensitive": field_def.sensitive,
            "has_value": bool(row and row.config_value),
            "options": list(field_def.options),
            "min": field_def.min_value, "max": field_def.max_value,
            "description": field_def.description,
            "version": int(row.version or 1) if row else 0,
        })
    return {"group": group, "label": definition.label, "description": definition.description, "items": items, "values": values}


async def save_group_settings(group: str, values: dict[str, Any], *, actor_id: str = "", actor_role: str = "admin") -> dict[str, Any]:
    definition = CONFIG_GROUPS.get(group)
    if definition is None:
        raise DomainError("MALL_CONFIG_UNKNOWN", f"未知配置分组 {group}", 404)
    if not isinstance(values, dict):
        raise DomainError("VALIDATION_ERROR", "values 必须是对象", 422)
    known = {f.key: f for f in definition.fields}
    unknown = [k for k in values if k not in known]
    if unknown:
        raise DomainError("MALL_CONFIG_INVALID", f"包含未登记配置键: {', '.join(unknown[:5])}", 422)
    from app.bootstrap.models import SystemConfig

    changed: list[str] = []
    async with _ConfigSession() as db:
        async with db.begin():
            for key, raw_value in values.items():
                field_def = known[key]
                if field_def.sensitive and isinstance(raw_value, str) and raw_value in {_KEEP, "", "******"}:
                    continue
                if isinstance(raw_value, str) and raw_value == _CLEAR:
                    raw_value = ""
                validated = _validate_value(field_def, raw_value)
                encoded = _encode_value(field_def, validated)
                row = await db.get(SystemConfig, key)
                if row is None:
                    row = SystemConfig(
                        config_key=key,
                        config_value=encoded,
                        value_type=field_def.type,
                        category="mall" if key.startswith("mall.") else key.split(".")[0],
                        description=field_def.label,
                        is_sensitive=field_def.sensitive,
                        version=1,
                        updated_by=actor_id,
                    )
                    db.add(row)
                else:
                    if row.config_value == encoded:
                        continue
                    row.config_value = encoded
                    row.is_sensitive = field_def.sensitive
                    row.value_type = field_def.type
                    row.description = field_def.label
                    row.version = int(row.version or 1) + 1
                    row.updated_by = actor_id
                changed.append(key)
            await db.flush()
    if changed and actor_id:
        try:
            from app.platform.audit.service import audit

            await audit(actor_id, actor_role, "mall.settings.update", "system_config", group, after={"changed_keys": changed})
        except Exception as exc:  # noqa: BLE001 - 审计失败不影响已保存配置
            _logger.warning("settings audit failed: %s", exc)
    result = await get_group_settings(group)
    result["changed"] = changed
    return result


async def get_public_settings() -> dict[str, Any]:
    """用户端可见配置：站点、客服、地图与功能开关（不返回任何密钥）。"""
    site = (await get_group_settings("site"))["values"]
    map_group = (await get_group_settings("map_service"))["values"]
    enabled_map = map_group.get("map.provider") not in {None, "", "none"} and bool(map_group.get("map.key"))
    service = (await get_group_settings("map_service"))["values"]
    features = (await get_group_settings("features"))["values"]
    return {
        "site": site,
        "service": {k: v for k, v in service.items() if k.startswith("service.")},
        "map": {"enabled": enabled_map, "provider": map_group.get("map.provider") if enabled_map else "none", "key": map_group.get("map.key") if enabled_map else ""},
        "features": features,
    }


async def feature_enabled(key: str) -> bool:
    full = key if key in _FIELDS_BY_KEY else f"mall.features.{key}"
    return bool(await get_setting(full, False))


async def ensure_feature(key: str, message: str = "") -> None:
    if not await feature_enabled(key):
        raise DomainError("MALL_FEATURE_DISABLED", message or f"功能 {key} 未开启，请在后台配置中启用", 409)


__all__.extend([
    "CONFIG_GROUPS", "ConfigField", "ConfigGroup", "ensure_feature", "feature_enabled",
    "get_group_settings", "get_public_settings", "get_setting", "save_group_settings",
])
