# 会话与客服流程面试 50 题

> **覆盖范围**：统一 WS 接入、客服 8 节点图、流式输出、转人工、加权分配、接/拒/转/关、离线补偿与 CSAT。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知缺陷分开描述，不把设计目标当作已实现事实。
> **阅读约定**：只用模块、组件和稳定契约名指代实现，不使用源码路径与行号。

---

## 0. 速查卡片

| 环节 | 实现单元 | 关键契约 |
|---|---|---|
| 接入 | `/ws` + 连接管理器 | `ready`、`message.send`、`message.delta/final` |
| 编排 | 客服 8 节点图 | 意图后并行 `retrieve` 与 `tool` |
| 转人工 | 客服域 + 在线池 | `queued → accepted → resolved` |
| 分配 | 分配域 + Redis Lua | `load 0.5 / idle 0.3 / decline 0.2` |
| 补偿 | 30s 调度器 | 1800s 排队超时、120s 坐席离线 |

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端
    participant W as WS 路由
    participant G as 客服 8 节点图
    participant P as 在线池与分配
    participant A as 客服工作台

    U->>W: message.send（domain=service）
    W-->>U: typing → message.delta* → ack
    alt 普通问答
        W-->>U: message.final（含引用与商品卡片）
    else 命中升级规则
        W-->>U: handoff.updated
        G->>P: 创建排队任务并加权分配
        P-->>A: agent.assigned
    end
```

---

## 一、WS 接入与协议（Q1–Q10）

### Q1. 一条用户客服消息端到端经过哪些环节？
用户端通过 `/ws?app=user` 发送 `message.send(domain="service")`；服务端校验会话、推送 `typing`，若无 `session_id` 则自动建会话；随后调用客服 8 节点图，通过 `on_delta` 回调逐 token 下发 `message.delta`；图结束后写入 `service_messages`，下发 `ack`；若状态为 `succeeded` 再下发带引用和卡片的 `message.final`。

**原理**：流式增量与最终落库分离，兼顾首字延迟与最终一致性。

### Q2. `/ws` 握手如何做鉴权？
优先读取查询参数中的 60s 一次性 `ticket`（读取即删），否则按 `app` 参数读取对应的四端 Cookie 会话；若会话处于 `restricted=true`（未完成强制 MFA），直接以 `4001` 关闭连接。

**取舍**：一次性票据避免长期 Token 出现在代理访问日志中。

### Q3. WS 统一信封包含哪些字段？
出站事件统一为 `{v: 1, id: "evt_<ms_ts>", type, domain, ts, data, ref?}`。已知偏差是管理员手动改派时构造的 `agent.assigned` 缺少 `v/id/ts` 字段。

### Q4. 客户端可以发送哪些上行事件？
共 15 种：`ping`、`subscribe`、`message.send`、`message.resume`、`handoff.request`、`handoff.cancel`、`session.close`、`feedback.submit`，以及客服侧的 `agent.message / accept / decline / transfer / close` 和审核侧的 `review.claim`。

### Q5. `subscribe` 事件会做服务端订阅过滤吗？
不会。当前实现仅返回 `ready.session` 回执，连接管理器按账号和角色做广播，没有按 `subscribe` 维护会话级过滤表。

**边界**：多会话高频消息场景下，客户端会收到同账号其他会话的事件，需按 `ref` 自行过滤。

### Q6. 为什么前端共享 WS 客户端没有心跳也能收到消息？
因为 TCP 有数据时连接保持活跃；但中间代理空闲断连或半开连接无法被及时发现。后端支持 `ping/pong`，而前端 `SaleBotSocket` 当前未实现定时 `ping` 和重连后的 `message.resume` 补拉。

### Q7. `message.resume` 的作用是什么？
客户端携带 `ref.session_id` 拉取该会话的全量历史消息，服务端以 `message.final(data.messages)` 返回，用于页面初始化或手动刷新补偿。

### Q8. 客服流式输出中途 LLM 断流会怎样？
网关一旦已产出 token（`produced=True`），不会再切换 Provider 或同节点重试，而是抛出不可重试的部分失败错误并累计 `salebot_llm_stream_partial_failures_total`，避免客户端收到重复回答前缀。

### Q9. 客服转人工提示为什么没有实时出现在聊天窗口？
当图输出 `handoff_required` 时，WS 路由只发送 `ack` 和 `handoff.updated`，**没有发送 `message.final`**（SB-04）；转人工提示语虽已落库，但前端需重新拉取历史才能看到。

### Q10. 如果 AI 流式回答中途命中合规拦截，用户会看到违规内容吗？
会。客服图在 `answer` 节点已把 token 流式推给用户，之后的 `guard` 节点命中 `blocked` 仅修改状态，不会撤回已推送的文本（SB-04）。改进方向是按句缓冲审查或拦截后发送撤回帧。

---

## 二、客服 8 节点编排（Q11–Q20）

### Q11. 客服图为什么设计为 8 个节点？
依次是 `inbound → intent → (retrieve ∥ tool) → answer → guard → handoff_decision → output`。意图识别后检索与商品查询无依赖，并行扇出可将耗时压缩为两者最大值。

### Q12. 客服意图识别如何区分“政策咨询”和“必须转人工”？
采用 LLM 意图 + 确定性规则 `service_requires_human`：命中投诉、举报、315、赔偿、盗刷、重复扣款、退款不到账等强升级词，或意图为 `human` 时直接转人工；包含退货/换货/质保等政策词且为疑问句式时不转人工。

### Q13. LLM 不可用时客服还能回答吗？
不能。代码中没有本地伪内容生成器；意图识别失败会置 `status=failed, need_human=True`，直接走转人工流程，避免编造答案。

### Q14. 商品卡片来自向量库还是关系库？
来自 MySQL `product` 表。`tool` 节点按商品、库存、订单、价格等关键词匹配，取前 4 个上架商品生成 `{kind: "product", id, title, price, stock}`，保证价格库存强一致。

### Q15. 客服会话有接入记忆系统吗？
没有。`request_service_message` 构造图状态时未带 `memory_context`，客服意图节点固定传空字符串，客服链路目前无法感知客户历史偏好。

### Q16. 客服会话有哪些状态字段？
`ServiceSession.stage` 表示业务阶段（`bot / transferring / team / closing`），`status` 表示生命周期（`active / closed`）；消息按 `(session_id, seq)` 唯一排序。

### Q17. 客服会话关闭时关联任务一定会关闭吗？
不一定。客服调用 `resolve_task` 会把任务置 `resolved`；但用户直接调用 `close_session` 只更新会话状态并释放坐席容量，**不会关闭关联的 `HandoffTask`**，任务会残留 `accepted` 状态。

### Q18. 排队超时后会话会回到机器人吗？
不会。调度器将超 1800s 的 `queued` 任务置 `expired` 并广播 `queue.timeout`，但不修改 `ServiceSession.stage`，会话仍停留在 `transferring`。

### Q19. 用户取消排队后会发生什么？
`cancel_handoff` 将活跃任务和队列条目置 `cancelled`，会话 `stage` 改回 `bot` 并清空 `assignee_id`，后续消息重新由 AI 接待。

### Q20. 客服回答中的 `[n]` 引用是怎么生成的？
流式提示词要求模型按检索 chunks 顺序用 `[n]` 标注引用，图节点在流结束后解析标注并回填对应的 chunk 元数据到 `citations` 字段。

---

## 三、转人工与智能分配（Q21–Q35）

### Q21. 转人工任务的活跃状态如何去重？
MySQL `handoff_tasks` 使用持久化计算列 `active_key` 建立唯一索引，保证同一会话同时只有一条活跃任务；重复发起转人工会幂等返回已有任务。

### Q22. 分配打分公式是什么？
\[
\text{score} = 0.5(1 - \text{load}/\text{max}) + 0.3\min(1, \text{idle}/600) + 0.2/(1+\text{decline\_count}) + \text{Uniform}(0, 0.05)
\]
每次分配将各候选分项快照写入 `assignment_records`。

### Q23. 分配策略支持在线调整吗？
支持。策略存储在 `system_config(assignment.strategy)`，管理端通过 `PUT /assignments/strategy` 带版本号乐观锁更新；权重单项钳制在 `[0,1]`，权重和 ≤0 报 422。

### Q24. 为什么多角色账号可能接不到分配任务？
因为候选筛选条件是 `primary_role == "agent"`，如果某账号主角色是 `admin` 但兼任客服，会被过滤掉。

### Q25. Redis Lua 在分配中解决了什么问题？
把“检查坐席剩余容量并执行 `current_load + 1`”合并为原子操作，防止多个调度并发把同一坐席分配到超过 `max_concurrent` 的会话。

### Q26. 自动分配后数据库更新失败会回滚容量吗？
分情况：抛异常时会回滚；但若发现任务状态已变更而提前 `return False`，已预占的 Redis `current_load` **不会回滚**，造成容量泄漏（SB-05）。

### Q27. 客服手动接单会自动增加 Redis 负载吗？
不会。`accept_task` 既不检查该任务是否已指派给他人，也不增加 Redis `current_load`，存在超卖与负载失真（SB-05）。

### Q28. 客服拒接后会发生什么？
校验必须是当前负责人后，坐席 `decline_count + 1`，任务重新置 `queued` 并触发分配；但当前实现未释放原坐席 Redis 容量，也未重置队列条目状态。

### Q29. 管理员把会话“交还 AI”有什么隐患？
`return_to_ai` 将任务标记 `resolved(returned_to_ai)` 并把会话改回 `bot`，但**没有释放坐席的 Redis 容量**，坐席并发槽位会永久 +1 泄漏（SB-05）。

### Q30. 客服在线状态如何维持？
后端在 Redis 写入 `salebot:agents:online:{agent_id}`（TTL 120s），调度器每 30s 扫描超时未心跳的坐席并强制离线回池。

### Q31. 为什么客服前端接待 2 分钟后会被踢下线？
因为客服前端**从未调用 `/api/v1/agent/heartbeat`**（SB-01），上线 120s 后租约到期被调度器回收，名下活跃会话被重新入池。

### Q32. 客服离线后正在进行的会话怎么处理？
`pool_sweep` 将离线坐席名下 `active` 会话重新放回 Redis 排队 ZSet，并写入 `HandoffEvent(reclaim)`。

### Q33. 坐席转接任务会校验目标状态吗？
会校验目标为在线客服，并通过 Lua 预占目标坐席容量、释放原坐席容量，任务保持 `accepted` 并记录 `transferred` 事件。

### Q34. 没有可用客服时用户会一直排队吗？
任务会留在 Redis ZSet 中，由调度器每 30s 尝试派发；超过 `HANDOFF_TIMEOUT_SECONDS`（默认 1800s）后标记过期并广播 `queue.timeout`。

### Q35. 离线消息如何保证不丢？
投递时用户不在线则写入 MySQL `offline_message`（`msg_id` 唯一，7 天 TTL）；WS 建连和每 30s 调度器都会对在线账号重推 `pending` 消息并标记 `delivered`。

---

## 四、工单、CSAT 与运营（Q36–Q45）

### Q36. 工单状态机有哪些状态？
`open → assigned → in_progress → resolved → closed`，支持重新打开（`reopened`）；评论区分公开（`public`）与内部（`internal`）。

### Q37. 工单 SLA 是如何定义的？
按优先级设置解决时限：`critical=2h, urgent=4h, high=8h, normal=24h, low=72h`。当前 `/tickets/sla-breaches` 只做查询，没有超时自动告警任务。

### Q38. CSAT 如何防止重复评价？
以 `(domain, ref_id)` 建唯一约束，重复提交返回 409 `CSAT_DUPLICATE`，评分限制在 1~5 分。

### Q39. 为什么管理端看板里坐席平均 CSAT 是 0？
因为 `submit_csat` 不回写 `CsatResponse.agent_id`，也不更新 `agent_session_history`（该表全仓无写入点），会话历史维度仍取不到值；绩效的接入量与平均 CSAT 已改按 `HandoffTask.assignee_id` 与 `CsatResponse.agent_id` 统计（SB-16 已修复）。

### Q40. 坐席共享笔记的可见性怎么控制？
`notes` 表记录 `domain, ref_id, author_id, visibility`，客服与管理员可按会话添加和查看内部协同笔记。

### Q41. 公告如何实时下发？
管理端发布公告后通过 WS 向全员广播 `notice` 事件；但用户端目前未订阅该事件，需刷新首页才能看到。

### Q42. 审计日志记录了哪些内容？
`audit_log` 记录 `actor_id, action, before_data, after_data, ip, user_agent, trace_id`；但部分调用方未传 `trace_id`，IP 和 UA 字段尚未填充。

### Q43. 管理端的“审计回放”会重新执行历史操作吗？
不会。`replay/traces` 实际读取 Mongo `memory_events` 聚合成步骤时间线，用于只读复盘，不会重放业务动作。

### Q44. 内部队列死信重放接口可用吗？
当前是空桩实现，`POST /internal/queues/{queue_name}/dlq/replay` 恒返回 `replayed: 0`（SB-14），因为系统未接入独立消息队列中间件。

### Q45. 调度器单步失败会导致整个补偿循环停止吗？
不会。`run_once()` 对 6 个步骤分别 `try/except`，单步异常只记 warning 日志并继续执行后续步骤。

---

## 五、排障与边界（Q46–Q50）

### Q46. 用户反馈客服对话直接报 500，优先查什么？
优先查外部 RAG 是否未配置或不可达。因为客服检索节点未捕获 `ExternalRagConfigError`，会冒泡为 500（SB-03）。

### Q47. 客服没有收到新任务推送，可能有哪些原因？
① 客服端未接 WS，只能手动刷新；② 坐席超 120s 未心跳被强制离线；③ 名下容量计数因手动接单/交还 AI 泄漏而显示已满；④ 主角色不是 `agent` 被过滤。

### Q48. 如何区分会话阶段和任务状态？
`ServiceSession.stage` 面向用户接待流程，`HandoffTask.status` 面向人工任务流转；当前两者在排队超时、用户直接关单等路径上存在不同步。

### Q49. 为什么客服域不采用候选人工审核模式？
客服以事实问答和即时响应为主，采用流式输出降低首字延迟；通过强升级规则、政策咨询白名单和事后合规守卫控制风险。

### Q50. 如果让你修复客服容量一致性，你会怎么设计？
将所有容量变更收敛到在线池服务：接单、拒接、转接、关闭、交还 AI 全部走同一个带补偿的 Lua/事务函数，并用定时对账任务按 MySQL 活跃会话数校准 Redis `current_load`。
