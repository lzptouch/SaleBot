# 04 · 会话编排与主链路

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：销售 7 节点与客服 8 节点主链路（客服工具节点含商城订单/退款/物流卡）
> - 状态：**✅ 已实现**
> - 实现证据：`build_sales_graph`、`build_service_graph`、`send_sales_message`
> - 关键缺口 / 偏差：RAG 异常已降级，流式违规可撤回；两图均无 checkpointer，进程中断即丢在途图状态
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐节点、逐分支拆解销售 7 节点图、客服 8 节点图、WS 流式桥接与客服会话状态流转。
> **事实基准**：2026-12-13 当前代码，按 AI 编排、销售域、客服域、LLM 任务与 WS 路由的实现单元 逐函数核对。缺陷编号引用 [00 篇 §六](./00-overview-and-baseline.md)。

---

## 一、销售域 7 节点 LangGraph

### 1.1 State 与执行模型

销售图使用 `StateGraph(AgentState)`（`TypedDict, total=False`），**不挂 checkpointer**：每次请求由 `send_sales_message` 重新组装 `text / account_id / thread_id / current_phase / memory_context` 后全量 `ainvoke`，执行完即丢弃 State。这意味着进程中断无法断点续跑，但也避免了跨轮状态污染。

State 实际使用的键可分四组：

| 分组 | 键 |
| --- | --- |
| 输入 | `text, account_id, thread_id, current_phase, memory_context` |
| 意图与策略 | `history, intent, intent_confidence, need_human, emotion, key_objection, facts, intent_analysis, persona_id, persona_reason, strategy, key_points` |
| 阶段 | `phase, phase_from, phase_target, phase_reason, phase_guarded` |
| 生成与收口 | `chunks, cards, generated_answer, follow_up, validation_status, risk_level, compliance, status, citations, error, error_detail` |

### 1.2 图拓扑与静态/条件边

```mermaid
flowchart TB
    S([START]) --> N1["1. user_message_handler_node"]
    N1 --> N2["2. intent_analysis_node"]
    N2 -->|"存在 error"| N7["7. output_generation_node"]
    N2 -->|"正常"| N3["3. strategy_analysis_node"]
    N3 -->|"greeting / complaint / refund / human"| N5["5. answer_generation_node"]
    N3 -->|"其他意图"| N4["4. rag_query_node"]
    N4 --> N5
    N5 --> N6["6. role_validation_node"]
    N6 --> N7
    N7 --> E([END])
```

- 静态边：`START → 入站 → 意图`、`检索 → 回答`、`回答 → 校验 → 输出 → END`。
- 条件边 1：`sales_after_intent` 只判断 `state.get("error")`，有错直接去输出节点，跳过策略、检索与回答。
- 条件边 2：`sales_route` 只按意图跳过检索，集合是 `{greeting, complaint, refund, human}`；其余（含 `price / product / shipping / renewal / general`）都进入检索。

### 1.3 逐节点输入、调用、写出与失败分支

| # | 节点（函数） | 读取 / 调用 | 写出 State | 失败与降级 |
| --- | --- | --- | --- | --- |
| 1 | 入站（`sales_inbound`） | `text.strip()`；`_sales_history` 从 Mongo `sales_messages` 取 `type ∈ {user_message, ai_sent, human_sent}` 的最近 8 条，倒序后翻转 | `text, history` | 空文本 → `_fail("EMPTY_INPUT")`，`status=failed` |
| 2 | 意图（`sales_intent`） | `llm_tasks.analyze_intent` → `build_messages("sales_intent")` → `chat_json(scene="intent", max_tokens=700)` | `intent, intent_confidence, need_human, emotion, key_objection, risk_level, facts, intent_analysis` | 捕获 `LLMError` → `INTENT_LLM_UNAVAILABLE`，`status=failed` |
| 3 | 策略（`sales_strategy`） | `normalize(current_phase)`、`allowed_next`；`plan_strategy` → `sales_strategy.yaml` → `chat_json(scene="strategy")`；随后 `evaluate_transition` | `persona_id, persona_reason, strategy, key_points, target_phase, phase_from, phase, phase_target, phase_guarded`（以及 plan 其余键） | LLM 异常 → `STRATEGY_LLM_UNAVAILABLE`；守卫回退见 [05 篇](./05-sales-phase-machine.md) |
| 4 | 检索（`sales_retrieve`） | `_enrich_query`：文本短于 12 字时拼最近 2 条用户发言，再按意图追加提示词；`rag_service.search(top_k=4)`；`intent ∈ {price, product, renewal, general, sales}` 时走 `modules/mall/search.search_products` 检索式推荐（关键字 + 销量排序，统一商品卡带 `id/product_url`） | `chunks, cards` | **未捕获 `ExternalRagError`**，未配置或上游故障时异常冒泡为 500（SB-03） |
| 5 | 回答（`sales_answer`） | `generate_sales_answer`：`sales_actor.yaml`，`temperature=0.3`、`max_tokens=900`；`strategy` 末尾追加 `stage_patterns(phase)`；知识片段格式化为 `[n] doc_id=... title=...` | `generated_answer, citations, follow_up, risk_level` | 空回答抛 `LLMFormatError`；`LLMError` → `ANSWER_LLM_UNAVAILABLE` |
| 6 | 校验（`sales_role_validation`） | 若已有 `error` 直接 `validation_status=failed`；否则 `compliance.classify(generated_answer)` | `validation_status` | 规则命中 `blocked` → `failed`；**不做角色契约校验**（`RoleValidationReport` 未接线） |
| 7 | 输出（`sales_output`） | 有 `error` → 直接失败；否则 `compliance.classify_with_llm(text)` | `status, risk_level, compliance` | `blocked` → `status=blocked, risk_level=critical`；`need_human` → `handoff_required`；`needs_review` → `succeeded/high`；普通按意图给 `low` 或 `medium` |

### 1.4 图结果到候选落库的精确顺序

1. `send_sales_message` 调用 `phase_engine.record_transition(thread_id, current_phase, result.phase, reason='intent:...', source='graph', target=phase_target)`；阶段未变时直接返回 `changed=False`，不写历史。
2. `memory.apply_llm_facts(account_id, result.facts, source='sales:{request_message_id}')` 回写事实。
3. 统计当日 `approval_mode='auto'` 的候选数 `daily_count`。
4. 构造 `SalesCandidate`：
   - `status` 初始 `pending`；
   - 失败时正文固定为「AI 服务暂时不可用，该消息已进入人工审核队列，请人工跟进。」，`risk_level='high'`，`compliance` 合并 `llm_error`；
   - `compliance.blocked` 时直接 `status='rejected'`、`reject_reason='合规规则判定拦截'`。
5. `auto_decision` 检查 11 项条件（见 [09 篇](./09-human-ai-collaboration.md)），并把快照写入 `auto_rule_snapshot`，`auto_rule='low_risk_v1'`。
6. 命中自动通过：`status='approved'`、`approval_mode='auto'`、`reviewed_by='system:auto'`、`auto_approved_at=now`，`qa_sample = daily_count == 0 or random.random() < 0.1`。
7. 提交后记录 `candidate_created` 记忆事件；自动通过则 `deliver_candidate` 并更新为 `delivered`、写 `delivered_message_id` 与 `delivered_at`，再写审计；否则向 `reviewer` 角色广播 `review.new`。
8. 最后刷新一次摘要并返回：`candidate`、`candidate_id`、`thread_id`、`status`（自动通过时返回 `delivered`，否则候选状态）、`message`（用户消息）、`phase`、`phase_changed`。

> 自动通过条件是 **11 项**而不是 10 项：开关、`succeeded`、低风险、无 `blocked`、无 `needs_review`、无 findings、`validation_status=valid`、前 3 阶段、非敏感意图、长度 10~800、当日限额未满。

---

## 二、客服域 8 节点 LangGraph 与流式桥接

### 2.1 图拓扑与并行语义

```mermaid
flowchart TB
    S([START]) --> I["1. inbound"]
    I --> IT["2. intent"]
    IT --> RT["3a. retrieve（外部 RAG）"]
    IT --> TL["3b. tool（商品卡片）"]
    RT --> AN["4. answer"]
    TL --> AN
    AN --> GD["5. guard（规则+LLM 合规）"]
    GD --> HD["6. handoff_decision"]
    HD --> OP["7. output"]
    OP --> E([END])
```

客服图全部是静态边，`intent` 同时指向 `retrieve` 与 `tool`，形成并行扇出；两个分支只写各自的 `chunks` / `cards` 键，最终在 `answer` 节点汇聚。并行不是 `asyncio.gather` 显式编排，而由 LangGraph 超步调度执行。

### 2.2 逐节点逻辑与边界

| 节点（函数） | 读取 / 调用 | 写出 State | 边界 |
| --- | --- | --- | --- |
| 入站（`service_inbound`） | 裁剪文本；`_service_history` 从 MySQL `service_messages` 按 `seq` 倒序取 8 条再翻转 | `text, history` | 空文本 → `EMPTY_INPUT` |
| 意图（`service_intent`） | `analyze_intent(domain='service')` → `service_intent.yaml`；随后 `service_requires_human` 二次判定 | `intent, intent_confidence, need_human, risk_level, facts` | LLM 异常 → `failed + need_human=True`；**`memory_context` 固定传空** |
| 检索（`service_retrieve`） | `need_human` 或已有 `error` 时直接返回空；否则 `_enrich_query` + `rag_service.search(top_k=5)` | `chunks` | 未捕获 RAG 异常（SB-03） |
| 工具（`service_tools`） | 两级：① 售后意图（`shipping/refund/complaint/order` 意图或订单类关键词）优先调 `modules/service/mall_tools` 查**当前用户自己的**订单/退款快照，产出 `kind=order/refund` 卡片（只读、查不到兜底为空、JSON 可序列化）；② 商品词命中走 `modules/mall/search` 统一检索（替换旧「在售前 4 条」） | `cards`（`kind=product / order / refund`） | 命中订单卡即跳过商品卡；未命中返回空列表 |
| 回答（`service_answer`） | 有 `need_human` / `error` → 固定「正在为您转接人工客服，请稍候。」；否则 `generate_service_answer` 走流式或非流式提示词 | `generated_answer, citations, follow_up, need_human, error` | 流式已输出后 LLM 异常：返回空正文 + `need_human=True` + `STREAM_LLM_UNAVAILABLE`，不重复输出；非流式失败给兜底文案 |
| 守卫（`service_guard`） | 正文为空 → `need_human=True`；否则 `classify_with_llm` | `compliance, need_human, risk_level, generated_answer` | 流式命中 `blocked` 时保留已流出正文、置 `need_human=True`；非流式替换为「该问题需要人工核实，我正在为您转接客服。」（SB-04） |
| 转人工判定（`service_handoff_decision`） | `need_human or error or (risk_level in {high,critical} and compliance.blocked)` | `status=handoff_required / succeeded` | 注意括号：`risk_level` 高本身不转人工，必须同时 `blocked` 或已有 `need_human/error` |
| 输出（`service_output`） | 透传 `status` | `status` | 默认 `succeeded` |

### 2.3 流式桥接的真实机制

1. WS 路由收到 `message.send(domain='service')`：无 `session_id` 时先 `create_session`，再发送 `typing`。
2. `request_service_message` 写入用户消息并记录事件；若 `stage ∈ {team, closing}` 直接把消息推给当前坐席并返回 `agent_connected`；若 `stage == transferring` 直接返回 `queued`；否则进入图。
3. `stream_service_graph` 把 `on_delta` 放入 State，调用 `service_graph.astream(state, stream_mode=['custom','values'])`，只保留最后一个 `values` 作为最终结果。
4. `service_answer` 在节点内调用 `get_stream_writer()` 取得 writer；每个上游 token 先 `writer({'delta': delta})`，再 `await on_delta(delta)`，后者由 WS 路由封装为 `message.delta`。
5. 图结束后 `request_service_message` 写 `service_messages`（含 citations/cards）并记录 `bot_answer`；`handoff_required` 时先创建转人工任务，再写一条 bot 消息。
6. WS 路由发送 `ack(status)`；只有 `status == 'succeeded'` 才发送 `message.final`。`handoff_required` 只发 `handoff.updated`，**不转发已落库的转人工提示消息**（SB-04）。

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端
    participant W as WS 路由
    participant S as 客服域服务
    participant G as 客服 8 节点图
    participant L as LLM 网关
    participant D as MySQL 存储

    U->>W: message.send（domain=service）
    W-->>U: typing
    W->>S: request_service_message（携带 on_delta）
    S->>D: 写入用户消息与记忆事件
    S->>G: stream_service_graph（astream custom + values）
    G->>L: stream_chat（SSE）
    loop 每个上游 token
        L-->>G: chunk
        G->>G: writer 写入 delta 并回调 on_delta
        G-->>W: on_delta
        W-->>U: message.delta（content）
    end
    G->>G: guard 合规审查与 handoff_decision
    G->>D: 写入 service_messages
    G-->>S: 最终状态
    S-->>W: 结果
    W-->>U: ack（status）
    alt status == succeeded
        W-->>U: message.final（message + citations + cards）
    else status == handoff_required
        W-->>U: handoff.updated
        Note over U: bot 提示已落库，但未推 message.final，需拉历史才可见
    end
```

---

## 三、客服会话与转人工状态流转

`ServiceSession.stage`（`bot / transferring / team / closing`）与 `status`（`active / closed`）共同描述会话生命周期；`HandoffTask.status` 描述人工任务状态。

```mermaid
stateDiagram-v2
    [*] --> bot: 创建客服会话
    bot --> transferring: 命中升级规则或主动转人工
    transferring --> team: 自动分配或客服接单
    transferring --> bot: 用户取消排队
    transferring --> transferring: 排队超 1800s 任务过期（stage 未回退）
    team --> transferring: 客服拒接或离线回池
    team --> closing: 客服 resolve 或用户 close
    closing --> [*]: status=closed，可提交 CSAT
    note right of team: 管理员交还 AI 可将 stage 改回 bot，但存在容量泄漏（SB-05）
```

| 动作 | 会话变化 | 任务、队列与容量变化 | 已知缺陷 |
| --- | --- | --- | --- |
| 发起转人工 | `bot → transferring`，写 `handoff_at` | 新建 `queued` 任务、`QueueEntry(waiting)`、`HandoffEvent(transfer_req)`；立即 `assign_next`；推送 `handoff.updated` 与 `queue.status` | 同会话已有活跃任务时幂等返回 |
| 自动分配 | `transferring → team`（`auto_accept`） | 互斥锁 + Lua 预占容量；任务 `accepted`、`assigned_at/accepted_at` 写入；分配记录含全部候选分项 | 任务状态已变时提前 `return False`，**已占容量不回滚**（SB-05） |
| 手动接单 | `→ team`，写 `assignee_id` | 任务 `accepted`、`accepted_at`；队列 `assigned` | **不检查任务是否已指派他人，也不增加 Redis 容量**（SB-05） |
| 拒接 | `→ transferring`，清空 `assignee_id` | 任务回 `queued`、清空 `assignee_id`；坐席 `decline_count + 1`；立即重新分配 | **不释放原坐席容量、不重置队列条目状态**（SB-05） |
| 转接 | 更换 `assignee_id` | Lua 预占目标容量、释放原坐席容量；任务保持 `accepted`；写 `transferred` 事件 | 目标必须在线且未满负荷 |
| 客服结束 `resolve` | `status=closed`、`stage=closing`、写 `close_reason` | 任务 `resolved`；释放容量；派发队列；推送 `session.closed` | — |
| 用户关闭 `close` | `status=closed`、`stage=closing` | 若 `assignee_id` 存在则释放容量并派发队列 | **不关闭关联 `HandoffTask`**，任务残留 `accepted` |
| 管理员交还 AI | `stage=bot`、清空 `assignee_id` | 活跃任务 `resolved(returned_to_ai)`、队列 `cancelled`；推送 `handoff.cancelled` | **不释放坐席 Redis 容量**（SB-05） |
| 排队超时 | 不改 `stage` | 任务 `expired`、队列 `timeout`；广播 `queue.timeout` | 会话仍停在 `transferring`，用户侧无自动回机器人 |

---

## 四、设计取舍与失败定位

- **为什么销售走候选而客服直接流式**：销售话术涉及预算、承诺与品牌风险，需要“生成与发送解耦”；客服以事实查询和即时响应为主，牺牲候选审核换取低首字延迟。
- **为什么客服图在意图后并行检索和工具**：两者无数据依赖，并行可将总耗时压缩为 `max(RAG, 商品查询)`；但并行分支只写各自键，避免覆盖。
- **为什么流式不做同节点重试**：已输出 token 后重试会产生重复前缀，因此网关按部分失败处理，由上层转人工。
- **失败定位顺序**：无回复先查 LLM 健康与熔断 → 500 查 RAG 配置（SB-03）→ 无 delta 查 WS 连接与 `stream_mode` → 转人工不分配查在线态与 Redis 容量（SB-05）→ 有回复但历史里多一条提示，查 `handoff_required` 未推 `message.final`（SB-04）。

---

## 五、维护触发

- 增删图节点、修改条件边或并行分支；必须同步 State 键表与失败分支。
- 调整 WS 流式事件顺序，或修复 `handoff_required` 推送、流式合规撤回逻辑。
