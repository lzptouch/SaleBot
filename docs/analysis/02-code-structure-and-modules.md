# 02 · 代码结构与模块职责

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：后端分层、移植组件与前端四端
> - 状态：**✅ 已实现**
> - 实现证据：`modules/{mall,sales,service,vision}`、`platform`、`shared`、`bootstrap`、四端 `features/`
> - 关键缺口 / 偏差：188 个模块导入零失败；模型注册表归 bootstrap；跨域依赖由布局门禁守护
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：梳理后端分层与真实依赖、每个领域模块的关键函数与数据存储、移植组件的接线状态，以及前端四端与共享包的结构边界。
> **事实基准**：2026-12-13 当前代码，按 121 个 Python 文件的包结构与主要模块逐文件核对。规模数字见 [00-总览与事实基线](./00-overview-and-baseline.md)。

---

## 一、后端分层与真实依赖方向

后端 `app/` 包按「组合根 + 四大业务域 + 平台支撑 + 共享内核」纵切组织，全部 188 个模块均可独立导入：

```mermaid
flowchart TB
    subgraph BOOT["bootstrap/（组合根）"]
        B1["lifespan 启停与种子数据"]
        B2["routers 路由扁平挂载"]
        B3["jobs / purge 任务与擦除注册"]
        B4["models 全量 ORM 注册表"]
    end
    subgraph MOD["modules/（四大核心业务域）"]
        M1["service 客服域：会话/分配/在线池/转人工/工单SLA/8节点图"]
        M2["sales 销售域：候选审核投递/六阶段守卫/报价跟进/7节点图"]
        M3["vision 图像域：3节点流水线（无分类）/analyze_image工具/内容键单飞"]
        M4["mall 商城域：目录/营销优惠/购物车/下单支付/6状态订单机/三类消息通知"]
    end
    subgraph PLAT["platform/（平台支撑域）"]
        P1["identity 账号RBAC/MFA"]
        P2["knowledge 外部RAG/图谱"]
        P3["memory 事件事实摘要向量"]
        P4["compliance / evaluation / operations / audit"]
    end
    subgraph SHR["shared/（共享内核）"]
        S1["llm 统一网关（含 vision_ocr）/ rag / ws"]
        S2["db / mongo / redis_client / errors / serialization"]
        S3["security 注入检测与内容安全 / 韧性 / 可观测性"]
    end
    BOOT --> MOD
    BOOT --> PLAT
    MOD --> SHR
    PLAT --> SHR
    MOD -.->|"sales 仅调用公共契约"| M1
    MOD -.->|"mall 复用 sales.models 的既有表"| M2


---

## 二、领域模块的关键函数与数据存储

| 领域模块 | 关键函数 | 主要读写 |
| --- | --- | --- |
| `identity` | `find_account`、`login`、`create_account`、`update_account`、`reset_password`、`change_password`、`list_accounts` | MySQL `accounts`、`customer_profiles`；Redis 会话；最后管理员保护 |
| `sales` | `ensure_thread`、`append_sales_message`、`send_sales_message`、`auto_decision`、`deliver_candidate`、`claim/release/approve/reject/recall_candidate`、`qa_verdict`、`create_sales_handoff`、`send_sales_agent_message` | Mongo `conversations / sales_messages`；MySQL `sales_candidates / handoff_tasks / queue_entries / offline_message` |
| `service` | `create_session`、`append_message`、`session_messages`、`create_handoff`、`assign_next`、`request_service_message`、`send_agent_message`、`close_session`、`cancel_handoff`、`accept/decline/transfer/resolve/return_to_ai`、`set_presence/heartbeat`、`performance` | MySQL `service_sessions / service_messages / handoff_tasks / queue_entries / handoff_events / assignment_records`；Redis 在线态与队列 |
| `ai` | `build_sales_graph`、`build_service_graph`、`run_service_graph`、`stream_service_graph` | 无直接存储；调用 `llm_tasks`、`rag_service`、`compliance`、`phase` |
| `llm_tasks` | `analyze_intent`、`plan_strategy`、`generate_sales_answer`、`generate_service_answer`、`review_compliance_llm`、`judge_answer_llm` | LLM 网关；提示词 YAML |
| `phase` | `normalize`、`allowed_next`、`target_for_intent`、`next_phase`、`evaluate_transition`、`record_transition`、`jump`、`history` | Mongo `conversations.phase / phase_history`；`sales_messages` 系统消息 |
| `assignment` | `load_strategy`、`save_strategy`、`candidates`、`select_agent`、`load_overview`、`records`、`stats`、`reassign` | MySQL `system_config / assignment_records`；Redis `agent:last_assign:*` |
| `pool` | `set_presence`、`heartbeat`、`force_offline`、`try_occupy_agent_capacity`、`release_agent_capacity`、`commit_assignment`、`sweep_offline_agents`、`dispatch_queued` | Redis 在线 Hash/ZSet、队列 ZSet、分配锁；MySQL 任务/会话 |
| `delivery` | `push_or_store`、`pending`、`acknowledge`、`replay_for_account`、`replay_pending` | MySQL `offline_message`；WS `ConnectionManager` |
| `operations` | 工单、CSAT、公告、看板、报表、审计、合规记录、评测记录、隐私导出/擦除、笔记、工具分发 | 多数运营表 + Mongo `compliance_reviews / eval_results` |
| `tools` | `ToolSpec` 注册表、`execute_tool`、`list_tools` | 通过 `operations._invoke_tool_impl` 查 MySQL；写 `audit_log` |
| `multimodal` | `read_upload_limited`、`save_upload_image`、`build_image_analysis`、`image_context_text`、`enrich_order_context` | 本地 `data/uploads`；`analyze_image` 工具；Mongo/MySQL 消息附件 |
| `evaluation` | `scenes`、`cases`、`list_db_cases`、`save_db_case`、`judge_with_llm`、`start_batch_run`、`get_batch_run`、`aggregate` | Mongo `eval_cases / eval_runs / eval_results` |
| `compliance` | `classify`、`classify_with_llm`、`rules` | 规则引擎；调用 `ComplianceAgent`；结果由调用方落库 |
| `audit` | `audit(actor_id, role, action, resource_type, resource_id, before, after)` | MySQL `audit_log` |

---

## 三、移植组件的接线状态（有代码 ≠ 可运行）

项目从 SaleHelper / KAiSupport 复用了大量契约与组件，但 SaleBot 的实际主链路做了裁剪：

| 模块 | 设计能力 | 当前真实状态 |
| --- | --- | --- |
| 记忆聚合与摘要构建（`memory_digest`、`working_memory`、`query_engine`、`long_term_memory`） | 五路记忆聚合、Redis 摘要缓存、工作记忆隔离、时间衰减 | **未接入主链路**；上下文注入实际走旧事实表 + Milvus 召回 |
| 记忆服务（记忆服务） | 统一记忆写入与画像持久化队列 | **导入即失败**：顶层引用不存在的 `memory_extractor`、`orchestration_access` 与队列模块 |
| 本地 OCR 与结构化抽取（`ocr_extractor`） | pytesseract 本地 OCR | **未接线**；主链路统一走 `analyze_image` 工具 + `LLMGateway.chat(scene="image_extract")`；原未接线的 `struct_extractor` 已随死代码清理删除 |
| 生成质量指标与评测执行器（`generation_metrics`、`runner`） | 忠实度/相关性四指标、A/B 对比执行 | **导入即失败**：引用不存在的 `components.agent.*` 模块（见 [10 篇](./10-evaluation-and-quality.md)） |
| 角色输出契约（角色契约与 Agent DTO） | Analyst/Strategist/Actor 强类型输出与 Harness 校验 | **未接线**：销售第 6 节点只做规则合规检查 |
| 异步合规队列（`components/compliance/review_agent.ComplianceService`） | 有界队列、重试、死信与 Mongo 恢复 | **未启动**：应用入口 未调用 `start_worker()`，管理端两个审查接口都走同步 |
| 图记忆抽取（图记忆抽取、阶段抽取器） | 知识图谱与阶段抽取 | **未接线**；`phase_extractor` 期望的 `Command` 返回与当前扁平 State 不匹配 |
| Milvus 适配器（Milvus 适配器） | 事件向量写入与召回 | 被 `EventVectorStore` 间接使用，但不是 HTTP RAG 客户端；命名易混淆 |

**设计取舍**：保留移植契约便于后续能力对齐，但在文档和面试中必须明确标注边界，不能把目录里存在的文件当作已上线能力。

---

## 四、前端四端与共享包结构

前端采用 npm workspaces 单仓多包（`apps/*` + `packages/*`），四端均为 React 18 + TypeScript + Vite 5 + React Router 6，源码按 `app/`（入口/布局/路由）+ `features/<domain>/`（页面、组件、`api.ts`、懒加载路由）+ `shared/` 组织，不依赖 Redux 或 Ant Design。

```mermaid
flowchart LR
    subgraph APPS["apps/（四独立 SPA，按 features 纵切）"]
        U["user-web :5273<br/>home/messages/sales/service/tickets/help/profile + 商城 7 页"]
        A["agent-web :5274<br/>5 页：inbox/queue/tickets/performance/profile"]
        R["reviewer-web :5275<br/>6 页：queue/queue:detail/auto/history/stats/profile"]
        D["admin-web :5276<br/>28 页：overview/service/sales/vision/mall/platform/profile"]
    end
    subgraph PKGS["packages/（5 个共享包）"]
        P1["@salebot/api-client"]
        P2["@salebot/auth"]
        P3["@salebot/ws-client"]
        P4["@salebot/ui（分组 AppShell/图标/数据组件/上传器）"]
        P5["@salebot/types"]
    end
    U --> PKGS
    A --> PKGS
    R --> PKGS
    D --> PKGS
    P2 --> P1
    P4 --> P1
```

### 4.1 管理端分组侧栏与四端页面

管理端左侧栏按「总览 + 客服服务 + 销售服务 + 图像分析 + 商城运营 + 平台与经营（可折叠）+ 个人」7 组组织，支持内联 SVG 图标、待办徽标、细粒度权限过滤与 `?domain=service|sales` 精确高亮。`/conversations` 是一个调度页，按查询参数分发到客服会话或销售会话视图。四端一级页面全部启用 `React.lazy` 路由级代码分割，并由 `scripts/check_boundaries.mjs` 守护跨 feature 导入与网络原语收敛（当前检查 129 个文件、0 违规）。

**前端规模基线（2026-12-19 实测）**：源码 155 个文件 / 9,959 行（含样式）；业务路由 52 条（用户 13 + 客服 5 + 审核 6 + 管理 28）；共享包 5 个，其中 `reviewer-web` 不依赖 WS 包（该端无实时通道需求）。前端全局状态以 React Context 为主：`AuthContext` 提供鉴权，用户端 `UserRealtimeProvider` 维护全局唯一 `SaleBotSocket`、三类消息未读摘要与实时 Toast；无 Redux / Pinia / Zustand 等全局状态库。用户端独立的 `/images` 图像分析页已下线，图像分析完全在会话内上传触发。


---

## 五、维护触发

- 新增或删除领域模块、移植组件被正式接线、或清理不可导入的死代码。
- 前端新增共享包、引入全局状态库、或为客服/审核端接入实时通道。
