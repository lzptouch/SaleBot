# 06 · 检索与知识库链路

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：外部 RAG 检索与管理端知识库代理
> - 状态：**✅ 已实现**
> - 实现证据：`ExternalRagClient`、`rag_service`、知识库管理路由
> - 关键缺口 / 偏差：对话节点已区分未配置/上游故障降级并支持连续失败转人工；Milvus 适配器位于记忆包而非 RAG 包
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐步说明外部 RAG（Kquery / Generic）的配置校验、请求构造、重试、并发控制、响应归一化、错误映射、管理端代理，以及未配置时的真实故障边界。
> **事实基准**：2026-12-13 当前代码，按 外部 RAG 客户端、管理端知识库路由与对话检索节点的实现单元逐函数核对。核心缺陷 **SB-03**。

---

## 一、架构边界：检索能力完全外置

SaleBot **不内置向量库检索主链路，也不内置演示语料**。知识库的解析、切片、嵌入、索引和检索全部委托给外部 RAG 服务（本机开发环境通常对接 `http://127.0.0.1:18090` 的 Kquery 实例）。

```mermaid
flowchart LR
    subgraph CALLER["调用方"]
        S["销售图 rag_query_node"]
        V["客服图 retrieve"]
        M["管理端知识库路由"]
    end
    subgraph CLIENT["RAG 客户端层"]
        Q["查询改写与 top_k"]
        C["ExternalRagClient<br/>httpx + 重试 + 并发闸"]
    end
    subgraph UPSTREAM["外部 RAG 服务"]
        KQ["Kquery 协议<br/>/ask /knowledge/upload ..."]
        GEN["Generic 协议<br/>/search /documents ..."]
    end
    S --> Q
    V --> Q
    M --> C
    Q --> C
    C -->|"RAG_PROVIDER=kquery"| KQ
    C -->|"RAG_PROVIDER=generic"| GEN
```

> **包内命名混淆**：RAG 包内名为外部客户端的实现，实际是从 SaleHelper 移植的 **Milvus 向量库适配器**（供 `EventVectorStore` 写入/召回事件向量），并非 HTTP 外部 RAG 客户端；真正的 HTTP 客户端在核心 RAG 层。

---

## 二、配置校验与路径解析

`ExternalRagClient._config()` 每次请求都会重新解析配置：

1. `RAG_PROVIDER` 只允许 `generic / kquery`，否则抛 `ExternalRagConfigError`。
2. `RAG_BASE_URL` 必须非空，且 `urlsplit` 后 scheme 为 `http/https`、netloc 非空；否则抛配置错误。
3. 默认路径：
   - Kquery：检索 `/ask`、上传 `/knowledge/upload`、文件列表 `/knowledge/files`；
   - Generic：检索 `/search`、上传 `/documents`、文件列表 `/documents`。
4. 显式配置的 `RAG_SEARCH_PATH / UPLOAD_PATH / FILES_PATH / HEALTH_PATH` 必须：
   - 以 `/` 开头；
   - 不含 `..`；
   - 不含反斜杠；
   否则抛配置错误。
5. 返回配置字典：`base_url`、三类完整 URL、`api_key`、`timeout`（10s）、`connect_timeout`（3s）、`upload_timeout`（120s）、`max_retries`（2）、`max_concurrency`（16）。

> 配置错误在**第一次调用时**才暴露，不在启动时校验；因此服务可以带着空 `RAG_BASE_URL` 正常启动。

---

## 三、单次请求的完整执行步骤

`_request(method, url, label, cfg, timeout, json_body/files)`：

1. 取全局 `asyncio.Semaphore(max_concurrency)`；`deadline = now + timeout`。
2. `salebot_rag_inflight` Gauge +1。
3. `wait_for(sem.acquire(), timeout=deadline - now)`；等待超时抛 `ExternalRagTimeout`。
4. 循环 `max_retries + 1` 次：
   - 剩余时间 ≤0 → 抛 `ExternalRagTimeout`；
   - `client.request(...)`，带 `X-Request-ID`（优先当前 trace_id，否则随机）、可选 `Authorization: Bearer`；
   - 成功（200/201）→ `status='ok'`，返回响应；
   - 状态码 ∈ `{429,500,502,503,504}` 且还有重试次数 → 解析 `Retry-After`（秒数或 HTTP 日期），退避 `delay` 后重试，并累计 `salebot_rag_retries_total{reason=429|5xx}`；
   - 网络超时/请求错误且还有重试次数 → 指数退避 `0.1 × 2^attempt`，累计 `{reason=network}`；
   - 其他 4xx 或重试耗尽 → 抛 `ExternalRagError("failed with HTTP xxx")`。
5. `finally`：释放信号量；`_inflight` 减 1；记录 `salebot_rag_request_duration_seconds` 与 `salebot_rag_requests_total{status}`。

```mermaid
sequenceDiagram
    autonumber
    participant G as 对话图或管理端
    participant R as RAG 客户端
    participant K as 外部 RAG 服务

    G->>R: search(query, top_k)
    R->>R: _config 校验 provider/base_url/路径
    alt 配置缺失或非法
        R-->>G: 抛 ExternalRagConfigError
    else 配置合法
        R->>R: 获取信号量（上限 16）
        loop 最多 1 + RAG_MAX_RETRIES 次
            R->>K: POST 检索请求（X-Request-ID）
            alt 200/201
                K-->>R: evidence / chunks
                R->>R: 归一化并过滤 used=false
                R-->>G: 返回 chunks 列表
            else 429 / 5xx / 网络错误
                K-->>R: 可重试错误
                R->>R: 记录重试指标并按 Retry-After 或指数退避
            else 其他 4xx 或重试耗尽
                K-->>R: 不可重试
                R-->>G: 抛 ExternalRagError
            end
        end
    end
```

---

## 四、双协议契约与响应归一化

### 4.1 检索

| 维度 | `kquery` | `generic` |
| --- | --- | --- |
| 路径 | `POST {RAG_SEARCH_PATH}`（默认 `/ask`） | `POST {RAG_SEARCH_PATH}`（默认 `/search`） |
| 请求体 | `{"question": query, "top_k": top_k, "mode": "auto"}` | `{"query", "top_k", "score_threshold": 0.0, "tenant_id": "default", "request_id"}` |
| 响应解析 | `payload.data.evidence[]`，过滤 `used is False` | 兼容 `data.chunks / documents / hits` 或直接列表 |
| 归一化 | `_normalize_hit`：`content` 取 `content/text`，空则报错；`doc_id` 取 `doc_id/document_id/file_id`；`chunk_id` 取 `chunk_id/id`；`score` 取 `score/similarity` 并钳制 0~1 | 同左 |
| 截断 | 返回前 `hits[:top_k]` | 同左 |

### 4.2 知识库管理

| 操作 | Kquery | Generic |
| --- | --- | --- |
| 文本上传 | 包装为 `{title}.txt`，`text/plain` 走 multipart | `POST /documents` JSON `{title, content}` |
| 文件上传 | `POST /knowledge/upload`，multipart 字段 `file`，≤50MB | `POST /documents` |
| 列表 | `GET /knowledge/files` | `GET /documents` |
| 详情 | `get_document` 先列全量再按 `doc_id/id` 匹配 | 同左 |
| 内容预览 | `GET {files前缀}/preview/{doc_id}` | 同左 |
| 重解析 | `POST {files前缀}/{doc_id}/reparse` | 同左 |
| 摄入任务 | `GET /knowledge/ingest/tasks/{id}`、`POST .../retry` | 同左 |
| 图谱 | `POST /graph/build`、`GET /graph/build/{task_id}`、`GET /knowledge/stats` | 同左 |
| 以文搜图 | **直接抛 `RagFeatureUnsupported`** | `search` 后过滤含 `image` 的命中 |
| 删除 | `DELETE /knowledge/files/{doc_id}`（URL quote） | `DELETE /documents/{doc_id}` |

> 详情/预览/重解析/图谱的路径由 `files_url` 的父路径推导；若 `RAG_FILES_PATH` 不是 `/knowledge/files` 形态，推导可能不符合预期。

### 4.3 错误映射

管理端 `_rag_error` 的映射顺序：

1. `RagFeatureUnsupported → 501 RAG_FEATURE_UNSUPPORTED`；
2. `ExternalRagConfigError → 503 RAG_UNAVAILABLE`；
3. 错误文本含 `not found` 或 `404` → 404 `RAG_NOT_FOUND`；
4. 其他 → 502 `RAG_UNAVAILABLE`。

对话图**没有**这层映射，异常直接冒泡到全局处理器，变成 500。

---

## 五、查询改写与商品卡片

### 5.1 销售检索

1. `_enrich_query(text, history, intent)`：
   - 文本短于 12 字且有历史时，取最近 2 条用户消息拼在前面；
   - 追加意图提示词：`shipping` 物流时效、`refund` 退换货条件、`price` 套餐价格、`product` 功能介绍。
2. `rag_service.search(query, top_k=4)`。
3. 若意图 ∈ `{price, product, renewal, general}`，查 MySQL `product(status='on')` 前 4 条，生成 `{title, sku, price, stock, description}` 卡片。

### 5.2 客服检索

1. `need_human` 或已有 `error` → 直接返回空 `chunks`。
2. 否则同样 `_enrich_query`，`top_k=5`。
3. 回答节点把 chunks 格式化为 `[n] doc_id=... title=... content`，流式回答按 `[n]` 回填引用。

---

## 六、未配置与上游故障的真实表现（SB-03，G-01 已修复）

| 调用入口 | 是否捕获 | 实际返回 | 说明 |
| --- | --- | --- | --- |
| 管理端 `/api/v1/admin/knowledge/*` | **已捕获**，`_rag_error` 统一映射 | 503（未配置）/ 501（不支持）/ 404（不存在）/ 502（上游故障） | 保持原有 HTTP 错误语义 |
| 销售图 `sales_retrieve`（节点 `rag_query_node`） | **已捕获**（G-01） | `chunks=[]` + `rag_status=unconfigured / error` | 未配置与上游故障分开处理，不再冒泡 500 |
| 客服图 `service_retrieve`（节点 `retrieve`） | **已捕获**（G-01） | 同上 | 上游连续失败达阈值时自动转人工 |
| 记忆语义召回 | 已捕获 + 3s 单路超时（G-03） | 降级为仅事实 | 记忆召回慢/失败不影响主流程 |

**降级语义（G-01）**：异常继承链为 `ExternalRagTimeout / ExternalRagConfigError → ExternalRagError`，两条 `except` 必须先捕获 `ExternalRagConfigError`：

- `ExternalRagConfigError`（`RAG_BASE_URL` 缺失或非法）→ `rag_status="unconfigured"`，直接以空证据继续生成，**不累计失败、不转人工**（属于部署问题而非上游抖动）。
- `ExternalRagTimeout / ExternalRagError`（超时、429/5xx、非 JSON）→ `rag_status="error"`，写 `salebot_rag_degraded_total`，并用 Redis `INCR` + `EXPIRE`（键 `salebot:rag:fail:{session_key}`，TTL 取 `HANDOFF_TIMEOUT_SECONDS`）累计同一会话连续失败次数；成功检索即 `DELETE` 归零。
- 连续失败次数 `>= RAG_FAILURE_HANDOFF_THRESHOLD`（默认 2）时，销售输出与客服交接判定置 `handoff_required`、`handoff_reason="rag_unavailable"`，客服侧写入「知识库暂时不可用，已为您转接人工客服。」并创建转人工工单。
- 仍禁止静默返回本地假语料：降级是「无证据回答 + 明确状态 + 必要时转人工」，不是编造知识。

### 6.1 管理端知识库代理操作流

```mermaid
flowchart LR
    A["管理端知识库页面"] --> B{"操作类型"}
    B -->|上传| C["校验 ≤50MB 并 multipart 转发"]
    B -->|检索/预览/图谱| D["按 RAG_PROVIDER 组装路径"]
    B -->|删除| E["URL 编码 doc_id 后 DELETE"]
    C --> F{"外部服务响应"}
    D --> F
    E --> F
    F -->|成功| G["200 ok(data)"]
    F -->|未配置| H["503 RAG_UNAVAILABLE"]
    F -->|不支持的能力| I["501 RAG_FEATURE_UNSUPPORTED"]
```

---

## 七、维护触发

- 新增 RAG Provider 协议或调整 Kquery 接口字段。
- 为对话检索节点补充异常捕获与降级策略。
- 将以文搜图等 501 能力与前端按钮状态对齐，或修正 `files_url` 派生的详情/预览路径。
