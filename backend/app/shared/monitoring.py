"""SaleHelper 移植模块使用的 Prometheus 指标定义。"""

from prometheus_client import Counter, Gauge, Histogram

VISION_INFLIGHT = Gauge("salebot_vision_inflight", "Vision in-flight calls", ["name"])
VISION_REJECTED = Counter("salebot_vision_rejected_total", "Vision rejected calls", ["name"])
VISION_EXTRACTED = Counter("salebot_vision_extracted_total", "Vision structured extractions", ["result"])
VISION_EXTRACT_FAILED = Counter("salebot_vision_extract_failed_total", "Vision extraction failures", ["reason"])

MEMORY_QUERY = Counter("salebot_memory_query_total", "Memory query calls", ["source", "result"])
EVENT_VECTOR_OPS = Counter("salebot_event_vector_ops_total", "Event vector index/recall ops", ["op", "result"])
MEMORY_DIGEST_BUILD = Counter("salebot_memory_digest_build_total", "Memory digest builds", ["result"])
MEMORY_EXTRACTION = Counter("salebot_memory_extraction_total", "Memory extraction calls", ["result"])
LLM_REQUEST_DURATION = Histogram("salebot_legacy_llm_request_duration_seconds", "Legacy LLM request duration")
COMPLIANCE_AUDIT = Counter("salebot_compliance_audit_total", "Compliance audit findings", ["level", "rule"])
COMPLIANCE_BLOCKED = Counter("salebot_compliance_blocked_total", "Compliance blocked outputs", ["rule"])
EVAL_SCORE = Histogram("salebot_eval_score", "Evaluation weighted score", ["rubric", "judge_model"])
