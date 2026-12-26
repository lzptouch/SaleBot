# 17 · 图像识别域

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：购物场景图像分析工具（analyze_image）、内容键幂等与管理端治理
> - 状态：**✅ 已实现**
> - 实现证据：图像域服务、3 节点图（无分类）、analyze_image 工具、23 操作、3 表、13 指标
> - 关键缺口 / 偏差：单飞为进程内语义；视觉 provider 未配置或欠费时新图 503；图像审核与图像分类已按需求移除
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **定位**：回答「图像识别在 SaleBot 里是什么、如何封装为 `analyze_image` 工具并嵌入销售/客服流程、数据怎么保证不脏、管理端能做什么、容量与缺陷边界在哪」。
> **事实基准**：2026-12-19 购物场景工具化改造后的当前代码。

---

## 一、摘要：八个核心事实

1. **图像分析已封装为统一工具 `analyze_image`**：注册在平台工具表（`ToolSpec`），供销售/客服聊天发图与管理端工具调试统一调用；用户端不再提供独立的图像分析页面入口，直接在会话中上传图片即可。
2. **嵌入销售与客服对话**：用户在销售会话或客服会话上传图片时，后端先保存图片，再同步调用 `analyze_image`；返回的结构化字段（`scene_type`、`key_fields`、`reply_points`、`urgency`）写入 `AgentState.image_analysis`，并组装进用户消息上下文，驱动销售候选生成与客服流式回复。
3. **提取订单号自动联查商城订单**：若图像中识别出 `order_no`，工具自动查询当前用户的商城订单，把真实订单状态（如「已发货」）与物流单号补充进 `order_context`，避免客服重复追问。
4. **购物场景提示词**：统一使用 `image/shopping_analyze_v1`，覆盖商品咨询（`product`）、订单截图（`order`）、支付凭证（`payment`）、物流信息（`logistics`）、售后问题（`after_sales`）与其他图片（`other`）。
5. **已移除图像分类与图像审核**：3 节点图为 `preprocess → content_key → aggregate`，不再有 `classify` 节点与 `is_business` 判定；人工审核表 `image_reviewed`、管理端 `/reviewed*` 接口与「已审核图像」页面均已删除。
6. **内容键复用替代向量检索**：单图用 MD5，多图用批次指纹 `m_{N}_{avg32}`（换顺序幂等），命中历史记录直接复用，不重复消耗视觉模型配额。
7. **失败降级不丢消息**：聊天发图时若视觉模型暂不可用（503），图片消息仍会正常落库并进入对话流程，附降级提示引导文字沟通或转人工。
8. **请求级 deadline 115s 协作式截断**：剩余预算不足 10s 跳过提取，超时返回 HTTP 200 + `truncated=true`；7 个探针与 13 个 `salebot_image_*` 指标支撑运行监控。

```mermaid
flowchart TB
    subgraph FE["前端"]
        C["user-web 销售 / 客服会话<br/>直接上传图片"]
        A["admin-web 3 页<br/>记录 / 日志 / 监控"]
    end
    subgraph BE["单进程 FastAPI"]
        CHAT["聊天图片上传路由"]
        TOOL["analyze_image 工具<br/>ToolSpec + 订单联查"]
        DOM["图像域服务<br/>归并 / 单飞 / 提取 / 闸门"]
        G["3 节点图<br/>preprocess → content_key → aggregate"]
        GW["LLMGateway<br/>scene=image_extract"]
        CTX["image_context_text<br/>组装结构化字段驱动回复"]
        CHAT --> TOOL
        A["admin_images 路由"] --> DOM
        TOOL --> DOM
        DOM --> G
        G --> GW
        TOOL --> CTX
    end
    C --> CHAT
    DOM --> MY[("MySQL 3 张 image_* 表")]
    DOM --> RD[("Redis sb:image:* 缓存与冷却")]
```

---

## 二、工具契约与角色权限

### 2.1 `analyze_image` 工具

| 项 | 内容 |
|---|---|
| 工具名 | `analyze_image` |
| 允许角色 | `user`、`agent`、`admin` |
| 输入参数 | `file_path`（本地上传文件）、`image_urls`（URL 列表）、`data_base64`（base64 字符串或列表）、`files`（进程内字节流），四者至少其一；可选 `user_text`、`thread_id`、`message_id`、`call_llm`、`dry_run` |
| 输出 | 统一分析结果（`analysis`、`results`、`imageCount`、`matchedScore`、`sceneType`、`summary`、`truncated` 等）+ `order_context` |
| `analysis` 关键字段 | `scene_type`、`product_name`、`order_no`、`sku`、`amount`、`currency`、`payment_status`、`tracking_no`、`issue_type`、`urgency`、`ocr_text`、`reply_points`、`description` |

### 2.2 HTTP 端点归口

| 端 | 操作数 | 权限码 | 能力范围 |
|---|---:|---|---|
| 用户端 | 4 | `image:analyze`、`image:record.read.own` | `POST /user/images/analyze`、`POST /user/images/analyze-url`（均经 `analyze_image` 工具）、`GET /user/images/records`、`GET /user/images/records/{image_id}` |
| 管理端 | 19 | 管理权限码（`admin` 通配） | 记录查改删与按原图重跑（5）、审计日志（4）、监控与治理（10） |
| 对话内嵌 | 2 | `sales:chat`、`service:chat` | `POST /user/sales/threads/{thread_id}/images`、`POST /user/service/sessions/{session_id}/images` |

> 已删除端点：`/api/v1/admin/images/reviewed*`（原 5 个已审核图像 CRUD 操作）不再存在。

---

## 三、对话内嵌主链路（逐步骤）

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端会话
    participant API as 聊天图片路由
    participant T as analyze_image 工具
    participant V as 视觉模型网关
    participant DB as MySQL 与 MongoDB
    participant G as 销售 / 客服 LangGraph

    U->>API: 上传图片（可附文字）
    API->>API: 校验大小/MIME 并落盘，生成签名 URL
    API->>T: 调用 analyze_image（file_path + user_text）
    T->>DB: 内容键快查（命中直接复用）
    alt 未命中
        T->>V: 购物场景提示词提取结构化字段
        V-->>T: scene_type / order_no / issue_type / reply_points
        T->>DB: 过闸门落库 + 联查订单状态
    end
    T-->>API: 返回 analysis + order_context
    API->>API: 组装【图片类型】【提取字段】【关联订单】【建议回复要点】
    API->>G: 传入 text + image_analysis
    G-->>U: 基于图片字段生成针对性回复（模型故障时降级不丢图）
```

1. **上传与落盘**：`read_upload_limited` 限量读取（≤10MB），PIL 解码校验后写入本地上传目录。
2. **工具调用**：`_analyze_chat_upload` 调用 `execute_tool("analyze_image", ...)`。
3. **购物场景分析**：未命中内容键时，视觉模型按 `image/shopping_analyze_v1` 输出结构化 JSON；破损、错发、退款纠纷标记 `urgency=high`。
4. **订单联查**：识别出 `order_no` 时查询当前用户订单，补充 `status_label` 与 `logistics_no`。
5. **上下文注入**：`image_context_text` 生成结构化提示块，并作为 `image_analysis` 传入销售 7 节点图或客服 8 节点图；回答提示词要求优先使用已识别字段，不重复追问。
6. **降级容错**：视觉模型返回 503 时保留图片附件与文字说明，提示模型暂不可用，不阻断消息发送。

---

## 四、数据一致性与防脏设计

| 机制 | 规则 | 失败语义 |
|---|---|---|
| 内容键唯一索引 | `uk_image_analysis_image_id`；多图 `avg = sum(int(md5,16)) // N` 求和可交换 | 重复提交与同批换序仅 1 行 |
| 落库闸门 | 降级键 `req-*`、全图 error（`no_valid_result`）、未命中但分析为空（`extract_failed`）均不落库 | 防止脏结果被内容键永久复用 |
| 两端一致删除 | 先删 MySQL（失败即整体失败），再重试删 Redis | Redis 删除失败返回 `cache_deleted=false` |
| 路径安全 | 工具读取 `file_path` 时限制在上传根目录内，防目录穿越 | 越界或不存在的文件返回 404 |
| 缓存与冷却 | Redis 读写异常均 Fail-Open；提取失败写 300s 冷却键 | Redis 挂时降级直连 MySQL 或放行模型调用 |

---

## 五、并发闸门与容量

| 层 | 实现 | 单机默认 |
|---|---|---:|
| 请求准入 | `image_admission` Bulkhead | 32（60s → 429） |
| 工作流槽 | `image_workflow` Bulkhead | 24（60s → 429） |
| 提取模型并发 | provider `max_concurrency` | 4 |
| URL 下载 | `image_download` Bulkhead + httpx Limits | 16（10s → 429） |
| PDF/图片解析 | `image_pdf` Bulkhead + `to_thread` | 4（60s → 429） |

> provider 并发或 RPM 打满时网关抛 `LLMRateLimited` 并切换备选 provider，全部失败后表现为 **503 `IMAGE_MODEL_UNAVAILABLE`**。

---

## 六、可观测与管理端治理

- **指标（13 个）**：请求量/耗时、内容键命中与未命中、单飞 leader/follower、模型调用与耗时、冷却命中、闸门拦截、截断、落库、舱壁在飞与拒绝。
- **探针（7 个）**：`http_client`、`image_decode`、`mime_detect`、`pdf_parse`、`workflow_graph`（校验 3 节点图）+ `mysql`、`redis`。
- **模拟请求**：`/admin/images/monitor/simulate` 默认 `call_llm=false` 且 `IMAGE_SIMULATE_ALLOW_PERSIST=false`，不污染数据库。
- **运行时开关**：`cache_enabled` / `fail_cooldown_enabled` / `persist_enabled`；`IMAGE_ENABLED=false` 可整体关闭（503 `IMAGE_DISABLED`）。

---

## 七、已知边界

| 项 | 现状 | 说明 |
|---|---|---|
| 单飞为进程内语义 | 设计边界 | 多副本下同键各算一次，MySQL upsert 兜底不脏 |
| 视觉 provider 配置 | 外部依赖 | 未配置 `image_extract` / `vision_ocr` 或账户欠费时返回 503；聊天发图自动降级 |
| 多图平均键理论碰撞 | 接受 | 换顺序幂等，逐图 MD5 存于 `image_metadata` 供核对 |
| 本地磁盘附件 | 单实例可用 | 多副本部署需改共享存储或对象存储 |

---

## 八、维护触发

- 图像域端点、权限码、`IMAGE_*` 配置、表结构或指标增减时，同步更新 [00 篇](./00-overview-and-baseline.md) 与本篇。
- 视觉 provider 场景、模型名、超时或提示词变化时，同步 [专题-提示词与模型配置表](./prompts-and-model-config.md)。
