# 00 · 总览与事实基线

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：系统事实、规模基线与缺陷总账
> - 状态：**📄 索引与基线**
> - 实现证据：全仓静态统计与 2026-12-19 实机复算
> - 关键缺口 / 偏差：单实例开发形态；SB-01～SB-23 全部已修复
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> 版本：**2026-12-24（P0~P3 商城增强后全面校准版）**
>
> **事实基准**：SaleBot 当前工作区代码。本篇在逐文件精读核心层、领域层、路由层与组件层后重写，并对每个规模数字做了实机复算。
> **定位**：回答「系统现在是什么、规模多大、主链路每一步怎么走、哪些能力不能高估」，并作为跨篇数字的唯一登记处。
> **表达纪律**：正文使用模块名、组件名、函数符号与稳定契约，不写源码文件路径或行号；接口 URL、配置键、表名、集合名、指标名除外。
> **核验方式**：2026-12-24 本机实跑（含商城 P0~P3 全部 15 项增强）—— 后端 199 个 Python 模块；OpenAPI 352 个 HTTP 操作；`pytest` 211 passed；前端 `vitest` 12 passed；商城专项冒烟 161/161 通过；图像专项冒烟 15/15 通过；Playwright 27 条通过（5 条因上游 LLM 欠费在完整套件中失败，单独复跑通过）；七道后端与文档门禁全绿。

---

## 一、摘要：当前系统的十四个事实

1. **部署形态是单进程、单事件循环的 FastAPI 应用**。`app.main` 注册 14 个路由模块（认证、用户、用户图像、客服、审核员、管理端客服 / 销售 / 平台 / 图像 / 商城、商城、渠道接入、WebSocket、系统），加 `GET /api/v1/meta` 与 `GET /uploads/{file_path}`，监听 `APP_PORT`（默认 8100），不是多微服务架构。
2. **接口规模是 293 个 OpenAPI 路径、352 个 HTTP 操作与 1 个 WebSocket 入口**。商城扩展至 94 个操作（用户 45 + 管理 49，含 AI 联动/秒杀/积分/售后/网关回调），图像域为用户 4 + 管理 19 = 23 个操作。
3. **持久化规模为 47 张业务 MySQL 表（库内 48 张，含 `alembic_version`）、17 个 MongoDB 集合与多类 Redis Key 模式**。全仓 SQLAlchemy 模型没有任何 `ForeignKey`，只有显式 `UniqueConstraint`；Alembic 承担增量迁移（共 10 个 revision，单头线性，最新为 `d5e6f7a8b9c0` 删除图像审核表与分类列）。**全库时间基准统一为 UTC**：MySQL 会话时区固定 `+00:00`，Python 侧统一 `utcnow()`，接口时间一律带 `+00:00` 时区后缀。
4. **四域主链路已贯通**。销售域 7 节点图产出候选话术，经规则 + LLM 合规审查后按 **11 项门槛**自动通过或进入人工审核；客服域 8 节点图在意图识别后**并行执行**外部 RAG 与商品工具（扇出扇入，无条件边），通过 `get_stream_writer` 向用户端真流式推送 token；图像识别域已封装为 `analyze_image` 工具（3 节点图，无分类节点），并嵌入销售与客服聊天发图流程，提取购物场景结构化字段驱动回复。
5. **生成与投递分离，且不存在本地伪内容兜底**。LLM 网关不可用时，销售候选以固定占位文案落库并转人工审核（`risk_level="high"`），客服直接转人工；根目录 `README.md` 所述「未配置 LLM 时使用确定性的本地生成器」与当前代码不符。
6. **外部 RAG 禁止静默降级，但对话节点已捕获异常**。未配置 `RAG_BASE_URL` 时客户端在 `_config()` 直接抛 `ExternalRagConfigError`，管理端知识库接口返回 503；对话侧检索节点区分「未配置」与「上游故障」两种降级语义，连续失败达阈值自动转人工。
7. **销售阶段机双迁移表已统一**。`ALLOWED` 由 `VALID_TRANSITIONS`（10 条边）派生并叠加高风险意图直达 `HIGH_STAKES` 入口；早期文档所述「双表边集不一致、守卫上下文恒空」已随历史里程碑与客户画像接线而修复。
8. **可观测性是双轨合并导出的**。`/metrics` 同时输出自研内存注册表与官方 `prometheus_client` 指标（按指标名去重），实测导出 21 个指标族，其中 17 个为 `salebot_*`，另 4 个为 Python 运行时指标；官方指标定义 12 个且标签双向校验门禁生效。
9. **客服容量与在线态已收敛**。自动分配通过 Redis Lua 预占容量，全路径条件更新 + 恰好释放一次 + 超时回收 + 周期对账；客服前端已接双心跳（20 秒 HTTP 心跳 + 25 秒 WS ping），在线超过 120 秒会被调度器回收并回池。
10. **WebSocket 有统一信封且四端均已接入**。后端 `/ws` 支持 15 种入站事件与 25 种出站事件，使用 `{v,id,type,domain,ts,data,ref}` 信封；共享 `SaleBotSocket` 已实现指数退避重连（上限 30 秒 + 抖动）、25 秒 ping / 60 秒 pong 看门狗、事件 ID 去重（500 条缓存）与 4001 未授权断连；四端通过 `VITE_CLIENT_APP` 显式区分会话 Cookie。
11. **记忆已统一到 `unified_facts` 读路径**。事件写 Redis Stream + Mongo `events` + Mongo `memory_events`（`MEMORY_LEGACY_WRITE` 默认关闭）；事实读 `unified_facts` 活跃事实，`DELETE` 同步清旧表与摘要缓存，客服图已注入记忆，隐私擦除覆盖三层记忆。
12. **商城是独立域，与销售 / 客服流程零业务耦合**。14 张商城相关表（4 张既有表就地演进 + 10 张专属表）、28 个用户端操作 + 34 个管理端操作（共 62 个）、6 状态订单机、三条演示支付通道（`balance/mock/cod`）、SPU 与 SKU 分离、库存条件 UPDATE 防超卖、统一计价与优惠券闭环、余额退款原路退回；**跨域放行仅 `("mall", "sales.models")`**。消息中心升级为「系统消息 / 优惠大促与销售 / 售后客服」三类会话双栏布局，由 `UserRealtimeProvider` 维护全局唯一 WS 连接与侧栏未读角标。
13. **测试与门禁当前全绿**。2026-12-24 实跑：Ruff 全过、`pytest` 211 passed、前端 `vitest` 12 passed、商城专项冒烟 161/161、图像专项冒烟 15/15、七道后端与文档门禁 0 违规。
14. **本次清理移除了 3 个无引用的一次性脚本**（双项目对比、批量图像分析、旧库迁移），保留并接入 CI 了 2 个原本有效但无人调用的门禁（评测集防篡改、模块可导入性）；同时修复了遗留指标名、冒烟脚本崩溃与知识库桩接口缺失三处真实缺陷。
15. **死代码清理（2026-12-19 复核）**：移除图像域已下线的独立用户页、分类节点、人工审核表，以及零调用方的 `StructExtractor`、`analyze_chat_image`、`shrink_data_url`、路径式 `load_prompt`、旧硬编码 `TOOLS` 列表、4 个失效配置键、前端未使用的 `visionApi` 与共享类型/API 封装、19 条未引用 CSS 规则；后端当前为 **188 文件 / 26,791 行**，提示词 **20 个 YAML**，测试与门禁保持全绿。

```mermaid
flowchart LR
    subgraph FE["前端四端 SPA（5273~5276）"]
        U["user-web 用户端"]
        A["agent-web 客服端"]
        R["reviewer-web 审核员端"]
        D["admin-web 管理端"]
    end
    subgraph BE["单进程 FastAPI（8100）"]
        API["14 个路由模块 + 统一 /ws"]
        SG["销售 7 节点 LangGraph"]
        VG["客服 8 节点 LangGraph"]
        IAG["图像 3 节点流水线 + analyze_image 工具"]
        GW["LLM 网关 / 外部 RAG 客户端"]
        SCH["12 任务后台调度器（30s）"]
        API --> SG
        API --> VG
        API --> IAG
        SG --> GW
        VG --> GW
        IAG --> GW
        SCH --> API
    end
    U -->|REST + WS| API
    A -->|REST + WS| API
    R -->|REST| API
    D -->|REST + WS| API
    BE --> MY[("MySQL 8：47 业务表")]
    BE --> MO[("MongoDB 7：17 集合")]
    BE --> RD[("Redis 7：会话/队列/在线态")]
    GW --> LLM["多 Provider LLM / 视觉模型"]
    GW --> KQ["外部 RAG（Kquery / Generic）"]
```

```mermaid
flowchart TB
    Q["用户或坐席请求"] --> A{"目标业务域"}
    A -->|销售域| S1["7 节点图生成"]
    S1 --> S2{"11 项自动通过门槛与合规"}
    S2 -->|全部满足| S3["自动通过并投递"]
    S2 -->|任一不满足或 LLM 失败| S4["人工审核队列"]
    A -->|客服域| V1["8 节点图流式生成"]
    V1 --> V2{"是否命中升级规则或合规拦截"}
    V2 -->|否| V3["直接流式回复"]
    V2 -->|是| V4["Redis 排队与加权分配"]
    A -->|商城域| M1["目录 → 购物车 → 幂等下单"]
    M1 --> M2["支付流水 → 订单状态机"]
    M2 --> M3["发货 / 退款 / 履约"]
```

---

## 二、规模基线与计数口径

| 规模项 | 当前值 | 计数口径 | 明细归属 |
| --- | ---: | --- | --- |
| 后端 Python（`app/`） | **188 文件 / 26,791 行** | 后端应用包内 Python 文件与总行数（含图像识别域与商城域）；已清理图像分类/审核残留与未接线模块 | [02-代码结构与模块职责](./02-code-structure-and-modules.md) |
| 后端 REST 操作 | **352** | OpenAPI `paths` 下 HTTP 方法操作总数（293 路径 × 多方法） | [03-接口清单与契约](./03-api-inventory-and-contracts.md) |
| WebSocket 入口 | **1**（`/ws`） | 统一实时通道，支持 `app` 参数与一次性 `ticket` 参数 | [03-接口清单与契约](./03-api-inventory-and-contracts.md) |
| 路由模块 | **14** | `APIRouter` 实例（认证 / 用户 / 用户图像 / 客服 / 审核员 / 管理端 5 个 / 商城 / 渠道接入 / WebSocket / 系统） | [01-系统架构与运行时](./01-system-architecture-and-runtime.md) |
| 提示词资产 | **20 个 YAML** | 8 个对话提示词 + 1 个购物图像分析提示词 + 2 个评测 Rubric + 9 个阶段模式包 | [专题-提示词与模型配置表](./prompts-and-model-config.md) |
| MySQL ORM 表 | **47 业务表**（库内 48） | `Base.metadata` 中唯一 `__tablename__`（含图像识别域 3 张、商城相关 14 张）；库内另含 `alembic_version` | [12-数据模型与存储](./12-data-model-and-storage.md) |
| MongoDB 集合 | **17** | 全仓字面量取集合调用（含 1 个仅建索引未写入的冗余集合） | [12-数据模型与存储](./12-data-model-and-storage.md) |
| 配置项 | **84 + 52 + 14** | `Settings` 84 项 + `ImageSettings` 52 项 + 兼容命名空间 `config` 14 项（已清理 4 个无消费方配置键） | [16-部署与运维](./16-deployment-and-operations.md) |
| 业务错误码 | **97 个 `DomainError` 字符串码** | 全仓 `DomainError("CODE", ...)` 字面量去重 | [03-接口清单与契约](./03-api-inventory-and-contracts.md) |
| LangGraph 节点 | **7 + 8 + 3** | 销售图 7 节点；客服图 8 节点；图像识别 3 节点流水线（`analyze_image` 工具统一调用，购物字段提取由服务层图外驱动） | [04-会话编排与主链路](./04-conversation-orchestration.md) |
| `/metrics` 导出指标族 | **21**（`salebot_*` 17 + Python 运行时 4） | 自研注册表 + 官方 `prometheus_client` 按名去重合并导出 | [13-可观测性与成本](./13-observability-and-cost.md) |
| 官方客户端指标 | **12** | `prometheus_client` 定义数；标签与调用双向校验门禁生效 | [13-可观测性与成本](./13-observability-and-cost.md) |
| WS 事件 | **15 入站 / 25 出站** | 入站为客户端 → 服务端帧类型；出站为服务端 → 客户端帧类型 | [03-接口清单与契约](./03-api-inventory-and-contracts.md) |
| 后台调度任务 | **12** | 单循环每 30s 串行执行 12 个注册任务 | [01-系统架构与运行时](./01-system-architecture-and-runtime.md) |
| 工具注册项 | **20** | `ToolSpec` 入口 20 个（含 `product_search` 别名与 `analyze_image` 图像分析工具），规范实现 19 个 | [08-智能体与工具生态](./08-agents-and-tools.md) |
| 前端代码规模 | **155 文件 / 9,959 行** | 四端应用（含商城 user 7 页 + admin 4 页、三类消息中心）+ 5 个共享包（含样式） | [02-代码结构与模块职责](./02-code-structure-and-modules.md) |
| 前端业务路由 | **52** | user 13（含商城 7，独立图像页已下线）+ agent 5 + reviewer 6 + admin 28（含商城 4、图像治理 3） | [02-代码结构与模块职责](./02-code-structure-and-modules.md) |
| 后端单元测试 | **211 passed** | 2026-12-24 本机实跑（含商城 P0~P3 新增 28 例） | [15-测试与验证](./15-testing-and-verification.md) |
| 前端单元测试 | **12 passed / 4 文件** | 共享包 4 例 + 用户端草稿 3 例 + 客服端倒计时 2 例 + 界面包 3 例 | [15-测试与验证](./15-testing-and-verification.md) |
| 前端 E2E 用例 | **24**（含商城 5 条 + 消息中心 3 条 + 图像 2 条） | 12 个 spec 文件；商城覆盖地址簿下单支付、上下架库存、规格增删改、浏览量自增、领券下单抵扣与系统通知；消息中心覆盖三类会话双栏、全部已读与旧路由兼容 | [15-测试与验证](./15-testing-and-verification.md) |
| Alembic 迁移 | **10 个 revision（单头线性）** | 基线 → 候选质检列 → 离线投递列 → 帮助/SLA/销售动作表 → 商城迁移 → 时间基准 → 浏览量列 → 用户消息表 → 商城营销与收件箱 → 删除图像审核表与分类列 | [12-数据模型与存储](./12-data-model-and-storage.md) |

**352 与 293 为什么不矛盾**：OpenAPI `paths` 按路径去重是 293，同一路径挂多个 HTTP 方法（如 GET+POST）时按操作计数为 352。接口契约统计取 352，防火墙暴露面按 293 个路径评估。

---

## 三、能力现状与边界

| 能力域 | 当前实现与主责模块 | 状态 | 必须同时说明的边界 |
| --- | --- | --- | --- |
| 统一认证与 RBAC | 身份域、安全模块 | ✅ | Argon2id + Redis 会话 + 四端 Cookie + CSRF 已通；运行时权限 = 内置字典 ∪ MySQL 动态权限（60 秒缓存，改权即失效） |
| 销售对话与候选 | 销售域、AI 编排 | ✅ | 7 节点图与候选审核投递闭环存在；LLM 故障不生成伪内容，直接转人工审核 |
| 销售阶段机 | 阶段域、阶段流转引擎 | ✅ | 六阶段与历史记录已落库；`ALLOWED` 由 `VALID_TRANSITIONS` 派生，历史里程碑与客户画像已接线 |
| 客服对话与流式 | 客服域、AI 编排、WS 路由 | ✅ | 8 节点图与 `message.delta` 真流式已通；`blocked` 已下发 `message.replaced` 撤回，`handoff_required` 会补推 `message.final` |
| 智能分配与排队 | 分配域、在线池、调度器 | ✅ | 加权打分 + Redis Lua 占容已实现；全路径容量计数一致，支持倒计时确认接单 |
| 外部 RAG | RAG 客户端、管理端代理 | ✅ | Kquery / Generic 双协议与重试已通；未配置时管理端 503，对话节点已区分未配置与上游故障两种降级 |
| 记忆系统 | 记忆门面、版本链事实 | ✅ | 事件 / 向量 / 事实 / 摘要已落库；已统一读 `unified_facts` 活跃事实，`DELETE` 同步清旧表与摘要缓存 |
| 多模态 | 多模态域、视觉客户端 | ✅ | 图片上传、base64 视觉理解与上下文注入可用；内容键幂等与单飞去重已接线 |
| 合规与安全 | 合规域、内容过滤、注入检测 | ✅ | S1~S7 规则 + AC 敏感词 + LLM 裁判已通；入站打标 + Prompt 隔离 + 裁判三态（`ok/degraded/disabled`）已落地 |
| 评测体系 | 评测域、Judge 服务、统计模块 | 🟡 | 规则裁判、LLM 加权裁判与统计检验可用；A/B 分桶与显著性比较尚未接入 API |
| 可观测性 | 自研指标、监控模块、遥测 | ✅ | `/metrics` 双轨合并导出 21 个指标族；标签双向校验门禁生效 |
| 商城域 | 商城模块 | ✅ | 14 张表 + 62 个操作 + 6 状态订单机 + 优惠券/地址簿/统一计价/余额退款闭环；支付仅 mock / balance / cod 三条演示通道；热销推送为全站统一榜单，无个性化 |
| 部署与运维 | Compose、Dockerfile、Nginx | ✅ | 三库 Compose + 应用 Compose（18080~18083）+ 后端非 root 镜像 + 四端 Nginx 镜像；`VITE_CLIENT_APP` 显式注入避免串端 |

---

## 四、一条销售消息的端到端流程（逐步骤）

### 4.1 接入与幂等

1. 用户端通过 `/ws` 发送 `message.send(domain="sales")`，或调用 `POST /api/v1/user/sales/threads/{thread_id}/messages`。
2. WS 路径直接调用销售服务的 `send_sales_message`；REST 路径先校验 `thread_id` 归属，再调用同一函数。
3. `send_sales_message` 先生成或复用 `request_message_id`；若带图片，先调用图像上下文拼装把场景摘要与 OCR 文本拼进 `text`。
4. 在 MySQL `sales_candidates` 按 `request_message_id` 查询：存在则直接返回已落库候选并标记 `idempotent=True`，不重复调用图。

### 4.2 落库与上下文组装

5. `ensure_thread` 以 `thread_id=customer:{account_id}` upsert Mongo `conversations`，写入初始阶段与展示名。
6. `phase_of` 读取当前阶段；`append_sales_message` 写入 `sales_messages`，并更新会话的最后消息与时间。
7. `memory.record_event` 写入事件流（Redis Stream + Mongo `events`，旧集合按开关写入）。
8. `memory.context_for` 读取活跃事实前若干条，并用查询文本做语义召回，拼成 `memory_context`。

### 4.3 7 节点图执行

9. 入站节点裁剪文本并读取最近若干条 `sales_messages`。
10. 意图节点调用 `sales/intent` 提示词，输出意图、置信度、是否转人工、情绪、关键异议、风险与抽取事实。
11. 策略节点调用 `sales/strategy` 提示词，拿到人设与目标阶段，再经单步推进与守卫链校准。
12. 路由节点按意图决定是否检索：`greeting / complaint / refund / human` 跳过 RAG，其余调外部 RAG，并在价格 / 产品 / 续费 / 通用意图时补上架商品卡片。
13. 回答节点调用 `sales/actor` 提示词，把策略、阶段模式、知识片段、商品卡片与记忆拼进提示词。
14. 角色校验节点执行角色契约校验（禁用话术与越权表述）。
15. 输出节点合并规则与 LLM 合规结论，按 `blocked / need_human / needs_review / 普通` 产出 `status` 与 `risk_level`。

### 4.4 候选落库与投递

16. 图返回后，销售服务先记录阶段迁移（阶段未变则不写历史），再调用 `memory.apply_llm_facts` 回写事实。
17. 统计该账号当日 `approval_mode=auto` 的候选数，构造候选记录：失败时正文替换为固定提示语、`risk_level=high`，并把错误写进合规快照；合规 `blocked` 时直接置 `rejected`。
18. `auto_decision` 检查 **11 项条件**（开关、状态成功、风险为 low、无合规拦截、无待复核、无发现项、校验有效、阶段属于自动阶段、意图不在阻断集、正文长度 10~800、日配额未超）；满足则置 `approved`、`approval_mode=auto`、`reviewed_by=system:auto`，并按日计数与抽样率决定是否进入质检样本。
19. 自动通过时调用 `deliver_candidate`：先按会话与候选 ID 查重，再写 Mongo 消息、按在线状态推 WS 或写 `offline_message`、记录投递事件。
20. 未通过时向 `reviewer` 角色广播 `review.new`；审核员认领、改稿通过或驳回后进入同一投递 / 终结路径。

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端
    participant W as WS 或 REST 入口
    participant S as 销售域服务
    participant M as 记忆门面
    participant G as 销售 7 节点图
    participant C as 候选审核与投递
    participant D as MySQL 与 MongoDB

    U->>W: message.send 携带 request_message_id
    W->>S: 校验会话并检查幂等键
    S->>D: upsert 线程并写入用户消息
    S->>M: record_event 与 context_for
    S->>G: ainvoke 图状态
    G-->>S: 生成结果或失败状态
    S->>D: 写入销售候选并评估 11 项自动通过条件
    alt 命中低风险自动通过
        S->>C: 自动审批并投递
        C->>D: 写 ai_sent 消息与投递记录
        C-->>U: message.final 或离线暂存
    else 需人工审核或上游失败
        S-->>U: candidate.pending
        S-->>W: 向审核员推送 review.new
    end
```

---

## 五、失败语义的准确含义

- **收到 `ack` 不等于 AI 已回复**：销售 WS 的 `ack` 只表示候选已落库；最终 AI 内容以 `message.final` 或审核通过后的投递为准。
- **上游 LLM 不可用不会编造答案**：销售生成固定提示语进入人工队列；客服意图识别失败直接转人工。客服流式已输出部分文本时，不会再次切换 Provider 重试，避免重复前缀。
- **外部 RAG 未配置不是静默空结果**：管理端返回 503；对话节点区分「未配置」与「上游故障」两种降级语义，连续失败达阈值自动转人工。
- **客服流式拦截可撤回**：`service_guard` 在 token 流出后执行，命中 `blocked` 会下发 `message.replaced` 撤回已推送内容并补推 `message.final`。
- **在线态依赖心跳**：客服上线后若前端不刷新或调用心跳，120 秒后会被判定离线并回池；客服前端已接 20 秒 HTTP 心跳与 25 秒 WS ping 双心跳。
- **投递失败不丢消息但可能不即时**：用户离线时消息落 `offline_message`（消息 ID 唯一，7 天 TTL），WS 建连与每 30 秒调度器都会补投并置 `delivered`。
- **绩效指标口径已修正**：接入量按 `HandoffTask.assignee_id` 统计，满意度按 `CsatResponse.agent_id` 统计，不再使用无写入点的字段。

---

## 六、关键缺陷与风险总账

> 编号 `SB-xx` 为本项目唯一缺陷锚点，其他篇章直接引用，不另造编号。

| 编号 | 级别 | 缺陷摘要 | 影响 | 详述归属 |
| --- | --- | --- | --- | --- |
| SB-01 | ~~高~~ **已修复** | ~~客服前端未接 WS 与心跳接口~~ | 已接双心跳 + WS 实时刷新与断线补拉 | [09](./09-human-ai-collaboration.md) |
| SB-02 | ~~高~~ **已修复** | ~~阶段机双迁移表冲突且守卫上下文恒空~~ | 已接线历史里程碑与客户画像，双表统一由 `VALID_TRANSITIONS` 派生 | [05](./05-sales-phase-machine.md) |
| SB-03 | ~~高~~ **已修复** | ~~对话检索节点未捕获外部 RAG 配置/上游异常~~ | 检索节点区分未配置与上游故障降级为空证据，连续失败达阈值自动转人工 | [06](./06-retrieval-and-knowledge.md) |
| SB-04 | ~~高~~ **已修复** | ~~客服流式 `blocked` 不撤回；`handoff_required` 不推 `message.final`~~ | 已下发 `message.replaced` + `message.final`，支持 `message.abort` 与 `cancel_all` | [04](./04-conversation-orchestration.md) |
| SB-05 | ~~高~~ **已修复** | ~~客服容量计数多处泄漏或漏记~~ | 全路径条件更新 + 恰好释放一次 + 超时回收 + 周期对账 | [09](./09-human-ai-collaboration.md) |
| SB-06 | ~~高~~ **已修复** | ~~视觉结构化抽取指标标签不匹配且未捕获异常；生产依赖漏 `pillow`~~ | `pillow` 已入生产依赖；指标标签残留问题见 SB-17 | [17](./17-vision-domain.md) |
| SB-07 | ~~中~~ **已修复** | ~~官方客户端指标未导出且存在标签错误~~ | `/metrics` 双轨合并导出，修复标签错误并上线 `check_monitoring_refs` 门禁 | [13](./13-observability-and-cost.md) |
| SB-08 | ~~中~~ **已修复** | ~~运行时 RBAC 只读硬编码字典~~ | 运行时权限 = 内置 ∪ MySQL 动态权限（60 秒缓存 + 改权即失效） | [11](./11-security-and-compliance.md) |
| SB-09 | ~~中~~ **已修复** | ~~LLM 半开探测遇限流泄漏探测标记~~ | 获取异常即清理探测标记 | [08](./08-agents-and-tools.md) |
| SB-10 | ~~中~~ **已修复** | ~~合规 LLM 裁判异常被吞为 `warn` 且硬编码 `llm_status="ok"`；用户输入未接注入检测~~ | `llm_status` 按证据推导三态且降级进复核；用户与 RAG 输入统一隔离，WS 入站打标审计 | [11](./11-security-and-compliance.md) |
| SB-11 | ~~中~~ **已修复** | ~~记忆新旧双写读取口径不一，`DELETE` 事实不清旧表；客服未注入记忆~~ | 统一读活跃事实，旧写默认关，`DELETE` 同步清旧表与摘要缓存，客服图注入记忆 | [07](./07-memory-system.md) |
| SB-12 | ~~中~~ **已修复** | ~~无 Dockerfile/Nginx；端口推导串端~~ | 后端非 root + 四端 Nginx 镜像，`VITE_CLIENT_APP` 显式注入，`18080~18083` 一键起全栈 | [16](./16-deployment-and-operations.md) |
| SB-13 | ~~中~~ **已修复** | ~~Dashboard 原生 WS 未传端标识~~ | 改用共享 `SaleBotSocket` | [09](./09-human-ai-collaboration.md) |
| SB-14 | ~~低~~ **已修复** | ~~候选通过不校验认领人、撤回不改状态、抽样复核仅写审计~~ | `can_review` 锁认领人与租约，撤回进终态且幂等，复核结论落库 | [09](./09-human-ai-collaboration.md) |
| SB-15 | ~~低~~ **已修复** | ~~部分移植模块（长期记忆聚合器、视觉 `StructExtractor` 等）未接线~~ | 未接线的 `StructExtractor`、`analyze_chat_image`、旧 `TOOLS` 列表与失效配置已清理；Alembic 已补 10 个 revision，后续改表仍需显式 revision | [02](./02-code-structure-and-modules.md)、[12](./12-data-model-and-storage.md) |
| SB-16 | ~~低~~ **已修复** | ~~绩效接入量与满意度恒为 0~~ | 接入量改按任务受理人统计，满意度按响应人统计 | [13](./13-observability-and-cost.md) |
| SB-17 | ~~高~~ **已修复** | ~~视觉抽取失败指标无标签声明但按标签调用~~ | 补标签声明，监控门禁新增「无标签声明 + 带标签调用」拦截；无生产调用方的 `StructExtractor` 已随死代码清理移除 | [17](./17-vision-domain.md)、[13](./13-observability-and-cost.md) |
| SB-18 | 中 | **已修复** | 事件向量操作指标仍以遗留项目名前缀定义，导致规范指标名只定义不增长、`/metrics` 出现两套同义指标 | 已改为复用规范指标定义，实测导出中不再出现遗留前缀指标 | [13](./13-observability-and-cost.md) |
| SB-19 | 中 | **已修复** | 全路由冒烟脚本在上游返回非预期响应时直接解引用空结果而崩溃，导致后续路由全部未被覆盖且报告不落盘 | 引入安全取值辅助方法，失败记入失败清单并继续执行 | [15](./15-testing-and-verification.md) |
| SB-20 | 中 | **已修复** | 外部 RAG 契约桩缺失图谱构建与知识库统计端点，管理端知识库代理无法在本地环境验收 | 桩补齐 `/graph/build`、`/graph/build/{task_id}`、`/knowledge/stats` 并纳入自检与夜间 CI | [15](./15-testing-and-verification.md)、[06](./06-retrieval-and-knowledge.md) |
| SB-21 | 低 | **已修复** | 死代码与失效引用：6 个零引用模块、约 33 个未引用模型、36 个零调用函数、10 个未接线提示词、11 个未读配置键、29 处指向已归档计划文档的注释 | 已全部删除或改写；模块导入门禁与文档死链门禁纳入 CI，后续新增 CI 任务 | [02](./02-code-structure-and-modules.md)、[15](./15-testing-and-verification.md) |
| SB-22 | 低 | **已修复** | 全路由冒烟脚本只让固定坐席确认接单，任务自动分配给另一坐席时，坐席端读销售线程必然 403 | 改为由实际受理人确认接单后再读取线程 | [15](./15-testing-and-verification.md) |
| SB-23 | 低 | **已修复** | WS 冒烟断言只接受「检索命中」，把上游不可用时的「转人工」兜底误判为失败 | 断言兼容两种合法形态：检索命中 或 转人工兜底 | [15](./15-testing-and-verification.md) |

---

## 七、维护触发

- 路由、表、集合、指标、WS 事件、工具或配置项增减时，先更新本篇 §二，再同步对应主责篇。
- SB-01～SB-23 任一缺陷修复后，更新对应主责篇与本表状态，不删除历史事实描述之外的口径说明。
- 修改提示词、模型默认值或部署形态时，同步 [专题-提示词与模型配置表](./prompts-and-model-config.md) 与 [16 篇](./16-deployment-and-operations.md)。
- 任何新增或删除脚本后，同步 [15 篇](./15-testing-and-verification.md) 的脚本清单与 CI 归属。
