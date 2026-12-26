# 人机协同候选审核与投递幂等

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：自动通过、认领、投递与离线补偿
> - 状态：**✅ 已实现**
> - 实现证据：`auto_decision`、`can_review`、`deliver_candidate`、`scheduler`
> - 关键缺口 / 偏差：认领人/租约校验、撤回终态、复核落库已完成（G-04）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解“AI 生成与人工发送解耦”的人机协同模式，以及 SaleBot 候选审核与可靠投递的设计。

---

## 一、通用原理

### 1.1 生成与投递解耦

在金融、销售等高风险场景中，LLM 直接触达客户可能产生合规或品牌风险。采用 Candidate（候选）模式：
1. AI 只生成候选草稿并落库。
2. 按风险等级决定自动放行或进入人工队列。
3. 人工可认领、改稿、驳回或释放。
4. 投递层独立处理在线推送与离线暂存。

```mermaid
flowchart LR
    G["AI 生成草稿"] --> C[("候选存储")]
    C --> R{"风险与规则评估"}
    R -->|低风险| A["自动通过"]
    R -->|高风险/中风险| M["人工审核队列"]
    M -->|改稿通过| D["统一投递层"]
    A --> D
    D -->|在线| W["WebSocket 实时推送"]
    D -->|离线| O[("离线消息表")]
```

### 1.2 认领租约（Lease）

人工队列中，如果审核员认领后离开，任务不能永久锁死。通过设置 `lease_until`（如 10 分钟），超时未处理自动回退到待认领状态。

### 1.3 幂等投递

网络重试或用户重发不能产生两条 AI 回复。使用客户端请求 ID（`request_message_id`）作为唯一键，配合数据库唯一约束实现“同键只生成一次”。

---

## 二、SaleBot 分步流程

### 2.1 自动通过十项门槛

候选只有在 `succeeded`、低风险、无合规命中、校验有效、前 3 阶段、非敏感意图、长度 10~800、当日限额内等全部满足时才自动通过（详见 [analysis 09 篇](../analysis/09-human-ai-collaboration.md)）。自动通过的候选按 10% 抽样质检，每账号当日首条必抽。

### 2.2 审核与投递时序

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户
    participant S as 销售域
    participant R as 审核员
    participant D as 投递服务
    participant DB as MySQL 与 MongoDB

    U->>S: 发送消息（request_message_id）
    S->>DB: 唯一键去重并写入候选
    alt 需人工审核
        S-->>R: WS review.new
        R->>S: 认领候选（租约 600s）
        R->>S: 改稿通过 approve(edited_content)
    end
    S->>D: deliver_candidate
    D->>DB: 写 Mongo ai_sent 消息
    alt 用户在线
        D-->>U: WS message.final
    else 用户离线
        D->>DB: 写 offline_message（msg_id 唯一）
    end
```

### 2.3 超时与补偿状态机

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> claimed: 认领并设租约
    claimed --> pending: 主动释放或租约超时
    claimed --> delivered: 审核通过并投递
    pending --> delivered: 自动通过并投递
    pending --> rejected: 人工驳回
    claimed --> rejected: 人工驳回
    pending --> expired: 超 24h TTL
    claimed --> expired: 超 24h TTL
```

---

## 本项目代码级步骤

1. `send_sales_message()` 先按 `request_message_id` 查 `sales_candidates`，命中直接返回 `idempotent=True`，不重复调用图。
2. 图执行后，失败候选正文替换为固定提示语并标 `risk_level=high`；合规 `blocked` 直接置 `rejected`。
3. `auto_decision()` 同时检查 11 项条件；命中后写 `approved / auto / system:auto`，并按“当日首条必抽 + 10% 随机”设置 `qa_sample`。
4. 自动通过立即 `deliver_candidate()`：按 `(thread_id, candidate_id, type=ai_sent)` 查重，写 Mongo 消息，在线推 `message.final`，离线写 `offline_message`。
5. 人工认领写 `claimed_by / claimed_at / lease_until=now+600s`；释放要求 `claimed_by` 是本人，否则 409。
6. `approve_candidate()` 只校验状态，不校验认领人；条件更新为 `approved` 后投递并置 `delivered`。
7. `reject_candidate()` 要求原因至少 2 字；`recall_candidate()` 只把 Mongo 消息标 `recalled`，候选状态仍是 `delivered`。

---

## 三、设计取舍

| 决策 | 理由 | 边界 |
| --- | --- | --- |
| 用 MySQL 候选表而非图内 interrupt | 候选需要跨会话检索、统计与抽样，关系表更合适 | 审核状态与图执行解耦 |
| 上游 LLM 故障落库占位文案转人工 | 避免编造金融答案，同时保留用户上下文 | 占位文案不是 AI 真实回答 |
| 离线消息 7 天 TTL | 防止离线表无限膨胀 | 超期消息仅标记 expired，不物理删除 |
| 撤回仅标记消息 recalled | 保留审计痕迹 | 候选状态仍为 delivered，口径需统一 |

---

## 四、已知边界（SB-14 已修复 / G-04）

1. 审核通过经 `can_review` 校验认领人与租约（管理员可代审），非认领人或租约过期返回 409 `CANDIDATE_CLAIMED`。
2. 质检抽样结论落库 `qa_verdict / qa_verdict_by / qa_verdict_at`，并在 `candidate_stats` 统计通过率。
3. 调度器每 30 秒全量扫描待处理候选，数据量大时需分页优化。

---

## 五、检查清单

- [ ] 重复点击发送是否会产生重复候选？
- [ ] 认领租约超时后，原认领人提交审核是否会收到明确错误？
- [ ] 离线消息补投是否具备 `msg_id` 去重？
- [ ] 驳回原因是否满足最小长度并写入审计？
