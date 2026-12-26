# 销售编排与阶段机面试 50 题

> **覆盖范围**：销售 7 节点 LangGraph、候选生成与自动通过、人工审核投递、六阶段状态机、单一迁移表与守卫链、管理员强制跳转。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知缺陷分开描述，不使用源码路径与行号。

---

## 0. 速查卡片

| 环节 | 实现单元 | 关键契约 |
|---|---|---|
| 编排 | `build_sales_graph` | 7 节点、2 处条件边、无 checkpointer |
| 候选 | `sales_candidates` | `request_message_id` 唯一、租约 600s |
| 投递 | `deliver_candidate` | Mongo `ai_sent` + WS / 离线表 |
| 阶段 | `SalesPhase` + 守卫链 | 六阶段、BFS 单步、管理员 `force` |

```mermaid
flowchart LR
    U["用户消息"] --> G["销售 7 节点图"]
    G --> C[("销售候选表")]
    C -->|低风险自动通过| D["投递"]
    C -->|高风险/失败| R["人工审核队列"]
    R -->|改稿通过| D
    G --> P["六阶段评估与历史记录"]
```

---

## 一、销售 7 节点图（Q1–Q15）

### Q1. 一条销售消息从进来到投递经历哪些步骤？
WS 或 REST 入口 → 按 `request_message_id` 幂等去重 → 写入用户消息并组装历史与记忆 → 执行 7 节点图 → 回写阶段与事实 → 候选落库并判定自动通过 → 自动投递或推送 `review.new` 给审核员。

### Q2. 销售图有哪 7 个节点？
`user_message_handler_node → intent_analysis_node → strategy_analysis_node → (rag_query_node) → answer_generation_node → role_validation_node → output_generation_node`。

### Q3. 销售图有哪些条件分支？
① 意图节点出错时直接跳输出收口节点；② 策略节点后，若意图属于问候、投诉、退款、转人工则跳过 RAG 检索，直接生成回答。

### Q4. 为什么问候和投诉要跳过 RAG？
问候不需要外部知识；投诉/退款应优先共情、澄清事实并走升级策略，避免检索出无关产品条款激化矛盾，同时节省检索延迟。

### Q5. 销售回答生成节点的输出格式是什么？
通过 `sales_actor.yaml`（`temperature=0.3`，JSON mode）输出 `generated_answer`、`citations`、`follow_up` 与 `risk_level`；空回答会抛格式错误。

### Q6. 销售第 6 节点做了角色契约校验吗？
没有。`role_validation_node` 当前只调用本地规则引擎 `compliance.classify`，移植的角色输出契约（`RoleValidationReport` 等）未接入运行时。

### Q7. 销售图的 State 包含哪些核心字段？
输入侧有 `text, account_id, thread_id, memory_context, history`；中间态有意图、情绪、异议、策略、人设、阶段；输出态有 `generated_answer, status, risk_level, compliance, citations, cards`。

### Q8. 销售图使用 checkpointer 吗？
不使用。每次请求都从 Mongo 和 MySQL 重新加载历史、阶段与记忆，全量 `ainvoke`；进程中途崩溃不会从节点级快照恢复。

### Q9. 上游 LLM 全部不可用时销售会怎么回复？
不会用本地模板编造答案。图输出 `failed`，候选正文替换为固定提示语「AI 服务暂时不可用，该消息已进入人工审核队列，请人工跟进。」，`risk_level="high"` 且不会自动投递。

### Q10. 销售图检索失败会降级为空证据吗？
不会。`sales_retrieve` 未捕获外部 RAG 异常，未配置 RAG 或上游超时会直接导致请求返回 500（SB-03）。

### Q11. 销售线程如何标识？
每个客户对应一个 Mongo `conversations` 文档，`thread_id` 为 `customer:{account_id}`，并保存当前阶段与 `phase_history`。

### Q12. 销售上下文注入了多少历史与记忆？
入站节点读取最近 8 条 Mongo `sales_messages`；记忆门面读取旧事实表前 6 条 + Milvus 语义召回前 2 条。

### Q13. 销售的人设是如何确定的？
策略节点 LLM 输出 `persona_id`；系统预置主顾问（`PRIMARY_ADVISOR`）、服务专员（`SERVICE_ASSOCIATE`）、陪伴顾问（`PEER_ADVOCATE`）三种人设及提示词画像。

### Q14. 阶段 YAML 模式会随人设切换吗？
当前不会。`stage_patterns` 固定读取主顾问（`PRIMARY_ADVISOR`）目录下的 6 份阶段 YAML，存在人设与模式不匹配的偏差。

### Q15. 销售域和客服域的意图分析为什么隔离？
两者意图枚举、风险规则和提示词不同；单测专门验证双域意图隔离，避免客服政策咨询与销售转化意图互相串扰。

---

## 二、候选审核与投递（Q16–Q25）

### Q16. 销售候选自动通过需要满足哪些条件？
需同时满足：开关开启、图状态 `succeeded`、低风险、无合规 findings、校验有效、处于前 3 阶段、非投诉/退款/价格承诺/法律/转人工意图、长度 10~800 字、当日自动通过数未超上限（默认 30）。

### Q17. 自动通过的话术还会被抽检吗？
会。按 `CANDIDATE_AUTO_APPROVE_QA_SAMPLE_RATE=0.1` 抽样进入质检队列，且每个账号当日首条自动消息必抽。

### Q18. 质检抽样的判定结果会落库吗？
不会。`qa_verdict` 当前只写审计日志并返回结果，未在候选表或独立表中持久化（SB-14）。

### Q19. 审核员认领候选的租约是多久？
默认 600 秒（`CANDIDATE_LEASE_SECONDS`），超时未处理由调度器自动释放回 `pending`；候选整体超过 86400 秒未处理则置 `expired`。

### Q20. 审核员能通过别人已认领的候选吗？
代码上能。`approve_candidate` 只校验候选状态为 `pending/claimed` 和权限点，未校验 `claimed_by` 是否为当前审核员（SB-14）。

### Q21. 改稿通过会如何保存内容？
候选表分别保存 `content`（AI 原文）、`edited_content`（人工修改稿）与 `final_content`（最终投递内容），`approval_mode` 记为 `human`。

### Q22. 驳回候选有什么校验？
驳回原因至少 2 个字符，状态从 `pending/claimed` 原子更新为 `rejected`，不会进入投递流程。

### Q23. 投递过程如何保证幂等？
先按 `msg_id` 写 Mongo `sales_messages(type="ai_sent")`，离线消息表也有 `msg_id` 唯一约束；候选 `request_message_id` 唯一保证同一用户请求只生成一次。

### Q24. 管理员撤回已投递候选会发生什么？
将 Mongo 对应消息标记 `recalled=True` 并推送 WS `message.recalled`，但 `sales_candidates.status` 仍保持 `delivered`（SB-14）。

### Q25. 为什么销售不用图内 `interrupt` 做人工审核？
候选需要跨会话列表查询、风险筛选、认领租约、抽样质检与统计分析，关系型候选表比图快照更适合运营后台。

---

## 三、六阶段状态机（Q26–Q40）

### Q26. 销售六阶段分别是什么？
`ACQUISITION`（获客）→ `TRUST_BUILDING`（信任建立）→ `INITIAL_CONVERSION`（初步转化）→ `VALUE_EXPANSION`（价值扩展）→ `HIGH_STAKES`（高风险）→ `RETENTION`（留存）。

### Q27. 阶段信息存储在哪里？
Mongo `conversations.phase` 存当前阶段，`phase_history` 数组记录每次迁移的 `{from, to, target, reason, source, actor_id, at}`。

### Q28. 意图如何映射到目标阶段？
续费 → `RETENTION`；投诉/退款/转人工/法律 → `HIGH_STAKES`；价格 → `INITIAL_CONVERSION`；获客期的问候/通用 → `TRUST_BUILDING`。

### Q29. 为什么用 BFS 做阶段推进？
防止 LLM 一轮对话从获客直接跳到成交。对目标阶段在 `ALLOWED` 图上求最短路径，只推进第一步，保证循序渐进。

### Q30. 当前代码存在几套迁移边定义？
两套：销售域的 `ALLOWED`（供 BFS）与守卫组件的 `VALID_TRANSITIONS`（供进入校验）。两者边集不一致，例如从高风险回退到转化/扩展在 BFS 中合法但会被守卫拒绝（SB-02）。

### Q31. 为什么自动推进到第 3、4、5 阶段几乎都会被拦截？
因为策略节点调用 `evaluate_transition` 时未传 `completed_actions` 与 `user_profile`，守卫要求的成交准备、首次成交、重大承诺等信号恒为空，导致守卫回退原阶段（SB-02）。

### Q32. 获客退出守卫要求什么？
要求完成市场定位（`us_market_positioned`）且询问过投资经验，或客户画像中已有经验；默认主顾问在空上下文下恒被拦截。

### Q33. 进入初步转化需要什么意图？
守卫要求 `ready_to_activate` 或 `purchase`，或 `execution_readiness=True`；但 SaleBot 的意图枚举并不产生前两个值，因此该路径恒被拦截。

### Q34. 防停滞机制（连续 3 轮强制推进）生效了吗？
没有。因为连续停留计数器 `consecutive_phase_count` 未接入，反停滞逻辑从未触发。

### Q35. 管理员如何强制跳转阶段？
调用 `POST /api/v1/admin/sales/threads/{id}/phase` 并设 `force=true`，可跳过边集与进入条件直接设置目标阶段；非强制模式仍受守卫限制。

### Q36. 管理员跳转阶段会产生哪些副作用？
更新 `conversations.phase` 并追加历史、向 `sales_messages` 插入 `subtype="phase.jump"` 系统消息、推送 WS `phase.changed`、记录记忆事件与审计日志。

### Q37. 为什么明确投诉可以进入高风险阶段？
守卫对明确投诉意图有专门放行规则（`complaint` 等可触发进入 `HIGH_STAKES`），以确保客户不满时切换为谨慎安抚策略。

### Q38. 单测为什么没发现阶段守卫问题？
现有单测只测了 `phase.next_phase` 的 BFS 结果，没有传入完整守卫上下文测试 `evaluate_transition`，属于测试盲区。

### Q39. 阶段计划模型（如转化计划、扩展计划）接线了吗？
没有。`phase_registry` 中的计划模型与里程碑提取函数均未接入主链路，当前阶段主要影响策略提示与阶段 YAML 模式注入。

### Q40. 如果要修复阶段机，第一步做什么？
统一 `ALLOWED` 与 `VALID_TRANSITIONS` 为单一事实源，并把记忆事实中的关键动作信号接入 `evaluate_transition`，同时补充端到端守卫单测。

---

## 四、设计取舍与排障（Q41–Q50）

### Q41. 销售策略节点在图中起什么作用？
承上启下：把意图分析转成具体沟通策略、人设选择和阶段目标，并决定是否需要检索外部知识。

### Q42. 为什么销售生成使用 JSON 输出而客服流式使用纯文本？
销售需要结构化提取回答、引用、追问与风险字段以便候选审核；客服追求首字延迟，采用纯文本流式 + `[n]` 引用标注。

### Q43. 销售候选的合规状态有哪些？
`pass / review / block` 映射到候选状态；命中 `block`（S1 收益承诺、S2 敏感凭证、S3 私下交易）直接置 `rejected`，`review` 则禁止自动通过。

### Q44. 销售图失败后为什么会写一条固定提示语到候选表？
为了在审核工作台保留上下文和明确的失败原因（`compliance.llm_error`），让审核员能直接人工接管，而不是留下空白记录。

### Q45. 管理端代发销售消息与用户自动投递有什么区别？
管理端代发直接写入销售消息流并推送，绕过候选自动通过门槛，适用于人工接管场景。

### Q46. 排查“销售阶段一直不变”应按什么顺序？
先查 LLM 策略节点是否成功 → 查当前意图映射的目标阶段 → 查守卫是否因缺少对应里程碑（如 `execution_readiness`）而拦截（SB-02 已修复，里程碑与客户画像已接入）→ 查边集是否与 `VALID_TRANSITIONS` 一致。

### Q47. 排查“审核通过后用户没收到”应查什么？
查投递是否写入 Mongo `ai_sent` → 用户 WS 是否在线（离线看 `offline_message`）→ 是否被管理员撤回（`message.recalled`）。

### Q48. 销售候选的 SLA 配置生效了吗？
没有。该配置项原本定义后全仓 0 引用，属于未接线配置，已在本次清理中从配置类与 `.env.example` 一并移除。

### Q49. 管理端配置中心修改自动通过开关为什么无效？
因为 `seed_base` 写入数据库的 `candidate.auto_approve_enabled` 仅用于展示，业务代码实际只读环境变量 `settings.auto_approve`。

### Q50. 如何评价当前销售编排的成熟度？
主链路（图生成、候选审核、幂等投递、阶段历史）已完整可运行；但阶段守卫上下文缺失、检索异常未兜底和部分审核边界仍需补齐，才能支撑复杂多阶段自动转化。
