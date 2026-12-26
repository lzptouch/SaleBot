# SaleBot 现状分析：总览与流程导航

> **本篇定位**：`docs/analysis/` 的导航入口与文档状态矩阵数据源。只写当前工作区代码事实，不写改造过程。
>
> **核对基线**：2026-12-24（实机复算，P0~P3 商城增强落地后全面刷新）。规模数字的唯一登记处见 [00-overview-and-baseline.md](./00-overview-and-baseline.md)；缺陷总账见 00 篇 §六（SB-01～SB-23）。
>
> **表达纪律**：正文只写组件、函数、状态字段、事件与配置名，不写代码文件路径和行号。

---

## 一、系统边界一句话

SaleBot 是销售、客服与独立商城三域一体的单进程 FastAPI 系统：四个独立 React 前端（用户、客服、审核员、管理员）通过 REST 与统一 `/ws` 接入，销售消息进入 **7 节点 LangGraph** 生成候选话术，按风险与阶段规则自动通过或进入人工审核；客服消息进入 **8 节点 LangGraph**（意图后并行检索与商品工具），通过 `get_stream_writer` 向用户端真流式推送 token，命中升级规则则进入 Redis 排队池，由 `load / idle / decline` 加权策略分配给人工客服；图像消息进入 **4 节点 LangGraph** 完成内容键寻址与分类识别；商城走独立的目录 → 购物车 → 幂等下单 → 支付流水 → 状态机 → 履约链路，与销售 / 客服流程零业务耦合。

系统**不使用本地模板伪装 AI 结果**：LLM 网关不可用时，销售候选落库占位文案并转人工审核，客服则直接进入转人工流程；外部 RAG 未配置或上游故障时，对话检索节点降级为空证据生成，连续失败达阈值自动转人工（见 [06 篇](./06-retrieval-and-knowledge.md)）。

---

## 二、按问题查文档

| 要回答的问题 | 详细入口 | 读完后应能指出 |
| --- | --- | --- |
| 服务启动做了哪些事、关闭是否干净 | [01 §二～§三](./01-system-architecture-and-runtime.md) | `create_all`、Mongo/记忆索引、`seed_base`、调度器启动顺序；关闭阶段释放延迟任务并关闭网关与引擎 |
| 请求经过哪些中间件、错误长什么样 | [01 §四](./01-system-architecture-and-runtime.md) + [03 §一～§二](./03-api-inventory-and-contracts.md) | CORS → Trace 中间件 → 路由；`code=1` 成功信封与 88+3 个错误码 |
| 352 个 HTTP 端点怎么按角色划分 | [03 §三](./03-api-inventory-and-contracts.md) | 按路由标签：管理端平台 64 / 商城管理 49 / 商城 45 / 客服 35 / 用户 39 / 销售 29 / 客服端 28 / 图像管理 19 / 系统 13 / 审核 11 / 认证 9 / 渠道 6 / 用户图像 4 / 根 1 |
| 商城下单、支付、售后与营销怎么走 | [18 篇](./18-mall-domain.md) | 目录 → 购物车 → 幂等下单 → 支付流水（含沙箱网关验签回调）→ 状态机 → 发货 / 部分退款退货；秒杀/券/积分/收藏/评价/消息推送全链路 |
| 销售消息如何变成客户可见的 AI 回复 | [04 §一～§二](./04-conversation-orchestration.md) + [09 §一](./09-human-ai-collaboration.md) | 7 节点图 → 候选落库 → 自动通过 11 项条件或人工审核 → Mongo 落库 + 在线推送/离线落表 |
| 客服流式回复与转人工怎么衔接 | [04 §三～§四](./04-conversation-orchestration.md) | `astream(stream_mode=["custom","values"])` → `typing/delta/ack/final`；命中 `blocked` 会下发 `message.replaced` 撤回 |
| 销售阶段如何推进与守卫 | [05 §三](./05-sales-phase-machine.md) | `ALLOWED` 由 `VALID_TRANSITIONS`（10 条边）派生并叠加高风险意图直达；里程碑与画像已接线 |
| LLM 多厂商如何做主备与熔断 | [08 §一](./08-agents-and-tools.md) | 多协议适配、`(priority, cost, name)` 排序、三态熔断、半开探测泄漏已修 |
| 记忆写在哪里、如何注入 | [07 篇](./07-memory-system.md) | Redis Stream + Mongo `events` 事件流 + `unified_facts` 版本链事实；销售与客服图均已注入上下文 |
| `/metrics` 能看到哪些信号 | [13 篇](./13-observability-and-cost.md) | 自研注册表与官方 `prometheus_client` 双轨合并导出，实测 21 个指标族（`salebot_*` 17 + Python 运行时 4） |
| 测试是否真跑过、覆盖了什么 | [15 篇](./15-testing-and-verification.md) | 2026-12-24 实跑：pytest 211 passed、vitest 12 passed、商城专项冒烟 161/161、图像专项冒烟 15/15、Playwright 27 条通过、七道门禁全绿 |

---

## 三、推荐阅读路径

1. **建立心智模型**：00 → 01 → 04。
2. **排查对话无回复 / 转人工异常**：03（WS 契约）→ 04（双图与状态机）→ 09（分配与容量）→ 14（连接池与限流）。
3. **排查阶段不推进**：05（单迁移表与守卫链）→ 08（提示词资产）。
4. **排查检索或记忆缺失**：06（RAG 配置与异常）→ 07（事件流与事实版本链）。
5. **上线前风险评估**：11（RBAC 与 MFA）→ 13（监控盲区）→ 15（测试缺口）→ 16（生产代理与配置漂移）。

> **项目结构重组与四域模块化改造**：后端已拆为 `modules / platform / shared / bootstrap` 四层（模块层含 `mall / sales / service / vision` 四个业务域），前端四端 `features/` 归档并由架构边界门禁守护；原计划文档已归档移除。

---

## 四、文档实现状态矩阵

> 状态口径：✅ = 主链路实现且可定位；🟡 = 部分实现、存在重要生产/一致性/接线缺口；❌ = 目标能力未实现或不可导入；📄 = 索引或方法论。
> 本矩阵同时覆盖 `analysis/` 与 `knowledge/`，供顶部状态块同步使用。

<!-- status-matrix:start -->
| 文件 | 主题 | 状态 | 实现证据 | 关键缺口 / 偏差 |
|---|---|---|---|---|
| 00-overview-and-baseline.md | 系统事实、规模基线与缺陷总账 | 📄 | 全仓静态统计与 2026-12-19 实机复算 | 单实例开发形态；SB-01～SB-23 全部已修复 |
| 01-system-architecture-and-runtime.md | 单进程架构、启停、中间件与调度器 | ✅ | `lifespan`、`trace_middleware`、`scheduler` | 关闭阶段未显式释放 Mongo/Redis 客户端；无全局 HTTP 限流（仅遥测端点有 IP 限流） |
| 02-code-structure-and-modules.md | 后端分层、移植组件与前端四端 | ✅ | `modules/{mall,sales,service,vision}`、`platform`、`shared`、`bootstrap`、四端 `features/` | 188 个模块导入零失败；模型注册表归 bootstrap；跨域依赖由布局门禁守护 |
| 03-api-inventory-and-contracts.md | 352 HTTP + 1 WS、错误码与帧协议 | ✅ | 14 个路由模块（含商城 62 操作、图像 23 操作）、`ws_event` 统一信封、`register_errors` | `agent.assigned` 部分路径缺统一信封字段；`dlq/replay` 仅对 `default` / `dlq` 生效 |
| 04-conversation-orchestration.md | 销售 7 节点与客服 8 节点主链路（客服工具节点含商城订单/退款/物流卡） | ✅ | `build_sales_graph`、`build_service_graph`、`send_sales_message` | RAG 异常已降级，流式违规可撤回；两图均无 checkpointer，进程中断即丢在途图状态 |
| 05-sales-phase-machine.md | 六阶段、单迁移表与守卫链 | ✅ | `PHASES`、`VALID_TRANSITIONS`、`evaluate_transition`、`phase.jump` | `ALLOWED` 已由 `VALID_TRANSITIONS` 派生；守卫仍依赖意图与里程碑识别准确度 |
| 06-retrieval-and-knowledge.md | 外部 RAG 检索与管理端知识库代理 | ✅ | `ExternalRagClient`、`rag_service`、知识库管理路由 | 对话节点已区分未配置/上游故障降级并支持连续失败转人工；Milvus 适配器位于记忆包而非 RAG 包 |
| 07-memory-system.md | 事件、向量、事实、摘要与注入 | ✅ | `EventStore`、`FactStore`、`EventVectorStore` | 已统一读活跃事实、撤回与擦除三层同步、客服图注入；滚动摘要仍未进上下文 |
| 08-agents-and-tools.md | LLM 网关、提示词、工具与多模态 | ✅ | `LLMGateway`、`load_prompt`、`ToolSpec`、`VisionClient` | JSON 修复不切备；部分移植模块仍未接线（见 SB-15） |
| 09-human-ai-collaboration.md | 候选审核、分配、工单、CSAT、隐私与 AI 质检摘要 | ✅ | `auto_decision`、`assignment`、`operations` | 认领/撤回/复核已落库（G-04），抑制与倒计时已接线（G-05），擦除覆盖三层记忆 |
| 10-evaluation-and-quality.md | 规则裁判、LLM Judge、统计检验与 A/B | 🟡 | `evaluation`、`JudgeService`、评测集防篡改门禁 | 评测集已导出 JSONL 并加 SHA-256 门禁；A/B 分桶与显著性比较未接入 API |
| 11-security-and-compliance.md | 认证、RBAC、CSRF、MFA 与合规审查 | ✅ | 认证模块、内容过滤、合规代理、注入隔离 | 动态 RBAC、入站打标 + Prompt 隔离 + 裁判三态已落地；MFA 绑定需管理员审批 |
| 12-data-model-and-storage.md | 54 张 MySQL 业务表、17 个 Mongo 集合与 Redis | 🟡 | `Base.metadata`、Motor 调用、Redis Key | 全仓 0 外键；Alembic 共 13 个 revision 单头线性（商城评价/收藏秒杀/积分售后等 2026-12-24 批次），后续改表仍需显式 revision |
| 13-observability-and-cost.md | 双轨指标、日志、探针、遥测与成本 | ✅ | 自研指标注册表、官方监控指标定义、`llm_usage` | 双轨合并导出 + 门禁双向校验；遗留前缀指标已消除（SB-18） |
| 14-concurrency-and-capacity.md | 单事件循环、连接池、舱壁与容量模型 | 📄 | 连接池配置、LLM/RAG/Vision 信号量、Lua 占容 | 容量推导属模型而非实测压测；无真实压测报告 |
| 15-testing-and-verification.md | 单测、冒烟、E2E 与静态门禁 | ✅ | 211 个 pytest 用例、12 个 vitest、27 个 E2E、352 路由 + 商城 161 项断言 + 图像 15 项断言 | 纯逻辑单测不连真实库；商城与图像集成用例连真实 MySQL + Redis；冒烟依赖共享演示库且会改库 |
| 16-deployment-and-operations.md | Compose 三库、应用编排、环境变量与 16 个后台 job | ✅ | 三库 Compose + 应用 Compose、后端与四端镜像、`.env.example`、Vite 代理 | 演示密钥为明文默认值，生产需覆盖；非标准端口需显式设置 `VITE_CLIENT_APP` |
| 17-vision-domain.md | 购物场景图像分析工具（analyze_image）、内容键幂等与管理端治理 | ✅ | 图像域服务、3 节点图（无分类）、analyze_image 工具、23 操作、3 表、13 指标 | 单飞为进程内语义；视觉 provider 未配置或欠费时新图 503；图像审核与图像分类已按需求移除 |
| 18-mall-domain.md | 独立商城：目录、营销、下单支付、履约、售后、三类消息中心、商品评价、收藏足迹、秒杀、积分、物流、网关支付与 AI 双域联动 | ✅ | `modules/mall`（23 模块，含 `search` / `review` / `favorite` / `seckill` / `points` / `refund` / `stock_hold` / `logistics`）、商城操作 94 个、20+ 张商城相关表、三类会话消息中心、user/admin 双端页面 | 真实微信/支付宝为沙箱异步通道（验签回调 + 对账 job），生产需配置 `MALL_GATEWAY_SECRET`；快递 100 配置 `EXPRESS100_KEY` 前为确定性 mock 轨迹；与双域联动为只读快照 + 下单编排复用，禁止跨域写表 |
| （已归档移除）四域模块化重组、前端 features 归档与管理端分组侧栏 | ✅ | `app/modules/{mall,sales,service,vision}`、`app/platform`、`app/shared`、`app/bootstrap`、四端 `features/` | 单进程模块化单体；跨域仅放行 handoff/delivery/chat_ocr 等公共契约、（"mall","sales.models"），以及 P0 商城×AI 联动的 7 条只读/编排白名单（sales/service → mall.search/checkout/states/models/logistics） |
| prompts-and-model-config.md | YAML 提示词、场景路由与视觉模型核对 | 📄 | 应用包提示词目录、仓库根提示词目录、兼容配置命名空间 | 存在双份 eval YAML；默认视觉模型名与 README 不一致 |
| 01-langgraph-state-graph.md | 状态图、并行分支与自定义流 | ✅ | `StateGraph`、`get_stream_writer`、`astream` | 无 checkpointer 持久化，进程中断即丢在途图状态 |
| 02-llm-gateway-routing.md | 多协议适配、路由、熔断与限流 | ✅ | `ProviderSpec`、`_ordered`、熔断器与限流器 | 半开探测泄漏已修；未配置成本的 provider 仍会被当作 0 成本优先 |
| 03-sales-phase-state-machine.md | 阶段迁移、单步推进与进入条件 | ✅ | `ALLOWED`、`VALID_TRANSITIONS`、`evaluate_transition` | `ALLOWED` 已由 `VALID_TRANSITIONS` 派生；进入条件依赖里程碑识别准确度 |
| 04-candidate-review-idempotency.md | 自动通过、认领、投递与离线补偿 | ✅ | `auto_decision`、`can_review`、`deliver_candidate`、`scheduler` | 认领人/租约校验、撤回终态、复核落库已完成（G-04） |
| 05-agent-assignment-redis.md | 加权打分、Lua 占容、在线回收 | ✅ | `select_agent`、`commit_assignment`、`sweep_offline_agents` | 双心跳、超时回收与对账已接线（F-01/F-02）；支持倒计时确认接单（G-05） |
| 06-external-rag-contract.md | 检索协议归一化、重试与并发控制 | ✅ | `ExternalRagClient`、`_normalize_hit`、对话降级与计数 | 对话链路已降级（G-01）；以文搜图在 Kquery 模式返回 501 |
| 07-memory-dual-write.md | 单写单读、版本链、摘要与召回 | ✅ | `EventStore`、`FactStore`、`refresh_summary` | 统一读 `unified_facts`（G-03）；移植版聚合器与摘要构建器未接线 |
| 08-multimodal-image-context.md | 图片上传、`analyze_image` 工具调用与购物上下文注入 | ✅ | `read_upload_limited`、`save_upload_image`、`analyze_image`、`image_context_text` | 分块限量读取已接线；视觉模型 503 时聊天发图降级保留消息；无调用方的 `StructExtractor` 已清理 |
| 09-websocket-cookie-isolation.md | WS 握手、信封、重连与 Cookie 隔离 | ✅ | `/ws`、`ws-ticket`、`set_auth_cookies` | 双心跳、重连补拉与四端 Cookie 隔离已修复（F-01/F-06） |
| 10-rbac-csrf-mfa-encryption.md | 权限、会话、CSRF 与 TOTP | ✅ | `require_permission`、`x-csrf-token`、TOTP、Fernet | 动态 RBAC 已生效（F-05）；Cookie `secure=False` 为本地开发配置 |
| 11-rule-llm-compliance.md | 敏感词、注入检测、规则与裁判 | ✅ | S1~S7 规则、AC 自动机、`invoke_judge_api`、三层注入防线 | 入站打标、Prompt 隔离与 `llm_status` 三态已落地（G-02） |
| 12-eval-judge-statistics.md | Rubric、配对检验与 A/B 分桶 | ✅ | `JudgeService`、`paired_t_test`、`assign_variant` | 数学实现完整，但 A/B 与显著性比较未接入 API |
| 13-observability-cost-tracking.md | 双注册表、用量成本与前端遥测 | ✅ | `Registry.render`、`llm_usage`、`installTelemetry` | 视觉抽取指标标签已修复，门禁支持双向校验（G-00） |
| 14-frontend-shared-packages.md | 四端路由、共享包与构建代理 | ✅ | 四端 `App.tsx`、5 个 workspaces 包 | 本地草稿与倒计时接单已落地（G-05/G-06）；表格 `key` 用下标 |
| 15-testing-and-smoke.md | 单测、冒烟与 E2E 分层 | ✅ | `test_core`、`test_reliability`、`test_phase2`、`api_smoke`、Playwright | 共享演示库非隔离测试；冒烟脚本会改开发库 |
| 16-vision-pipeline-idempotency.md | 内容寻址、单飞、共享 deadline 与防脏闸门 | ✅ | `content_key`、`singleflight`、`shared/deadline`、3 节点图（无分类）与闸门 | 单飞不跨副本；多图平均指纹理论碰撞 |
<!-- status-matrix:end -->
