# 13 · 可观测性与成本

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：双轨指标、日志、探针、遥测与成本
> - 状态：**✅ 已实现**
> - 实现证据：自研指标注册表、官方监控指标定义、`llm_usage`
> - 关键缺口 / 偏差：双轨合并导出 + 门禁双向校验；遗留前缀指标已消除（SB-18）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐项说明自研指标注册表、官方 Prometheus 客户端、日志与健康探针、前端遥测、LLM 用量与成本，以及绩效数据失真的根因。
> **事实基准**：2026-12-19 当前代码（`/metrics` 实测抓取），按 自研指标注册表、官方监控定义、应用入口、系统路由、LLM 网关与评测结果存储的实现单元 逐函数核对。核心缺陷 **SB-07、SB-16、SB-18**。

---

## 一、双轨指标架构（SB-07 已修复）

SaleBot 存在两套指标实现，但**导出端点已合并**：自研内存注册表与官方 `prometheus_client` 默认注册表在同一响应中按指标名去重输出。

```mermaid
flowchart TB
    subgraph CODE["业务埋点"]
        A1["HTTP / LLM / RAG / 工具 / 图像<br/>调用自研指标注册表"]
        A2["视觉 / 合规 / 记忆 / 评测<br/>调用官方 prometheus_client"]
    end
    subgraph EXPORT["导出端点 GET /metrics"]
        R1["自研内存 Registry.render()"]
        R2["官方 generate_latest()"]
        R3["按指标名去重后合并输出<br/>抓取时刷新 2 个 WS Gauge"]
    end
    A1 --> R1 --> R3
    A2 --> R2 --> R3
```

### 1.1 实测导出的 21 个指标族

2026-12-19 本机抓取 `/metrics` 实测：**21 个指标族**，其中 `salebot_*` 17 个、Python 运行时 4 个（`python_gc_*` 与 `python_info`）。自研注册表支持 Counter / Gauge / Histogram 三类。

**图像识别域 13 个指标**：`salebot_image_requests_total`、`salebot_image_duration_seconds`、`salebot_image_content_key_hit_total`、`salebot_image_content_key_miss_total`、`salebot_image_singleflight_total`、`salebot_image_model_calls_total`、`salebot_image_model_seconds`、`salebot_image_fail_cooldown_hit_total`、`salebot_image_gate_block_total`、`salebot_image_truncated_total`、`salebot_image_persist_total`、`salebot_image_inflight`、`salebot_image_rejected_total`（分类未判定指标 `salebot_image_undetermined_total` 已随分类节点移除）。另有进程内错误环形缓冲（1000 条）与分钟桶（180 个），经 `/api/v1/admin/images/monitor/errors*` 暴露。

**二期新增指标**：`salebot_security_injection_total{action, domain}`（入站注入打标）、`salebot_rag_degraded_total{reason}`（检索上游降级）、`salebot_handoff_auto_total{result}`（自动转人工创建 / 抑制）、`salebot_memory_recall_degraded_total{reason}`（召回降级）、`salebot_sales_delivery_failures_total`（候选投递失败）、`salebot_sla_breaches_total`（SLA 违约）。

**遗留前缀指标已消除（SB-18）**：事件向量操作指标此前以 `salehelper_` 前缀独立定义，导致规范指标名 `salebot_event_vector_ops_total` 只定义不增长、`/metrics` 同时出现两套同义指标。现已改为复用规范定义，实测导出中不再出现遗留前缀。

| 领域 | 指标 | 类型 | 标签 | 真实写入点 |
| --- | --- | --- | --- | --- |
| HTTP | `salebot_http_requests_total` | Counter | `method, path, status` | `trace_middleware` |
| | `salebot_http_request_duration_seconds` | Histogram | `method, path` | `trace_middleware` |
| WS | `salebot_ws_connections`、`salebot_ws_accounts` | Gauge | — | `GET /metrics` 抓取时刷新 |
| 前端遥测 | `salebot_client_errors_total` | Counter | `app` | `/observability/client-errors` |
| | `salebot_web_vital_seconds` | Histogram | `app, metric` | `/observability/web-vitals` |
| LLM | `salebot_llm_requests_total` | Counter | `provider, scene, status` | `_record` |
| | `salebot_llm_failures_total` | Counter | `provider, scene` | `chat` 失败分支 |
| | `salebot_llm_unavailable_total` | Counter | `scene` | 全部节点失败 |
| | `salebot_llm_throttled_total` | Counter | `provider, reason` | 限流分支 |
| | `salebot_llm_stream_partial_failures_total` | Counter | `provider` | 流式部分失败 |
| | `salebot_llm_latency_seconds` | Histogram | `provider, scene` | `_record` |
| | `salebot_llm_tokens_total` | Counter | `provider, direction` | `_record` |
| | `salebot_llm_circuit_transitions_total` | Counter | `provider, state` | 熔断状态切换 |
| | `salebot_llm_circuit_open` | Gauge | `provider` | 熔断状态切换 |
| RAG | `salebot_rag_requests_total` | Counter | `label, status` | `_request` finally |
| | `salebot_rag_retries_total` | Counter | `label, reason` | 重试分支 |
| | `salebot_rag_request_duration_seconds` | Histogram | `label` | `_request` finally |
| | `salebot_rag_inflight` | Gauge | — | `_request` 进出 |
| | `salebot_rag_degraded_total` | Counter | `reason` | 检索降级分支 |
| 工具 | `salebot_tool_invocations_total` | Counter | `tool, status` | `execute_tool` |
| | `salebot_tool_duration_seconds` | Histogram | `tool` | `execute_tool` |

> 轻微格式瑕疵：无标签直方图渲染可能输出 `{le="0.005",}`；未捕获异常导致的 500 会绕过 Trace 中间件，丢失该次 HTTP 指标（见 [01 篇](./01-system-architecture-and-runtime.md)）。

### 1.2 官方客户端指标（12 个，已全部导出）

官方监控指标定义使用 `prometheus_client` 默认注册表，导出端点已通过 `generate_latest()` 纳入合并输出（自研侧同名的 HTTP / WS 指标按名去重保留一份）：

| 指标 | 定义标签 | 埋点现状 |
| --- | --- | --- |
| `salebot_vision_inflight` | `name` | 视觉客户端正常写入 |
| `salebot_vision_rejected_total` | `name` | 正常写入 |
| `salebot_vision_extracted_total` | `result` | 结构化抽取器调用 |
| `salebot_vision_extract_failed_total` | `reason` | 已补标签声明（SB-17），四条降级分支正常计数 |
| `salebot_memory_query_total` | `source, result` | 正常写入 |
| `salebot_event_vector_ops_total` | `op, result` | 已改为复用规范定义（SB-18），索引 / 召回 / 删除均有计数 |
| `salebot_memory_digest_build_total` | `result` | 正常写入 |
| `salebot_memory_extraction_total` | `result` | 正常写入 |
| `salebot_legacy_llm_request_duration_seconds` | 无标签 | 正常写入 |
| `salebot_compliance_audit_total` | `level, rule` | 正常写入 |
| `salebot_compliance_blocked_total` | `rule` | 正常写入 |
| `salebot_eval_score` | `rubric, judge_model` | 评测裁判调用 |

> 2026-12-19 起不再存在 `salehelper_` 前缀的重复定义：事件向量指标已改为复用 `salebot_event_vector_ops_total`（SB-18），实测 `/metrics` 输出中无遗留前缀指标族。

---

## 二、日志、健康探针与前端遥测

- **日志**：日志模块 仅透传标准库 `logging.getLogger`，无统一 JSON 格式、脱敏过滤器或文件轮转；`trace_id_var` 已设置但未注入日志 Formatter。
- **健康探针**：
  - `GET /health/live`：恒 200 `{alive: true}`。
  - `GET /health/ready`：顺序检查 MySQL `SELECT 1`、Redis `PING`、Mongo `ping`；全部通过 200，任一失败 503，返回三项布尔值。
  - `GET /health`：始终 200，带三项依赖状态，不做整体判定。
- **前端遥测**：
  - `installTelemetry(app)` 监听 `error`、`unhandledrejection` 与 `PerformanceObserver`（FCP/LCP）；
  - `POST /observability/client-errors` 截断 `app/message/stack/url` 后写 Mongo 并累加 Counter；
  - `POST /observability/web-vitals` 校验 metric 非空、value ≥0，写 Mongo 并 `observe(value/1000)`；
  - 两个接口公开无鉴权，生产需防刷量。

### 2.1 就绪探针判定逻辑

```mermaid
flowchart TB
    R["GET /health/ready"] --> M{"MySQL SELECT 1"}
    M -->|失败| F["503 未就绪"]
    M -->|成功| D{"Redis PING"}
    D -->|失败| F
    D -->|成功| O{"MongoDB ping"}
    O -->|失败| F
    O -->|成功| OK["200 就绪"]
    X["外部 LLM / RAG / Vision"] -.->|不在就绪探针范围| R
```

---

## 三、LLM 用量与成本追踪

```mermaid
sequenceDiagram
    autonumber
    participant T as 业务任务
    participant G as LLM 网关
    participant P as 上游 Provider
    participant D as Mongo llm_usage
    participant M as 自研指标 Registry

    T->>G: chat / stream_chat（scene, trace_id）
    G->>P: 发起模型调用
    P-->>G: 返回 usage 与耗时
    G->>G: 按 Provider 单价估算 estimated_cost
    G->>D: 写入成功调用记录
    G->>M: 累加 tokens_total 与 latency_seconds
    G-->>T: 返回文本与用量
```

- **成本公式**：`input_tokens/1000 × cost_per_1k_input + output_tokens/1000 × cost_per_1k_output`；未配置单价则为 0，同时路由会把它当最便宜节点优先选中。
- **失败不落库**：`_record` 只在成功路径调用；失败只累计指标，`llm_usage` 中没有失败记录。
- **查看入口**：`GET /admin/llm/usage`（按 scene 过滤、最多 200 条）、`GET /admin/llm/health`、`POST /admin/llm/test`。
- **绩效口径（SB-16 已修复）**：
  - `service.performance.accepted` 改按 `HandoffTask.assignee_id == 当前账号` 且状态为 `accepted` / `resolved` 统计（自动分配记录 `operator_id` 为空，不能作为口径）；
  - `avg_csat` 改按 `CsatResponse.agent_id == 当前账号` 取平均；
  - `sessions` / `closed` 按 `ServiceSession.assignee_id` 统计。

---

## 四、Langfuse 与告警边界

- Langfuse 客户端 提供 Langfuse 封装，读取 `LANGFUSE_PUBLIC_KEY / SECRET_KEY`；未配置时不影响主流程，主链路也没有显式 trace 上报。
- 全仓无告警评估、规则文件或外发通道；`/metrics` 只提供原始数据，需要外部 Prometheus + Alertmanager 才能形成告警。
- **排障顺序建议**：
  1. `/health/ready` 排除三库连接；
  2. `/metrics` 看 LLM 熔断/限流、RAG 重试与 HTTP 错误；
  3. Mongo `llm_usage` 定位慢调用与成本；
  4. 用响应头 `X-Trace-Id` 关联日志（但异常 500 可能没有该头）。

---

## 五、维护触发

- 新增或修改指标时，同步本篇 §一 的清单，并确认 `check_monitoring_refs` 门禁通过（定义、标签与调用双向一致）。
- 接入结构化日志与 trace_id 自动注入，补充告警规则，或调整绩效统计口径。
- 若再次引入跨项目指标名前缀，必须复用 `salebot_` 规范定义而非另建同名计数器（SB-18 的教训）。
