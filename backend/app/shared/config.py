from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BACKEND_DIR / ".env")


def _bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


@dataclass(frozen=True)
class ImageSettings:
    """图像识别域配置（自 imageIdentify 移植，键名统一加 IMAGE_ 前缀）。"""

    enabled: bool = field(default_factory=lambda: _bool("IMAGE_ENABLED", True))
    persistence_enabled: bool = field(default_factory=lambda: _bool("IMAGE_PERSISTENCE_ENABLED", True))
    max_file_size_mb: int = field(default_factory=lambda: _int("IMAGE_MAX_FILE_SIZE_MB", 10))
    max_download_size_mb: int = field(default_factory=lambda: _int("IMAGE_MAX_DOWNLOAD_SIZE_MB", 10))
    max_images_per_request: int = field(default_factory=lambda: _int("IMAGE_MAX_IMAGES_PER_REQUEST", 9))
    max_total_upload_mb: int = field(default_factory=lambda: _int("IMAGE_MAX_TOTAL_UPLOAD_MB", 50))
    url_max_redirects: int = field(default_factory=lambda: _int("IMAGE_URL_MAX_REDIRECTS", 3))
    url_allowed_ports: frozenset[int] = field(
        default_factory=lambda: frozenset(
            int(x) for x in os.getenv("IMAGE_URL_ALLOWED_PORTS", "80,443").split(",") if x.strip()
        )
    )
    max_base64_chars: int = field(default_factory=lambda: _int("IMAGE_MAX_BASE64_CHARS", 20_000_000))
    daily_quota_per_account: int = field(default_factory=lambda: _int("IMAGE_DAILY_QUOTA_PER_ACCOUNT", 200))
    # W4-2 低置信阈值：结果置信度低于该值时打「待确认」标记（注入对话上下文提示核实）
    confidence_threshold: float = field(default_factory=lambda: _float("IMAGE_CONFIDENCE_THRESHOLD", 0.6))
    admission_concurrency: int = field(default_factory=lambda: _int("IMAGE_ADMISSION_CONCURRENCY", 32))
    admission_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_ADMISSION_TIMEOUT_SEC", 60.0))
    workflow_concurrency: int = field(default_factory=lambda: _int("IMAGE_WORKFLOW_CONCURRENCY", 24))
    workflow_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_WORKFLOW_TIMEOUT_SEC", 60.0))
    download_concurrency: int = field(default_factory=lambda: _int("IMAGE_DOWNLOAD_CONCURRENCY", 16))
    download_queue_timeout_sec: float = field(
        default_factory=lambda: _float("IMAGE_DOWNLOAD_QUEUE_TIMEOUT_SEC", 10.0)
    )
    pdf_concurrency: int = field(default_factory=lambda: _int("IMAGE_PDF_CONCURRENCY", 4))
    pdf_queue_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_PDF_QUEUE_TIMEOUT_SEC", 60.0))
    pdf_max_pages: int = field(default_factory=lambda: _int("IMAGE_PDF_MAX_PAGES", 20))
    url_connect_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_URL_CONNECT_TIMEOUT_SEC", 8.0))
    url_read_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_URL_READ_TIMEOUT_SEC", 15.0))
    url_total_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_URL_TOTAL_TIMEOUT_SEC", 35.0))
    url_retry_times: int = field(default_factory=lambda: _int("IMAGE_URL_RETRY_TIMES", 2))
    request_deadline_sec: float = field(default_factory=lambda: _float("IMAGE_REQUEST_DEADLINE_SEC", 115.0))
    skip_extract_budget_sec: float = field(default_factory=lambda: _float("IMAGE_SKIP_EXTRACT_BUDGET_SEC", 10.0))
    graph_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_GRAPH_TIMEOUT_SEC", 90.0))
    extract_call_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_EXTRACT_CALL_TIMEOUT_SEC", 45.0))
    call_min_budget_sec: float = field(default_factory=lambda: _float("IMAGE_CALL_MIN_BUDGET_SEC", 0.5))
    shutdown_drain_sec: float = field(default_factory=lambda: _float("IMAGE_SHUTDOWN_DRAIN_SEC", 5.0))
    extract_retry_times: int = field(default_factory=lambda: _int("IMAGE_EXTRACT_RETRY_TIMES", 3))
    extract_retry_backoff_sec: float = field(default_factory=lambda: _float("IMAGE_EXTRACT_RETRY_BACKOFF_SEC", 1.0))
    extract_retry_jitter: float = field(default_factory=lambda: _float("IMAGE_EXTRACT_RETRY_JITTER", 0.3))
    extract_temperature: float = field(default_factory=lambda: _float("IMAGE_EXTRACT_TEMPERATURE", 0.0))
    extract_max_tokens: int = field(default_factory=lambda: _int("IMAGE_EXTRACT_MAX_TOKENS", 8192))
    extract_max_tokens_floor: int = field(default_factory=lambda: _int("IMAGE_EXTRACT_MAX_TOKENS_FLOOR", 2048))
    fail_cooldown_sec: int = field(default_factory=lambda: _int("IMAGE_FAIL_COOLDOWN_SEC", 300))
    prompt_extractor: str = field(default_factory=lambda: os.getenv("IMAGE_PROMPT_EXTRACTOR", "image/shopping_analyze_v1"))
    cache_ttl_sec: int = field(default_factory=lambda: _int("IMAGE_CACHE_TTL_SEC", 86400))
    cache_key_prefix: str = field(default_factory=lambda: os.getenv("IMAGE_CACHE_KEY_PREFIX", "sb:image:analysis:"))
    fail_key_prefix: str = field(default_factory=lambda: os.getenv("IMAGE_FAIL_KEY_PREFIX", "sb:image:failcd:"))
    consistency_retry_times: int = field(default_factory=lambda: _int("IMAGE_CONSISTENCY_RETRY_TIMES", 3))
    consistency_retry_backoff_sec: float = field(
        default_factory=lambda: _float("IMAGE_CONSISTENCY_RETRY_BACKOFF_SEC", 0.2)
    )
    consistency_retry_jitter: float = field(default_factory=lambda: _float("IMAGE_CONSISTENCY_RETRY_JITTER", 0.3))
    log_retention_days: int = field(default_factory=lambda: _int("IMAGE_LOG_RETENTION_DAYS", 30))
    monitor_error_buffer_size: int = field(default_factory=lambda: _int("IMAGE_MONITOR_ERROR_BUFFER_SIZE", 1000))
    monitor_error_bucket_keep: int = field(default_factory=lambda: _int("IMAGE_MONITOR_ERROR_BUCKET_KEEP", 180))
    monitor_error_min_level: str = field(default_factory=lambda: os.getenv("IMAGE_MONITOR_ERROR_MIN_LEVEL", "WARNING"))
    monitor_message_max_len: int = field(default_factory=lambda: _int("IMAGE_MONITOR_MESSAGE_MAX_LEN", 500))
    monitor_probe_timeout_sec: float = field(default_factory=lambda: _float("IMAGE_MONITOR_PROBE_TIMEOUT_SEC", 8.0))
    simulate_enabled: bool = field(default_factory=lambda: _bool("IMAGE_SIMULATE_ENABLED", True))
    simulate_allow_persist: bool = field(default_factory=lambda: _bool("IMAGE_SIMULATE_ALLOW_PERSIST", False))
    simulate_max_images: int = field(default_factory=lambda: _int("IMAGE_SIMULATE_MAX_IMAGES", 3))
    # 聊天发图已统一同步调用 analyze_image 工具，原 auto_analyze_on_chat 开关已移除


@dataclass(frozen=True)
class Settings:
    image: ImageSettings = field(default_factory=ImageSettings)
    env: str = field(default_factory=lambda: os.getenv("ENV", "dev"))
    business_profile: str = field(default_factory=lambda: os.getenv("BUSINESS_PROFILE", "commerce"))
    # P2 商品检索后端：sql（默认，SQL like）| es（外部检索服务，未配置 URL 时降级 sql）
    mall_search_backend: str = field(default_factory=lambda: os.getenv("MALL_SEARCH_BACKEND", "sql"))
    mall_search_es_url: str = field(default_factory=lambda: os.getenv("MALL_SEARCH_ES_URL", ""))
    # P3 支付网关回调密钥与快递 100
    mall_gateway_secret: str = field(default_factory=lambda: os.getenv("MALL_GATEWAY_SECRET", ""))
    express100_key: str = field(default_factory=lambda: os.getenv("EXPRESS100_KEY", ""))

    app_port: int = field(default_factory=lambda: _int("APP_PORT", 8100))
    mysql_host: str = field(default_factory=lambda: os.getenv("MYSQL_HOST", "127.0.0.1"))
    mysql_port: int = field(default_factory=lambda: _int("MYSQL_PORT", 13307))
    mysql_user: str = field(default_factory=lambda: os.getenv("MYSQL_USER", "root"))
    mysql_password: str = field(default_factory=lambda: os.getenv("MYSQL_PASSWORD", "salebot_root"))
    mysql_db: str = field(default_factory=lambda: os.getenv("MYSQL_DB", "salebot"))
    redis_host: str = field(default_factory=lambda: os.getenv("REDIS_HOST", "127.0.0.1"))
    redis_port: int = field(default_factory=lambda: _int("REDIS_PORT", 16380))
    mongo_uri: str = field(default_factory=lambda: os.getenv("MONGO_URI", "mongodb://127.0.0.1:17018"))
    mongo_db: str = field(default_factory=lambda: os.getenv("MONGO_DB", "salebot"))
    session_ttl: int = field(default_factory=lambda: _int("AUTH_SESSION_TTL_SECONDS", 43200))
    mobile_access_ttl: int = field(default_factory=lambda: _int("MOBILE_ACCESS_TTL_SECONDS", 900))
    mobile_refresh_ttl: int = field(default_factory=lambda: _int("MOBILE_REFRESH_TTL_SECONDS", 30 * 24 * 3600))
    mobile_refresh_max_ttl: int = field(default_factory=lambda: _int("MOBILE_REFRESH_MAX_TTL_SECONDS", 90 * 24 * 3600))
    mobile_token_pepper: str = field(
        default_factory=lambda: os.getenv("MOBILE_TOKEN_PEPPER") or os.getenv("FIELD_CRYPTO_KEY", "dev-only")
    )
    push_provider: str = field(default_factory=lambda: os.getenv("PUSH_PROVIDER", "auto"))
    expo_push_access_token: str = field(default_factory=lambda: os.getenv("EXPO_PUSH_ACCESS_TOKEN", ""))
    expo_push_api_url: str = field(
        default_factory=lambda: os.getenv("EXPO_PUSH_API_URL", "https://exp.host/--/api/v2/push/send")
    )
    push_http_timeout_seconds: float = field(default_factory=lambda: _float("PUSH_HTTP_TIMEOUT_SECONDS", 10.0))
    # 微信支付 v3（小程序 JSAPI）。生产密钥只能经环境变量或密钥管理注入。
    wechat_pay_enabled: bool = field(default_factory=lambda: _bool("WECHAT_PAY_ENABLED", False))
    wechat_pay_appid: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_APPID", ""))
    wechat_pay_mchid: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_MCHID", ""))
    wechat_pay_serial_no: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_SERIAL_NO", ""))
    wechat_pay_private_key: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_PRIVATE_KEY", ""))
    wechat_pay_apiv3_key: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_API_V3_KEY", ""))
    wechat_pay_platform_cert: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_PLATFORM_CERT", ""))
    wechat_pay_notify_url: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_NOTIFY_URL", ""))
    wechat_pay_refund_notify_url: str = field(default_factory=lambda: os.getenv("WECHAT_PAY_REFUND_NOTIFY_URL", ""))
    wechat_pay_timeout_seconds: float = field(default_factory=lambda: _float("WECHAT_PAY_TIMEOUT_SECONDS", 10.0))
    mfa_enforced: bool = field(default_factory=lambda: _bool("MFA_ENFORCED", False))
    mfa_enrollment_policy: str = field(
        default_factory=lambda: os.getenv("MFA_ENROLLMENT_POLICY", "admin_approval" if os.getenv("ENV") == "prod" else "open")
    )
    cookie_secure: bool = field(default_factory=lambda: _bool("COOKIE_SECURE", os.getenv("ENV") == "prod"))
    upload_url_ttl_seconds: int = field(default_factory=lambda: _int("UPLOAD_URL_TTL_SECONDS", 3600))
    telemetry_rate_limit_per_min: int = field(default_factory=lambda: _int("TELEMETRY_RATE_LIMIT_PER_MIN", 60))
    widget_public_key: str = field(default_factory=lambda: os.getenv("WIDGET_PUBLIC_KEY", "salebot-demo-widget"))
    channel_webhook_token: str = field(default_factory=lambda: os.getenv("CHANNEL_WEBHOOK_TOKEN", "dev-channel-token"))
    smtp_host: str = field(default_factory=lambda: os.getenv("SMTP_HOST", ""))
    smtp_port: int = field(default_factory=lambda: _int("SMTP_PORT", 465))
    smtp_user: str = field(default_factory=lambda: os.getenv("SMTP_USER", ""))
    smtp_password: str = field(default_factory=lambda: os.getenv("SMTP_PASSWORD", ""))
    smtp_from: str = field(default_factory=lambda: os.getenv("SMTP_FROM", "SaleBot <noreply@localhost>"))
    candidate_delivery_max_attempts: int = field(default_factory=lambda: _int("CANDIDATE_DELIVERY_MAX_ATTEMPTS", 8))
    cookie_name: str = field(default_factory=lambda: os.getenv("AUTH_COOKIE_NAME", "salebot_sid"))
    csrf_cookie: str = field(default_factory=lambda: os.getenv("AUTH_CSRF_COOKIE", "salebot_csrf"))
    field_crypto_key: str = field(default_factory=lambda: os.getenv("FIELD_CRYPTO_KEY", "dev-only"))
    internal_token: str = field(default_factory=lambda: os.getenv("INTERNAL_TOKEN", "salebot-internal"))
    rag_provider: str = field(default_factory=lambda: os.getenv("RAG_PROVIDER", "generic"))
    rag_base_url: str = field(default_factory=lambda: os.getenv("RAG_BASE_URL", ""))
    rag_api_key: str = field(default_factory=lambda: os.getenv("RAG_API_KEY", ""))
    rag_search_path: str = field(default_factory=lambda: os.getenv("RAG_SEARCH_PATH", ""))
    rag_upload_path: str = field(default_factory=lambda: os.getenv("RAG_UPLOAD_PATH", ""))
    rag_files_path: str = field(default_factory=lambda: os.getenv("RAG_FILES_PATH", ""))
    rag_health_path: str = field(default_factory=lambda: os.getenv("RAG_HEALTH_PATH", "/health"))
    rag_timeout: float = field(default_factory=lambda: _float("RAG_TIMEOUT_SECONDS", 10.0))
    rag_connect_timeout: float = field(default_factory=lambda: _float("RAG_CONNECT_TIMEOUT_SECONDS", 3.0))
    rag_upload_timeout: float = field(default_factory=lambda: _float("RAG_UPLOAD_TIMEOUT_SECONDS", 120.0))
    rag_max_retries: int = field(default_factory=lambda: _int("RAG_MAX_RETRIES", 2))
    rag_max_concurrency: int = field(default_factory=lambda: _int("RAG_MAX_CONCURRENCY", 16))
    llm_api_key: str = field(default_factory=lambda: os.getenv("LLM_API_KEY", ""))
    llm_base_url: str = field(default_factory=lambda: os.getenv("LLM_BASE_URL", ""))
    llm_model: str = field(default_factory=lambda: os.getenv("LLM_MODEL", "qwen-turbo"))
    llm_providers_raw: str = field(default_factory=lambda: os.getenv("LLM_PROVIDERS", ""))
    llm_connect_timeout: float = field(default_factory=lambda: _float("LLM_CONNECT_TIMEOUT_SECONDS", 5.0))
    llm_max_concurrency: int = field(default_factory=lambda: _int("LLM_MAX_CONCURRENCY", 20))
    llm_rpm: int = field(default_factory=lambda: _int("LLM_RPM", 0))
    llm_retries: int = field(default_factory=lambda: _int("LLM_RETRIES", 1))
    llm_circuit_threshold: int = field(default_factory=lambda: _int("LLM_CIRCUIT_FAILURE_THRESHOLD", 3))
    llm_circuit_cooldown: float = field(default_factory=lambda: _float("LLM_CIRCUIT_COOLDOWN_SECONDS", 30.0))
    llm_embedding_model: str = field(default_factory=lambda: os.getenv("LLM_EMBEDDING_MODEL", ""))
    auto_transfer: bool = field(default_factory=lambda: _bool("AUTO_TRANSFER_ENABLED", True))
    auto_approve: bool = field(default_factory=lambda: _bool("CANDIDATE_AUTO_APPROVE_ENABLED", True))
    auto_sample_rate: float = field(default_factory=lambda: _float("CANDIDATE_AUTO_APPROVE_QA_SAMPLE_RATE", 0.1))
    auto_daily_limit: int = field(default_factory=lambda: _int("CANDIDATE_AUTO_APPROVE_DAILY_LIMIT", 30))
    candidate_ttl: int = field(default_factory=lambda: _int("CANDIDATE_TTL_SECONDS", 86400))
    candidate_lease: int = field(default_factory=lambda: _int("CANDIDATE_LEASE_SECONDS", 600))
    handoff_timeout: int = field(default_factory=lambda: _int("HANDOFF_TIMEOUT_SECONDS", 1800))
    agent_accept_timeout: int = field(default_factory=lambda: _int("AGENT_ACCEPT_TIMEOUT_SECONDS", 60))
    agent_decline_cooldown: int = field(default_factory=lambda: _int("AGENT_DECLINE_COOLDOWN_SECONDS", 86400))
    capacity_enforce: bool = field(default_factory=lambda: _bool("CAPACITY_ENFORCE", True))
    generation_guard_pending_ttl: int = field(default_factory=lambda: _int("GENERATION_GUARD_PENDING_TTL", 300))
    generation_guard_result_ttl: int = field(default_factory=lambda: _int("GENERATION_GUARD_RESULT_TTL", 900))
    rbac_cache_ttl: int = field(default_factory=lambda: _int("RBAC_CACHE_TTL_SECONDS", 60))
    retention_enabled: bool = field(default_factory=lambda: _bool("RETENTION_ENABLED", True))
    offline_ttl: int = field(default_factory=lambda: _int("OFFLINE_MESSAGE_TTL_SECONDS", 604800))
    scheduler_enabled: bool = field(default_factory=lambda: _bool("SCHEDULER_ENABLED", True))
    scheduler_interval: int = field(default_factory=lambda: _int("SCHEDULER_INTERVAL_SECONDS", 30))
    # W7-2 优雅停机：停机时等待 in-flight 调度任务与连接清理的宽限秒数
    shutdown_grace_seconds: int = field(default_factory=lambda: _int("APP_SHUTDOWN_GRACE_SECONDS", 10))
    # W7-3 全局限流（固定窗口桶，Redis 后端，窗口 60s）：0/负数关闭该规则
    rate_limit_enabled: bool = field(default_factory=lambda: _bool("RATE_LIMIT_ENABLED", True))
    rate_limit_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_PER_MINUTE", 1200))
    rate_limit_login_per_minute: int = field(default_factory=lambda: _int("RATE_LIMIT_LOGIN_PER_MINUTE", 20))
    # W7-6 outbox 原语：消费批大小与死信阈值
    outbox_batch_size: int = field(default_factory=lambda: _int("OUTBOX_BATCH_SIZE", 50))
    outbox_max_attempts: int = field(default_factory=lambda: _int("OUTBOX_MAX_ATTEMPTS", 5))
    # W5-3 审计推送：SIEM/Webhook sink 列表（JSON 数组或逗号分隔；空 = 不推送）
    audit_forward_sinks: str = field(default_factory=lambda: os.getenv("AUDIT_FORWARD_SINKS", ""))
    # W2-1 质检评分卡：坐席首响 SLA（秒），超时扣罚
    service_quality_first_response_sla_seconds: int = field(default_factory=lambda: _int("SERVICE_QUALITY_FIRST_RESPONSE_SLA_SECONDS", 120))
    # W3-1 营销自动化兜底扫描：false（默认）走事件驱动 outbox；true 恢复轮询扫描
    mall_marketing_fallback_scan: bool = field(default_factory=lambda: _bool("MALL_MARKETING_FALLBACK_SCAN", False))
    # W7-7/W7-8 部署角色与执行器：role=all|api|worker；executor=inprocess|stream
    salebot_role: str = field(default_factory=lambda: os.getenv("SALEBOT_ROLE", "all"))
    executor_backend: str = field(default_factory=lambda: os.getenv("SALEBOT_EXECUTOR", "inprocess"))
    rag_failure_handoff_threshold: int = field(default_factory=lambda: _int("RAG_FAILURE_HANDOFF_THRESHOLD", 2))
    prompt_isolation_enabled: bool = field(default_factory=lambda: _bool("PROMPT_ISOLATION_ENABLED", True))
    injection_tag_enabled: bool = field(default_factory=lambda: _bool("INJECTION_TAG_ENABLED", True))
    memory_legacy_write: bool = field(default_factory=lambda: _bool("MEMORY_LEGACY_WRITE", False))
    memory_context_timeout_sec: float = field(default_factory=lambda: _float("MEMORY_CONTEXT_TIMEOUT_SEC", 3.0))
    handoff_auto_suppress_seconds: int = field(default_factory=lambda: _int("HANDOFF_AUTO_SUPPRESS_SECONDS", 86400))
    handoff_confirm_accept_enabled: bool = field(default_factory=lambda: _bool("HANDOFF_CONFIRM_ACCEPT_ENABLED", True))
    persona_speech_learning_enabled: bool = field(default_factory=lambda: _bool("PERSONA_SPEECH_LEARNING_ENABLED", True))
    persona_speech_min_answer_length: int = field(default_factory=lambda: _int("PERSONA_SPEECH_MIN_ANSWER_LENGTH", 12))
    persona_speech_inject_count: int = field(default_factory=lambda: _int("PERSONA_SPEECH_INJECT_COUNT", 4))
    persona_speech_max_per_bucket: int = field(default_factory=lambda: _int("PERSONA_SPEECH_MAX_PER_BUCKET", 100))
    mall_banner_interval_seconds: int = field(default_factory=lambda: _int("MALL_BANNER_INTERVAL_SECONDS", 5))
    cors_origins: list[str] = field(default_factory=lambda: [
        x.strip() for x in os.getenv(
            "CORS_ORIGINS",
            "http://localhost:5273,http://localhost:5274,http://localhost:5275,http://localhost:5276,"
            "http://localhost:8081,http://127.0.0.1:8081",
        ).split(",") if x.strip()
    ])

    @property
    def database_url(self) -> str:
        return (
            f"mysql+aiomysql://{self.mysql_user}:{self.mysql_password}"
            f"@{self.mysql_host}:{self.mysql_port}/{self.mysql_db}?charset=utf8mb4"
        )

    @property
    def root_dir(self) -> Path:
        return Path(__file__).resolve().parents[2]


settings = Settings()

# 兼容 SaleHelper 移植模块读取的 `from app.core.config import config` 命名空间。
from types import SimpleNamespace  # noqa: E402

config = SimpleNamespace(
    MEMORY_COMMITMENT_DEDUP_THRESHOLD=_float("MEMORY_COMMITMENT_DEDUP_THRESHOLD", 0.85),
    MEMORY_DECAY_HALF_LIFE_DAYS=_float("MEMORY_DECAY_HALF_LIFE_DAYS", 90.0),
    EVENT_MEMORY_VECTOR_ENABLED=_bool("EVENT_MEMORY_VECTOR_ENABLED", True),
    SALEHELPER_COMPLIANCE_AGENT_LLM_ENABLED=_bool("COMPLIANCE_AGENT_LLM_ENABLED", True),
    SALEHELPER_COMPLIANCE_LLM_JUDGE_ENABLED=_bool("COMPLIANCE_LLM_JUDGE_ENABLED", True),
    SALEHELPER_COMPLIANCE_LLM_JUDGE_TIMEOUT_S=_float("COMPLIANCE_LLM_JUDGE_TIMEOUT_S", 20.0),
    SALEHELPER_COMPLIANCE_AGENT_LLM_TIMEOUT_S=_float("COMPLIANCE_AGENT_LLM_TIMEOUT_S", 20.0),
    VISION_API_BASE=os.getenv("VISION_API_BASE", ""),
    VISION_MODEL=os.getenv("VISION_MODEL", "qwen3-vl-plus"),
    VISION_API_KEY=os.getenv("VISION_API_KEY", ""),
    VISION_USE_GATEWAY=_bool("VISION_USE_GATEWAY", True),
    VISION_TIMEOUT_SECONDS=_float("VISION_TIMEOUT_SECONDS", 60.0),
    VISION_MAX_CONCURRENCY=_int("VISION_MAX_CONCURRENCY", 4),
    VISION_ACQUIRE_TIMEOUT_SECONDS=_float("VISION_ACQUIRE_TIMEOUT_SECONDS", 10.0),
)
