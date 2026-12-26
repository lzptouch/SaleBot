# 09 · 人机协同与运营闭环

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：候选审核、分配、工单、CSAT、隐私与 AI 质检摘要
> - 状态：**✅ 已实现**
> - 实现证据：`auto_decision`、`assignment`、`operations`
> - 关键缺口 / 偏差：认领/撤回/复核已落库（G-04），抑制与倒计时已接线（G-05），擦除覆盖三层记忆
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：说明销售候选自动通过与人工审核、客服加权分配与容量管理、工单 SLA、CSAT、公告、报表及隐私导出/擦除的完整闭环，并逐条标注真实分支。
> **事实基准**：2026-12-19 当前代码，按 销售域、分配域、在线池、客服域与运营域的实现单元 逐函数核对。核心缺陷 **SB-01、SB-05、SB-13、SB-14、SB-16**（均已修复）。

---

## 一、销售候选的人机协同闭环

### 1.1 自动通过的 11 项门槛（`low_risk_v1`）

`auto_decision` 用 `all([...])` 同时检查以下条件，任一不满足即保持 `pending` 进入人工审核：

1. `settings.auto_approve` 为真（`CANDIDATE_AUTO_APPROVE_ENABLED`，默认开）。
2. 图输出 `status == 'succeeded'`。
3. `risk_level` 小写等于 `low`。
4. `compliance.blocked` 为假。
5. `compliance.needs_review` 为假。
6. `compliance.findings` 为空列表。
7. `validation_status == 'valid'`。
8. `phase ∈ {ACQUISITION, TRUST_BUILDING, INITIAL_CONVERSION}`。
9. `intent ∉ {complaint, refund, price_commitment, legal, human}`。
10. 候选正文长度在 10～800 字符。
11. 当日该账号 `approval_mode='auto'` 的候选数 `< CANDIDATE_AUTO_APPROVE_DAILY_LIMIT`（默认 30）。

命中后：`status='approved'`、`approval_mode='auto'`、`reviewed_by='system:auto'`、`reviewed_at/auto_approved_at=now`，`qa_sample = daily_count == 0 or random.random() < 0.1`；快照写入 `auto_rule_snapshot`，`auto_rule='low_risk_v1'`。

> **常见误读**：条件不是 10 项；`compliance.findings` 非空也会阻止自动通过，即使没有 `needs_review`。

### 1.2 人工审核的状态与 SQL 行为

| 动作 | 前置校验 | 实际写入 | 关键缺陷 |
| --- | --- | --- | --- |
| 认领 `claim_candidate` | 存在；状态 ∈ `{pending, claimed}`；若已被他人认领且租约未过期 → 409 `CANDIDATE_CLAIMED` | `status=claimed`、`claimed_by`、`claimed_at`、`lease_until=now+600s` | 同人可重复认领并刷新租约 |
| 释放 `release_candidate` | 必须 `claimed_by == 当前审核员`，否则 409 `CANDIDATE_LEASE_LOST` | 回 `pending`，清空认领字段 | — |
| 通过 `approve_candidate` | `can_review` 纯函数：本人持有效租约、未认领，或 `admin` 代审，否则 409 `CANDIDATE_CLAIMED` | 条件更新 `status IN (pending, claimed)` 且认领人为空或本人（管理员豁免），写 `reviewed_by/at`、`approval_mode='human'`；随后 `deliver_candidate` 并更新为 `delivered` | SB-14 已修复（G-04） |
| 驳回 `reject_candidate` | 原因至少 2 字；状态 ∈ `{pending, claimed}` | 条件更新为 `rejected`，写 `reject_reason`、`reviewed_by/at` | — |
| 质检结论 `qa_verdict` | 取值限 `pass / fail`，否则 422；候选须存在 | 落库 `qa_verdict / qa_verdict_by / qa_verdict_at`，写 `audit_log`；`candidate_stats` 返回 `qa_total / qa_pass / qa_pass_rate` | SB-14 已修复（G-04） |
| 撤回 `recall_candidate` | 候选须 `delivered`；已 `recalled` 幂等返回 | 状态置 `recalled` 终态 + 写 `recalled_at/recall_reason`；Mongo `sales_messages` 标 `recalled`；推 `message.recalled`；写审计 | SB-14 已修复（G-04） |

### 1.3 投递与离线补偿

`deliver_candidate(candidate, content, reviewer)`：

1. 按 `{thread_id, candidate_id, type='ai_sent'}` 查 Mongo `sales_messages`；存在则复用，避免重复投递。
2. 不存在则 `append_sales_message` 写入 `ai_sent`，带 `candidate_id / reviewed_by / approval_mode`。
3. `delivery.push_or_store`：
   - 用户在线：`manager.send_account(message.final)`，返回 `delivered=True`；
   - 离线：按 `msg_id` 查 `offline_message`，不存在则插入（内容截断 2000 字），返回 `offline=True`。
4. 记录 `ai_sent` 记忆事件并刷新摘要。

```mermaid
stateDiagram-v2
    [*] --> pending: 候选落库待审
    [*] --> approved: 命中 11 项自动通过
    pending --> claimed: 审核员认领（租约 600s）
    claimed --> pending: 主动释放或租约超时
    pending --> approved: 通过或改稿通过
    claimed --> approved: 通过或改稿通过
    pending --> rejected: 驳回（原因至少 2 字）
    claimed --> rejected: 驳回
    pending --> expired: 超 86400s 未处理
    claimed --> expired: 超 86400s 未处理
    approved --> delivered: 写入 ai_sent 并在线推送或离线暂存
    delivered --> delivered: 管理员撤回（消息标记 recalled，候选状态不变）
```

---

## 二、客服智能分配与容量一致性

### 2.1 候选坐席的计算口径

`assignment.candidates()` 的关键步骤：

1. 读取 `load_strategy()`，得到权重与版本号。
2. 从 Redis `salebot:agents:online:by_load` ZSet 取在线坐席，再从 MySQL `accounts` 取 `primary_role='agent'` 且 `status=1` 的账号；两者交集才进入候选。
3. 对每个坐席，从 MySQL 统计 `service_sessions(assignee_id=坐席, status='active', stage IN ('team','closing'))` 的数量作为 `load`；`load >= max_concurrent` 直接跳过。
4. `_score(load, capacity, idle_seconds, decline_count, strategy)`：
   - `load_score = max(0, 1 - load/capacity)`；
   - `idle_score = min(1, idle_seconds / idle_cap)`；
   - `decline_score = 1 / (1 + max(0, decline_count))`；
   - `base = 0.5*load + 0.3*idle + 0.2*decline`；
   - `jitter = Uniform(0, jitter)`；`score = base + jitter`。
5. 按 `score` 降序返回全部候选明细。

> **双口径**：候选打分里的 `load` 来自 MySQL 活跃会话数；而容量占用的 `current_load` 来自 Redis。两者在正常路径下大致一致，但任一泄漏或漏记都会让打分与实际可用容量分叉。

### 2.2 自动派发的逐步流程

```mermaid
sequenceDiagram
    autonumber
    participant Q as Redis 排队 ZSet
    participant P as 在线池 pool_service
    participant A as 分配 assignment
    participant R as Redis Lua 占容
    participant D as MySQL 事务
    participant W as WS 推送

    P->>Q: ZRANGE salebot:queue:default 0 9
    P->>A: select_agent（按加权分选第一）
    P->>R: Lua 预占 current_load（满负荷返回 -1）
    alt 占容失败
        R-->>P: -1
        P-->>P: 返回 False，停止本轮派发
    else 占容成功
        P->>D: 锁任务并校验状态 ∈ queued/pending/assigned
        alt 状态已变
            D-->>P: return False（容量未回滚，SB-05）
        else 更新成功
            D->>D: 任务 accepted、队列 assigned、会话 team
            P->>Q: ZREM 任务
            P->>W: agent.assigned + handoff.updated
        end
    end
```

`commit_assignment` 的细节：

1. `SET salebot:queue:lock:{task_id} 1 EX 60 NX` 抢互斥锁，失败直接 `False`。
2. `try_occupy_agent_capacity` 用 Lua 检查 `current_load >= max_concurrent`，否则 `HINCRBY +1`；成功后同步 ZSet 分值为 `max_concurrent - current_load`。
3. 在 MySQL 事务中重新读取任务：
   - 若状态不在 `{queued, pending, assigned}`，**直接 `return False`**；此时 `occupied=True`，但只走 `finally` 删锁，不走 `except` 回滚容量 → 容量泄漏（SB-05）。
   - 否则按 `mode` 更新任务为 `assigned`（`confirm_accept`）或 `accepted`（`auto_accept`），写 `assignee_id`、`assigned_at`、`accepted_at`；队列 `assigned`、`assignee_id`、`assign_time`；客服会话 `transferring/team`、`assignee_id`、`assigned_at`；写 `HandoffEvent(assigned)`。
4. `dequeue`、推送坐席与用户。
5. `except` 分支只有在抛异常时才回滚容量；提前 `return` 不触发。

**倒计时确认接单（G-05）**：`HANDOFF_CONFIRM_ACCEPT_ENABLED=true`（默认）时 `assign_next` 传 `mode="confirm_accept"`，截止时间读取 `settings.agent_accept_timeout`（`AGENT_ACCEPT_TIMEOUT_SECONDS`，替代原硬编码 60s）。坐席收到 `agent.assigned`（含 `mode / accept_deadline / intent / risk_level`）后弹出倒计时弹窗（`AssignmentDialog`），超时前端自动 `decline_task`；`accept_task` 校验 `accept_deadline` 过期返回 409 `HANDOFF_ACCEPT_EXPIRED`，scheduler 的 `pool_reclaim` 每 30s 兜底回收。

**取消转人工抑制（G-05）**：`cancel_handoff` 除取消 `queued/pending` 外，也取消 `assigned` 态任务并释放坐席容量，随后写 Redis `salebot:handoff:auto:off:{session_id}`（TTL `HANDOFF_AUTO_SUPPRESS_SECONDS`，默认 86400s）。`create_handoff(automatic=True)` 命中该键时直接跳过并计 `salebot_handoff_auto_total{result="suppressed"}`；用户手动点「转人工」会删除该键并立即入队。

### 2.3 各操作路径的容量一致性

| 操作路径 | 容量处理现状 | 后果 |
| --- | --- | --- |
| 自动分配 | Lua 预占；任务状态已变提前 `return False` 不回滚 | 容量虚高泄漏（SB-05） |
| 客服手动接单 `accept_task` | 只校验状态 ∈ `{queued, assigned, pending}`，**不校验是否已指派他人，也不增加 Redis `current_load`** | 容量漏记、可抢单（SB-05） |
| 客服拒接 `decline_task` | 校验 `assignee_id == 本人`；任务回 `queued`、清空 `assignee_id`、`decline_count+1`；**不释放原坐席容量，也不重置队列条目** | 原坐席容量泄漏，任务可能立即重新选中同一人（SB-05） |
| 转接 `transfer_task` | 校验目标在线且未满；Lua 预占目标容量、释放原坐席容量；任务保持 `accepted` | 基本一致 |
| 客服结束 `resolve_task` | 任务 `resolved`、会话 `closed/closing`；释放容量并 `dispatch_queued` | — |
| 用户关闭 `close_session` | 若 `assignee_id` 存在则释放容量并派发；**不关闭关联 `HandoffTask`** | 任务残留 `accepted` |
| 管理员交还 AI `return_to_ai` | 活跃任务 `resolved(returned_to_ai)`、队列 `cancelled`、会话 `bot`；**不调用 `release_agent_capacity`** | 坐席槽位永久 +1（SB-05） |
| 客服在线保活 | 后端 120s TTL；客服前端从未调用 `/heartbeat` | 接待 2 分钟被踢下线（SB-01） |
| 分配候选过滤 | 只取 `primary_role='agent'` | 多角色账号（如 admin+agent）漏分配 |

### 2.4 在线态与回池

- `set_presence`：校验四态 `online/busy/away/offline`；`offline` 直接 `force_offline`（删 Hash、移出 ZSet）；在线态写 Hash（`presence/current_load/last_heartbeat`）并 `EXPIRE 120s`，`online` 时加入 `by_load` ZSet 并尝试 `dispatch_queued`。
- `heartbeat`：Key 不存在时自动 `set_presence(online)` 重建，再刷新 `last_heartbeat` 与 TTL；返回 `recreated` 标志。
- `sweep_offline_agents`：扫描所有在线 Key，`last_heartbeat` 缺失或早于 `now-120s` 的坐席强制离线；查其名下活跃会话，关联任务 `assigned/accepted` 回 `queued`、队列 `waiting` 并重新入 ZSet，会话回 `transferring`，写 `reclaim` 事件。
- `dispatch_queued`：先取 ZSet 前 10 个；为空时从 MySQL `queue_entries(status=waiting)` 补入；逐个校验任务状态、选人、`commit_assignment`；成功写 `task.extra` 的得分与候选数。

---

## 三、会话 AI 质检摘要（2026-12-24）

客服会话关闭（用户结束 / 客服 resolve / 任务超时）后，由 `modules/service/quality` **异步**生成质检摘要并写入 `service_sessions.summary`（JSON：`summary / emotion / todo / generated_at`）：产出落库前幂等（已有摘要跳过）；LLM 不可用或生成失败时静默跳过（记 WARNING 日志），**不阻断会话关闭主链路**；fire-and-forget 挂在关闭路径上，关闭请求不等待生成完成。管理端会话详情可读摘要。

## 四、工单、CSAT、公告与报表

### 3.1 工单状态机与 SLA

`TICKET_TRANSITIONS` 是唯一状态机定义：

- `open → {assigned, in_progress, cancelled}`
- `assigned → {in_progress, cancelled}`
- `in_progress → {resolved, cancelled}`
- `resolved → {closed, reopened}`
- `closed → {reopened}`
- `reopened → {in_progress, cancelled}`
- `cancelled` 为终态。

`update_ticket` 的逐步行为：

1. 若带 `assignee_id`，写入并将在 `open` 状态自动改为 `assigned`。
2. 若带 `status`，校验目标在 `TICKET_TRANSITIONS[current]`；关闭时必须已有或本次提供 `resolution`；`resolved` 写 `resolved_at`，`closed` 写 `closed_at`。
3. 更新 `priority / resolution / cancel_reason / title / content`。
4. **每次更新都插入一条 `visibility='internal'` 的评论**“状态更新为 X”。
5. 写审计 `ticket.update`。

SLA：`create_ticket` 按优先级写 `sla_due_at = now + SLA_HOURS[priority]`，`critical=2h / urgent=4h / high=8h / normal=24h / low=72h`；`sla_breaches` 只查询 `sla_due_at < now` 且状态不在 `resolved/closed/cancelled` 的工单，**没有定时告警、通知或自动升级**。

### 3.2 CSAT 的写入与绩效断链

`submit_csat(account, domain, ref_id, score, comment)`：

1. 评分必须 1～5，否则 422。
2. 按 `(domain, ref_id)` 查重，存在则 409 `CSAT_DUPLICATE`。
3. 写 `csat_responses`（`account_id`、`score`、`comment`，`agent_id` 默认空）；flush 后写 `csat_summary`（同 `ref_id` 唯一）。
4. 若 `domain='service'`，校验会话归属并回写 `service_sessions.csat_response_id`。
5. **不回写 `agent_id`**，也不写 `agent_session_history`；`agent_session_history` 全仓无写入点。

后果：
- `operations.csat_agent_stats` 按 `agent_id != ''` 分组，恒为空列表；
- `service.performance.avg_csat` 从 `agent_session_history` 取平均，恒为 0；
- `service.performance.accepted` 统计 `AssignmentRecord.operator_id == 当前账号`，而自动分配记录的 `operator_id` 默认空，恒为 0（SB-16）。

### 3.3 公告、报表与审计回放

- 公告：发布写 `system_notice` 并 `manager.broadcast(notice)`；撤回只改状态与 `revoked_at`，不额外广播。用户端首页通过 REST 读取，未订阅 WS `notice`。
- 报表：`dashboard` 实时聚合账号/会话/候选/工单/CSAT；`report_period` 统计当前与上一周期并 upsert `dashboard_snapshot`；`sales_funnel` 用 Mongo 聚合与 MySQL distinct 统计四段漏斗；`report_export` 只导出 dashboard 中的数值字段。
- 审计回放：`replay_traces` 聚合 `memory_events` 按 `ref_id` 分组，`replay_steps` 返回某 `ref_id` 的事件列表；**只读展示，不重新执行业务动作**。

### 3.4 工单流转与 SLA 检查

```mermaid
stateDiagram-v2
    [*] --> open: 用户或管理端创建
    open --> assigned: 分派坐席
    assigned --> in_progress: 开始处理
    in_progress --> resolved: 填写结论
    resolved --> closed: 确认关闭
    resolved --> reopened: 用户异议重开
    reopened --> in_progress: 继续处理
    note right of in_progress: sla_due_at 按优先级 2h~72h，违约仅查询不告警
```

---

## 五、隐私导出与擦除

### 4.1 导出

`privacy_export(account_id)` 汇总：

- 账号与客户资料（`reveal_contact=True`，含明文联系方式）；
- `service_sessions` 与 `service_messages`；
- `sales_candidates` 与 Mongo `sales_messages(thread_id=customer:{id})`；
- `ticket`、`offline_message`；
- `memory_events` 最多 500 条、`memory_facts` 最多 100 条。

### 4.2 擦除的精确范围

`privacy_erase(account_id, confirm_token, actor)`：

1. 确认串必须等于 `ERASE:{account_id}`，否则 409 `PRIVACY_CONFIRM_REQUIRED`。
2. 匿名化 `accounts`：`email=None`、`phone=None`、`display_name='已擦除用户'`、`username='erased_{id后8位}'`、`status=0`。
3. 匿名化 `customer_profiles`：`nickname='已擦除'`、`tags=[]`、`remark=''`。
4. 删除 MySQL：`service_messages`（按该账号会话 id 子查询）、`service_sessions`、`sales_candidates`、`ticket_comment`（按工单子查询）、`ticket`、`csat_responses`、`offline_message`。
5. 删除 Mongo：`sales_messages`（该 thread）、`conversations`、`memory_events`、`memory_summaries`、`message_feedback`；并经 `erase_account_memory` 清理 `unified_facts`、`events`、事件向量索引与 `memory_facts`（G-03），计数写入审计 `privacy.erase`。

**未覆盖范围**：`order / order_item`、`cart_item`、`notes`、`agent_session_history`、`llm_usage`、`compliance_reviews`、`eval_results`、`client_errors`、`web_vitals`；本地上传图片文件也不删除。

---

## 六、管理端 Dashboard 实时连接缺陷（SB-13）

管理端运营总览页直接 `new WebSocket(".../ws")`，**漏传 `?app=admin`**。后端 `ws_account` 先按 `app` 取 Cookie 名，未传时读取 `salebot_sid`；管理员只持有 `salebot_sid_admin`，因此 `account_id` 为空，握手以 `4001` 关闭，页面实时事件状态始终断开。

---

## 七、维护触发

- 调整自动通过规则、修复审核认领校验或质检结论落库。
- 统一客服容量增减路径（接单、拒接、转接、关闭、交还 AI、提前返回），为客服前端补心跳与 WS，或修复 Dashboard WS 参数。
- 扩大隐私擦除范围、补充工单 SLA 超时告警，或回写 CSAT 到坐席绩效。
