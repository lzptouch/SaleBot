# SaleBot 文档中心

> **事实基准**：当前工作区代码 ｜ **最后核验**：2026-12-19
> **入口原则**：本页只负责导航与口径声明；规模数字、能力状态与缺陷编号各有唯一归属处，不在本页复制第二份。
> **表达纪律**：正文只写模块名、组件名、类/函数符号与稳定契约（接口 URL、配置键、指标名、错误码、枚举值），不写源码文件路径与行号。

---

## 一、先看什么

| 目标 | 推荐路径 |
|---|---|
| 第一次了解项目 | [总览与事实基线](./analysis/00-overview-and-baseline.md) → [系统架构与运行时](./analysis/01-system-architecture-and-runtime.md) → [会话编排与主链路](./analysis/04-conversation-orchestration.md) |
| 准备面试 | 先读 [analysis 索引与状态矩阵](./analysis/README.md)，再按岗位选择 [interview/](./interview/) 题库 |
| 查接口或错误码 | [接口清单与契约](./analysis/03-api-inventory-and-contracts.md) → [数据模型与存储](./analysis/12-data-model-and-storage.md) |
| 查 AI / Agent 链路 | [销售阶段机](./analysis/05-sales-phase-machine.md) → [检索与知识库](./analysis/06-retrieval-and-knowledge.md) → [记忆系统](./analysis/07-memory-system.md) → [智能体与工具](./analysis/08-agents-and-tools.md) |
| 查人机协同与运营 | [人机协同与运营闭环](./analysis/09-human-ai-collaboration.md) → [评测与质量](./analysis/10-evaluation-and-quality.md) → [安全治理与合规](./analysis/11-security-and-compliance.md) |
| 评估容量与质量 | [可观测性与成本](./analysis/13-observability-and-cost.md) → [并发与容量](./analysis/14-concurrency-and-capacity.md) → [测试与验证](./analysis/15-testing-and-verification.md) |
| 查图像识别域 | [图像识别域](./analysis/17-vision-domain.md) → [图像识别流水线与内容键幂等](./knowledge/16-vision-pipeline-idempotency.md) → 四域模块化改造（已归档） |
| 部署与排障 | [部署与运维](./analysis/16-deployment-and-operations.md) → [提示词与模型配置表](./analysis/prompts-and-model-config.md) |
| 30 秒启动项目 | 根目录 `README.md`（环境安装、种子数据、验收命令） |

---

## 二、现状分析 `analysis/`

现状分析回答“系统现在是什么、怎么运行、哪里会失效”。每篇都以当前代码为事实源，包含分步流程、Mermaid 图、设计取舍和已知边界。

| 编号 | 文档 | 回答的问题 |
|---|---|---|
| 00 | [总览与事实基线](./analysis/00-overview-and-baseline.md) | 定位、技术栈、规模基线、关键缺陷总账 |
| 01 | [系统架构与运行时](./analysis/01-system-architecture-and-runtime.md) | 单进程 FastAPI、启停顺序、中间件链、连接池与 12 任务调度器 |
| 02 | [代码结构与模块职责](./analysis/02-code-structure-and-modules.md) | 后端分层、移植组件边界、领域服务与前端四端结构 |
| 03 | [接口清单与契约](./analysis/03-api-inventory-and-contracts.md) | 275 路径 / 317 HTTP 操作、1 WS、97 个错误码与帧协议 |
| 04 | [会话编排与主链路](./analysis/04-conversation-orchestration.md) | 销售 7 节点图、客服 8 节点图、流式输出与转人工状态流转 |
| 05 | [销售阶段机](./analysis/05-sales-phase-machine.md) | 六阶段、单一迁移表与派生关系、意图单步推进、守卫链与强制跳转 |
| 06 | [检索与知识库链路](./analysis/06-retrieval-and-knowledge.md) | 外部 RAG（Kquery/Generic）契约、重试并发、未配置与上游故障两种降级边界 |
| 07 | [记忆系统](./analysis/07-memory-system.md) | 事件/向量/事实/摘要新旧双写、上下文注入与查询 |
| 08 | [智能体与工具生态](./analysis/08-agents-and-tools.md) | LLM 网关、提示词资产、20 个工具（含 `analyze_image`）与多模态视觉理解 |
| 09 | [人机协同与运营闭环](./analysis/09-human-ai-collaboration.md) | 候选审核、加权分配、工单 SLA、CSAT、隐私导出与擦除 |
| 10 | [评测与质量](./analysis/10-evaluation-and-quality.md) | 规则裁判、LLM Judge、统计显著性检验、A/B 分桶与断链 |
| 11 | [安全治理与合规](./analysis/11-security-and-compliance.md) | Argon2id、四端 Cookie/CSRF、RBAC、MFA 与双层合规审查 |
| 12 | [数据模型与存储](./analysis/12-data-model-and-storage.md) | 47 张 MySQL 业务表、17 个 Mongo 集合、Redis Key 与迁移现状 |
| 13 | [可观测性与成本](./analysis/13-observability-and-cost.md) | 自研与官方指标双轨合并导出（实测 21 个指标族）、成本与前端遥测 |
| 14 | [并发与容量](./analysis/14-concurrency-and-capacity.md) | 事件循环、连接池、舱壁限流、容量泄漏与容量推导 |
| 15 | [测试与验证](./analysis/15-testing-and-verification.md) | 182 单测、12 前端单测、24 条 E2E、317 路由冒烟、商城 109 项与图像 15 项断言 |
| 16 | [部署与运维](./analysis/16-deployment-and-operations.md) | Compose 三库与应用编排、镜像与 Nginx、配置漂移与排障 |
| 17 | [图像识别域](./analysis/17-vision-domain.md) | `analyze_image` 工具、购物场景结构化分析、内容键幂等、防脏闸门与管理端监控 |
| 18 | [商城域](./analysis/18-mall-domain.md) | 独立商城：SPU/SKU、购物车、幂等下单、支付流水、履约状态机、消息中心与管理端 |
| 专题 | [提示词与模型配置表](./analysis/prompts-and-model-config.md) | YAML 模板、场景路由、视觉与向量模型配置核对 |

---

## 三、知识点 `knowledge/`

知识点回答“技术原理是什么、项目为什么这样做、失败时怎么样”。每篇包含通用原理、本项目落位、完整流程、设计取舍、已知边界和检查清单，至少 3 张 Mermaid 图。

| 编号 | 文档 | 主题 |
|---|---|---|
| 01 | [LangGraph 状态图与流式编排](./knowledge/01-langgraph-state-graph.md) | StateGraph、条件边、并行扇出、`get_stream_writer` 自定义流 |
| 02 | [LLM 网关多 Provider 路由与熔断限流](./knowledge/02-llm-gateway-routing.md) | 声明式适配、成本排序、三态熔断、半开探测与滑动窗口 |
| 03 | [销售六阶段状态机与守卫设计](./knowledge/03-sales-phase-state-machine.md) | 单步推进、单一迁移表与派生关系、进入条件与反停滞 |
| 04 | [人机协同候选审核与投递幂等](./knowledge/04-candidate-review-idempotency.md) | 自动通过门槛、认领租约、改稿投递、抽样与撤回 |
| 05 | [客服智能分配与 Redis 容量一致性](./knowledge/05-agent-assignment-redis.md) | load/idle/decline 加权、Lua 占容、在线 TTL 与回池 |
| 06 | [外部 RAG 检索契约与故障边界](./knowledge/06-external-rag-contract.md) | Kquery/Generic 归一化、重试退避、超时与异常传播 |
| 07 | [记忆系统双写架构与事实生命周期](./knowledge/07-memory-dual-write.md) | 事件流、Milvus 语义召回、事实版本链与确定性摘要 |
| 08 | [多模态图片理解与上下文注入](./knowledge/08-multimodal-image-context.md) | 图片校验、base64 Vision 调用、舱壁与上下文拼接 |
| 09 | [WebSocket 实时通信与多端 Cookie 隔离](./knowledge/09-websocket-cookie-isolation.md) | 一次性票据、统一信封、指数退避、离线补投与四端 Cookie |
| 10 | [RBAC、CSRF、MFA 与字段加密安全](./knowledge/10-rbac-csrf-mfa-encryption.md) | 内置字典与动态表合并、双提交 CSRF、TOTP 与 Fernet |
| 11 | [规则与 LLM 双层合规审查](./knowledge/11-rule-llm-compliance.md) | 敏感词自动机、注入检测、流式拦截边界与最严裁决 |
| 12 | [评测裁判与统计显著性检验](./knowledge/12-eval-judge-statistics.md) | 加权 Rubric、配对 t 检验、比例 z 检验与 Bootstrap |
| 13 | [可观测性双轨指标与成本追踪](./knowledge/13-observability-cost-tracking.md) | 自研注册表与官方客户端合并导出、标签双向校验、用量落库 |
| 14 | [前端四端架构与共享包设计](./knowledge/14-frontend-shared-packages.md) | npm workspaces、轻量 Hook 状态、API/WS 客户端与生产串端风险 |
| 15 | [测试策略与冒烟验收体系](./knowledge/15-testing-and-smoke.md) | 单元替身、全路由冒烟、WS 冒烟与 Playwright 四端协同 |
| 16 | [图像识别流水线与内容键幂等](./knowledge/16-vision-pipeline-idempotency.md) | 内容寻址、多图平均指纹、单飞、共享 deadline 与防脏闸门 |
| 17 | [记忆冲突合并与事实版本链](./knowledge/17-memory-conflict-merging.md) | append-only 取代链、置信度 max 合并、同值提及累积与显式撤回语义 |

---

## 四、面试题库 `interview/`

题库把前两类事实转成可复述答案。每题以“流程/事实 + 原理/取舍”为主，明确区分已实现、默认关闭、未接线和已知缺陷，不把规划当现状。

| 题库 | 主要覆盖 |
|---|---|
| [会话与客服流程 50 题](./interview/conversation-and-service-flow-50q.md) | WS 接入、客服 8 节点、流式输出、转人工、分配、关单与 CSAT |
| [销售编排与阶段机 50 题](./interview/sales-orchestration-50q.md) | 销售 7 节点、候选生成、六阶段、守卫链、强制跳转 |
| [LLM 网关与多模态 50 题](./interview/llm-gateway-and-multimodal-50q.md) | 多 Provider、路由、熔断、限流、SSE、视觉理解与工具调用 |
| [RAG 检索与记忆系统 50 题](./interview/rag-and-memory-50q.md) | 外部检索契约、重试降级、事件流、事实双写、摘要与语义召回 |
| [人机协同与合规评测 50 题](./interview/human-ai-compliance-50q.md) | 自动通过、认领租约、工单 SLA、合规双层、Judge 与统计检验 |
| [安全权限与数据存储 50 题](./interview/security-and-storage-50q.md) | Argon2id、Cookie/CSRF、RBAC、MFA、MySQL/Mongo/Redis 与隐私 |
| [前端四端与实时交互 50 题](./interview/frontend-and-realtime-50q.md) | 四端路由、共享包、状态管理、WS 客户端、埋点与构建 |
| [部署可观测性与容量测试 50 题](./interview/deployment-observability-capacity-50q.md) | Compose、配置、双轨指标、并发容量、单测、冒烟与 E2E |
| [图像识别与多模态迁移 50 题](./interview/vision-and-migration-50q.md) | 迁移取舍、内容键与单飞、双视觉模型、deadline 与防脏闸门 |

---

## 五、事实与写作纪律

1. **单一事实源**：规模数字只在 [00 篇](./analysis/00-overview-and-baseline.md)登记；接口归 03，表与集合归 12，指标归 13，测试结论归 15。
2. **正文不写源码路径与行号**：使用模块名、组件名、类/函数符号和稳定契约；接口 URL、配置键、Redis Key、指标名、表名、集合名可以保留。
3. **有代码不等于有调用点**：移植自 SaleHelper / KAiSupport 的未接线组件必须写“仅定义/未消费”或“导入即缺依赖”。
4. **正常链路与缺陷并列**：先讲设计流程，再讲当前偏差和影响，不把缺陷包装成特性。
5. **测试结论必须有环境**：2026-12-24 本次核验实跑了 Ruff、211 个后端单测、12 个前端单测、四端 `tsc --noEmit` 与 `vite build`、七道后端与文档门禁、商城专项冒烟（161 项）与图像专项冒烟（15 项）、Playwright 27 条通过；上游 LLM 欠费导致的用例失败已单独注明而非代码缺陷。
6. **Mermaid 规范**：节点使用短 id，中文标签加双引号；`sequenceDiagram` 消息体不使用半角分号；同一 id 不重复定义。

---

## 六、迁移与实测档案 `plan/`

| 档案 | 内容 |
|---|---|
| [对标分析与差距总览](./plan/comparison-analysis.md) | 七域能力全景；与 Dify / Coze / Chatwoot / Intercom Fin / Zendesk / Gong / Agentforce / Kquery 的功能差距矩阵与实现方法差距；P0/P1/P2 收敛策略 |
| [对齐计划总览](./plan/alignment-overview.md) | 7 条可并行工作流的分工矩阵、契约冻结区、迁移接线规则、集成顺序与完成定义 |
| [W1 销售域](./plan/align-w1-sales.md) | prompt 版本化、阶段机外置配置、管道看板数据出口 |
| [W2 客服域](./plan/align-w2-service.md) | 质检评分卡、渠道适配器、坐席 Copilot、效率指标 |
| [W3 商城域](./plan/align-w3-mall.md) | 营销事件 outbox 化、检索两阶段接口、对账增强 |
| [W4 图像识别域](./plan/align-w4-vision.md) | 解析置信度透传、标注回流、多文件批次 |
| [W5 平台支撑域](./plan/align-w5-platform.md) | Prompt 版本契约、评测线上采样、审计推送、记忆冲突策略 |
| [W6 前端](./plan/align-w6-frontend.md) | 共享包契约测试、富文本消息、效率指标卡、管道看板、Copilot 交互 |
| [W7 基础设施](./plan/align-w7-infra.md) | 任务执行器抽象、优雅停机、全局限流、outbox 原语、模态指标、分层探针（兼集成负责人） |
| [商城丰富化与三类消息中心：现状分析与实施计划](./plan/mall-enrichment-and-message-centers.md) | 参考开源商城的首页/营销/详情/结算丰富化方案，以及「系统消息 / 优惠大促与销售 / 售后客服」三类会话消息中心设计与分阶段代码修改清单 |
| （已归档移除）项目结构重组与四域模块化改造计划 | 同类开源对标、客服/销售/图像/商城四域后端分层、前端四端 features 归档、管理端分组侧栏、阶段 0～5 实施清单与完成记录 |
| [legacy-image 截图](./screenshots/legacy-image/) | 迁移前独立图像控制台 6 张历史界面截图（现行用户端直接在销售/客服会话上传图片，管理端保留 `/image-*` 治理页） |

> 注：早期图像迁移计划、双项目对比报告与 `legacy-benchmarks/` 原始 JSON 未随当前工作区保留，相关结论已沉淀在 [17-图像识别域](./analysis/17-vision-domain.md)。
