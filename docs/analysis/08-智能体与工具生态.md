# 08 · 智能体与工具生态

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：LLM 网关、提示词、工具与多模态
> - 状态：**✅ 已实现**
> - 实现证据：`LLMGateway`、`load_prompt`、`ToolSpec`、`VisionClient`
> - 关键缺口 / 偏差：JSON 修复不切备；部分移植模块仍未接线（见 SB-15）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐步说明 LLM 网关的 Provider 加载、路由、限流、重试、熔断、流式、JSON 修复、用量落库，提示词加载，工具注册与执行，以及多模态视觉理解链路。
> **事实基准**：2026-12-13 当前代码，按 LLM 网关、提示词加载器、LLM 任务、工具注册表、运营域、视觉客户端与多模态域的实现单元 逐函数核对。

---

## 一、LLM 网关

### 1.1 Provider 加载与协议适配

1. `load_providers(raw)`：
   - 若 `LLM_PROVIDERS` 非空，`json.loads`；单个 dict 包成列表；逐项 `_provider_from_dict`；
   - 若为空且配置了 `LLM_BASE_URL`，构造单个 `default` Provider（OpenAI 协议、`LLM_MODEL`、`LLM_API_KEY`）；
   - 过滤 `enabled=False`、空 `base_url`、空 `model`，按 `(priority, name)` 排序。
2. `_provider_from_dict`：
   - `kind` 只接受 `openai / anthropic / gemini`，未知回退 `openai`；
   - `api_key` 优先取明文，否则读 `api_key_env` 指向的环境变量；
   - `scenes` 支持字符串逗号分隔；
   - `base_url` 去掉尾部 `/`。
3. 协议适配：
   - `openai`：`POST {base_url}/chat/completions`，支持 `response_format=json_object`、`stream_options.include_usage`；
   - `anthropic`：`POST {base_url}/v1/messages`，把 system 消息拼成 `system` 字段，使用 `x-api-key` 与 `anthropic-version: 2023-06-01`；
   - `gemini`：`POST {base_url}/v1beta/models/{model}:generateContent`（流式 `:streamGenerateContent?alt=sse`），把 assistant 映射为 `model`，system 写入 `systemInstruction`，密钥放查询参数 `key`。

### 1.2 一次非流式 `chat` 的完整步骤

1. `_ordered(scene, preferred)`：
   - `supports_scene(scene)` 过滤；`scenes` 为空、`scene` 为空、或 scene 为 `test/main` 时放行；
   - 若指定 `preferred_provider`，只保留该节点；
   - 剔除 `disabled_until > now` 或已在 `_probing` 的节点；
   - 按 `(priority, cost, name)` 升序，`cost = cost_per_1k_input + cost_per_1k_output`；**价格为 0 的节点排最前**。
2. 遍历候选节点：
   - `effective_model = model or spec.model`，`effective_timeout = timeout or spec.timeout`；
   - `_acquire(spec)`：
     - 若节点已过冷却且连续失败 ≥ 阈值，检查 `_probing`：已在探测集合则抛 `LLMRateLimited("half-open-probe")`，否则加入 `_probing`；
     - 调 `_Limiter.acquire(spec, spec.timeout)`：先按 60s 窗口扣 RPM 令牌，再 `wait_for(semaphore.acquire(), timeout)`；信号量超时抛 `LLMRateLimited`。
   - 在同一节点内按 `settings.llm_retries + 1` 次尝试 `_call`；可重试异常（`retryable=True`）按 `min(0.5 × 2^retry, 2.0)` 退避；
   - 成功：`_mark_success`（清零失败、记录延迟、清理 `_probing`、熔断 Gauge 置 0）、`_record`（指标 + Mongo `llm_usage`）、返回结果。
   - `LLMRateLimited`：累计 `salebot_llm_throttled_total`，追加 reason，**直接 `continue` 下一节点**；
   - 其他异常：`_mark_failure`（连续失败 +1，达到阈值置 `disabled_until = now + cooldown`，Gauge 置 1）、累计 failures，切换下一节点；
   - `finally`：若已 acquire，`_release` 释放信号量。
3. 全部失败：累计 `salebot_llm_unavailable_total`，抛 `LLMUnavailable`，消息拼接各节点错误。

### 1.3 流式 `stream_chat` 与部分失败

1. 与 `chat` 相同的候选排序与 `_acquire`。
2. `_stream_one` 逐行读 SSE：
   - 忽略空行、以 `:` 开头的注释、非 `data:` 行；
   - `[DONE]` 结束；
   - JSON 解析失败跳过该行；
   - OpenAI 取 `choices[0].delta.content` 与 `usage`；Anthropic 处理 `message_start`、`content_block_delta`、`message_delta`；Gemini 取 `candidates[0].content.parts` 与 `usageMetadata`；
   - 每个非空 delta 先追加到 `chunks`，再 `await on_delta(delta)`。
3. 包装回调 `_wrapped` 把 `produced=True`，用于区分“首 token 前失败”与“首 token 后断流”。
4. 异常处理：
   - `LLMRateLimited`：计数并切换下一节点；
   - 其他异常：`_mark_failure`；若 `produced=True`，累计 `salebot_llm_stream_partial_failures_total` 并抛 `retryable=False` 的 `LLMError`，**不再切换**；
   - 未产出则继续下一节点。
5. 全部失败抛 `LLMUnavailable`。

### 1.4 熔断状态机与限流缺陷（SB-09）

```mermaid
stateDiagram-v2
    [*] --> CLOSED
    CLOSED --> OPEN: 连续失败达到阈值（默认 3）
    OPEN --> HALF_OPEN: 冷却 30s 后首个请求进入探测
    HALF_OPEN --> CLOSED: 探测成功并重置计数
    HALF_OPEN --> OPEN: 探测失败重新计时
    note right of HALF_OPEN: 若探测请求在限流阶段被限流，_probing 未清理会永久卡死（SB-09）
```

- `_acquire` 先把节点加入 `_probing`；若 `_limiter.acquire` 抛 `LLMRateLimited`，`chat` 直接 `continue`，**没有 `finally` 清理 `_probing`**，该节点将永久被 `_ordered` 过滤，直到进程重启。
- `_Limiter.acquire` 先扣 RPM 令牌再抢信号量；信号量等待超时后已扣令牌不回滚，造成配额虚耗。
- 熔断状态在进程内，多副本各自独立。

### 1.5 JSON 修复、向量与用量

- `chat_json`：先 `chat(json_mode=True)`；`parse_json` 失败时，把原输出作为 assistant 消息、追加“请只输出合法 JSON”的 user 消息，`temperature=0`、`preferred_provider=result.provider` 再调一次。**修复请求只回原节点**，原节点故障不会切备。
- `embed`：只选 OpenAI 协议节点，`POST /embeddings`，按 `index` 排序返回向量；失败切换下一节点。
- `_record`：成功调用写 `salebot_llm_requests_total`、`latency_seconds`、`tokens_total`，并写 Mongo `llm_usage`（含 `estimated_cost`、`streaming`、`ok`）；**失败调用不写 `llm_usage`**，只记失败指标。

---

## 二、业务 LLM 任务与提示词

LLM 任务模块 的核心约束：

| 任务 | 模板 / scene | 输出校验 |
| --- | --- | --- |
| `analyze_intent` | `sales_intent` 或 `service_intent`，`scene=intent`，`max_tokens=700` | 意图必须在 `INTENTS`，否则 `general`；`confidence` 钳制 0~1；事实键必须在 `FACT_KEYS`，操作必须在 `OPERATIONS`；客服域再叠加 `service_requires_human` |
| `plan_strategy` | `sales_strategy`，`scene=strategy` | 人设必须在 `PERSONAS`，否则 `per_advocate`；目标阶段不在允许集合则回退当前；要点最多 4 条 |
| `generate_sales_answer` | `sales_actor`，`scene=answer`，`temperature=0.3` | 空回答抛 `LLMFormatError`；引用按 `doc_id` 回填 chunk，最多 5 条 |
| `generate_service_answer` | 非流式 `service_answer` / 流式 `service_answer_stream` | 空回答抛错；流式按 `[n]` 标注回填引用 |
| `review_compliance_llm` | `compliance_review` | 当前无调用方，实际合规走安全模块的合规裁判 |
| `judge_answer_llm` | `eval_judge` | 当前无调用方，实际评测走 `JudgeService` |

提示词加载 提示词加载器：

1. `PROMPT_DIR` 指向应用包内 `prompts/`；
2. `load_prompt(name)` 读 `{name}.yaml`，取 `system_prompt` 与 `user_prompt`，`@lru_cache(maxsize=32)`；
3. `_PLACEHOLDER = \{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}`，只替换双花括号变量，避免 JSON 单花括号被 `str.format` 解析；
4. `build_messages` 返回 `[system, user]` 两条消息。

---

## 三、工具生态（16 个注册项 / 15 个规范工具）

### 3.1 注册表与别名

`ToolSpec` 字段：`name, description, required, optional, roles, audit_required`。注册表共 16 项，其中 `product_search` 是 `search_products` 的别名；规范实现 15 个。

| 分类 | 工具名 | 必填 / 可选参数 | 角色限制 |
| --- | --- | --- | --- |
| 计算与文本 | `calculator` | `expression` | 全部 |
| | `date_diff` | `start, end` | 全部 |
| | `unit_convert` | `value, from_unit, to_unit` | 全部 |
| | `text_stats` | `text` | 全部 |
| | `time_now` | 无 | 全部 |
| | `top_n` | `values`；可选 `n` | 全部 |
| 商品交易 | `search_products` / `product_search` | 可选 `q` | 全部 |
| | `get_product_detail` | `product_id` | 全部 |
| | `get_my_orders` | 可选 `account_id` | 全部 |
| | `get_order_detail` | `order_id`；可选 `account_id` | 全部 |
| | `get_my_cart` | 可选 `account_id` | 全部 |
| 知识与客户 | `rag_query` | `query` | 全部 |
| | `memory_recall` | `query`；可选 `account_id, limit` | 全部 |
| | `session_timeline` | `ref_id` | 全部 |
| | `profile_update` | 可选 `account_id, nickname, remark, tags, vip_level` | 仅 `agent / admin`，且标记 `audit_required=True` |

### 3.2 执行管道 `execute_tool` 的每一步

1. 查 `REGISTRY`，不存在抛 404 `TOOL_NOT_FOUND`。
2. 校验 `account.primary_role in spec.roles`，否则 403。
3. 检查必填参数：`None` 或空字符串即缺失，返回 422 并列出缺失项。
4. 别名归一：`product_search → search_products`。
5. 调用 `_invoke_tool_impl(canonical, args, account)`：
   - `calculator`：先字符白名单（数字、四则运算、括号、空格），再 `safe_calculate` 用 AST 白名单求值；
   - `time_now`：返回 UTC ISO 时间；
   - `text_stats`：字符数与按空白切分的词数；
   - `search_products`：查 MySQL 在售商品，可按标题/SKU/分类包含匹配；
   - `get_product_detail`：按 ID 或 SKU 查，找不到 404；
   - `get_my_orders / get_my_cart / get_order_detail`：默认 `account_id=当前账号`；查询他人需 `admin/agent`；订单不存在或不属于目标账号返回 404；
   - `profile_update`：只允许 `nickname / remark / tags / vip_level`，写 `customer_profiles` 并审计；
   - `session_timeline`：`customer:` 前缀走销售线程内部消息 + 阶段历史，否则走客服会话，非本人且非 `admin/agent` 返回 403；
   - `date_diff`：`fromisoformat` 解析，输出秒/分/时/天；
   - `unit_convert`：长度/重量/存储三组比例换算，温度单独公式；
   - `memory_recall`：语义召回，查询他人需 `admin/agent`；
   - `rag_query`：调外部 RAG，`ExternalRagError` 映射 503/502；
   - `top_n`：降序取前 N。
6. 成功：累计 `salebot_tool_invocations_total{status=ok}`、`salebot_tool_duration_seconds`，并**无论 `audit_required` 是否为真都写审计**（`tool.{canonical}`，记录参数键与耗时）。
7. 失败：累计 `{status=error}` 后原样抛出。

> `audit_required` 目前只用于 `list_tools` 展示，执行器没有据此分支；这与“仅写操作审计”的设计意图不一致。

### 3.3 工具调用执行管道

```mermaid
flowchart LR
    R["工具调用请求"] --> L["查找 ToolSpec"]
    L -->|不存在| E1["404 TOOL_NOT_FOUND"]
    L --> P["校验角色权限与必填参数"]
    P -->|非法| E2["403 或 422"]
    P --> X["执行工具函数"]
    X --> M["记录调用次数与耗时指标"]
    M --> A["写入 audit_log（所有工具）"]
    A --> O["返回结果"]
```

---

## 四、多模态图片理解链路

### 4.1 上传与校验的每一步

1. 用户端 `POST /api/v1/user/sales/threads/{id}/images`（multipart）或 `/service/sessions/{id}/images`；`_analyze_chat_upload` 经 `read_upload_limited` 限量读取（≤10MB）。
2. `save_upload_image(data, filename, content_type)`：
   - 空数据 → 422；`len(data) > 10MB` → 413；
   - MIME 不在白名单时按扩展名兜底；仍不识别 → 422；
   - `PIL.Image.open` 实际解码，读取宽高与格式，失败 → 422；
   - 落盘 `data/uploads/{毫秒时间戳}_{pid}.{fmt小写}`，生成带 HMAC 签名的 `/uploads/...` URL。
3. 统一调用 `execute_tool("analyze_image", {file_path, user_text, thread_id, message_id}, account)`：
   - 读取本地文件（限制在上传目录内防穿越）后进入 `analyze_common`（内容键快查 → 单飞 → 3 节点图 → `LLMGateway.chat(scene="image_extract")`）；
   - 按 `image/shopping_analyze_v1` 提示词提取购物场景结构化字段（`scene_type`、`product_name`、`order_no`、`amount`、`tracking_no`、`issue_type`、`urgency`、`reply_points` 等）；
   - 若识别出 `order_no`，自动联查当前用户商城订单，补充 `order_context`（真实订单状态与物流单号）；
   - **容错降级**：视觉模型不可用（503）时不阻断发图，图片消息正常落库并注入降级提示。
4. 返回附件信息与 `scene_type`、`summary`、`ocr_text`、`key_fields`、`urgency`、`reply_points`、`order_context`。
5. 上下文注入：
   - 销售：`send_sales_message` 先 `image_context_text`，把 `用户文本 + 【图片类型】+ 【图片分析】+ 【图片提取字段】+ 【关联商城订单】+ 【建议回复要点】` 拼成 `text`，并将结构化对象写入 `AgentState.image_analysis`；用户消息类型 `image_message`，`display_text` 取图片段之前的文本；
   - 客服：图片卡片写 `service_messages.cards`，`AgentState.image_analysis` 透传至客服图；销售 `actor.yaml` 与客服 `answer.yaml` / `answer_stream.yaml` 均显式消费该结构化结果。

```mermaid
flowchart LR
    U["会话上传图片"] --> V["MIME/扩展名/PIL 校验 ≤10MB"]
    V --> F["写入本地 uploads 目录"]
    F --> T["analyze_image 工具"]
    T --> B["内容键命中复用或视觉模型提取"]
    B --> O["购物结构化字段 + 订单联查"]
    F --> A["消息附件展示"]
    O --> P["组装图片上下文 + AgentState.image_analysis"]
    P --> G["进入销售或客服 LangGraph 针对性回复"]
```

### 4.2 视觉模型配置与清理（SB-06）

- 图像结构化提取统一走 `LLMGateway.chat(scene="image_extract")`，提示词默认 `image/shopping_analyze_v1`；聊天 OCR 场景为 `vision_ocr`。
- 无生产调用方的 `StructExtractor`、路径式 `load_prompt` 与分类前缩放函数 `shrink_data_url` 已随死代码清理移除；`pillow` 已在生产依赖中。

---

## 五、维护触发

- 新增 Provider 协议、修复半开探测限流泄漏或 JSON 修复切换逻辑。
- 工具目录增删、统一 `audit_required` 语义、修正视觉指标标签，或将 `pillow` 移入生产依赖。
