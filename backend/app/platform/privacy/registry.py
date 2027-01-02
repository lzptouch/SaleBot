"""隐私边界相关的固定元数据。"""

from __future__ import annotations

MONGO_COLLECTIONS = {
    "conversations",
    "sales_messages",
    "memory_events",
    "memory_facts",
    "memory_summaries",
    "events",
    "unified_facts",
    "user_facts",
    "message_feedback",
    "vision_annotations",
    "eval_cases",
    "eval_runs",
    "eval_results",
    "compliance_reviews",
    "llm_usage",
    "client_errors",
    "web_vitals",
    "uploaded_files",
    "persona_speech_examples",
}

LOCAL_ONLY_DATA = {
    "note": "以下内容只保存在当前设备上，不会包含在服务端导出中；请在对应端清除本机数据或退出登录。",
    "user_web": [
        {"name": "聊天草稿", "storage": "IndexedDB", "content": "未发送的销售/客服聊天草稿", "clear": "个人资料页“清除本机数据”或退出登录"},
        {"name": "立即购买意图", "storage": "sessionStorage", "content": "商品规格与数量（不含地址和价格）", "clear": "下单完成、取消或退出登录"},
        {"name": "会话 Cookie", "storage": "浏览器 Cookie", "content": "当前端的会话标识与 CSRF 标识", "clear": "退出登录"},
    ],
    "user_mobile": [
        {"name": "登录令牌", "storage": "Keychain / Keystore", "content": "access/refresh 令牌与过期时间", "clear": "退出登录或清除本机数据"},
        {"name": "随机安装标识", "storage": "Keychain / Keystore", "content": "随机 UUID，服务端用于设备绑定", "clear": "卸载应用或清除本机数据"},
        {"name": "隐私同意记录", "storage": "Keychain / Keystore", "content": "隐私政策版本与同意时间", "clear": "清除本机数据后重新同意"},
    ],
    "staff_web": [
        {"name": "会话 Cookie", "storage": "浏览器 Cookie", "content": "按端隔离的会话标识与 CSRF 标识", "clear": "退出登录"},
    ],
}

EXPORT_EXCLUSIONS = [
    "密码哈希、MFA 密钥与恢复码、access/refresh 令牌、设备推送令牌等安全凭据",
    "其他用户的数据以及员工/审核员的内部身份信息",
    "内部审计日志、LLM 用量、评测/标注派生数据、客户端遥测等运营数据（按适用隐私政策另行处理）",
]

RETAINED_FINANCIAL_DATA = [
    "订单与订单明细（金额、状态、商品快照；收货人、地址、备注等个人信息会被清除）",
    "支付流水（金额、状态、时间；支付渠道原始载荷与渠道交易号会被清除）",
    "退款/售后与充值记录（金额、状态、时间；自由文本、凭证图片与渠道明细会被清除）",
    "提现与佣金记录（金额、状态、时间；收款账户与备注会被清除）",
]
