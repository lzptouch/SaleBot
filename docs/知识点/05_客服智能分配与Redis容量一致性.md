# 客服智能分配与 Redis 容量一致性

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：加权打分、Lua 占容、在线回收
> - 状态：**✅ 已实现**
> - 实现证据：`select_agent`、`commit_assignment`、`sweep_offline_agents`
> - 关键缺口 / 偏差：双心跳、超时回收与对账已接线（F-01/F-02）；支持倒计时确认接单（G-05）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解客服排队分配算法、Redis 原子占容与分布式在线态设计，以及 SaleBot 的实践与缺口。

---

## 一、通用原理

### 1.1 多目标坐席打分

好的分配策略需要平衡三个目标：
- **负载均衡（load）**：当前接待越少，得分越高。
- **空闲优先（idle）**：闲置越久，优先派单避免“忙者更忙”。
- **拒接惩罚（decline）**：近期拒接次数越多，优先级适度降低。

加入少量随机抖动（jitter）可避免同分坐席被反复同时选中。

### 1.2 原子占容与在线租约

- **原子占容**：检查剩余容量与扣减必须原子执行（Redis Lua 脚本），防止并发超卖。
- **在线租约**：坐席在线状态写入带 TTL 的 Key，客户端定时心跳续期；超时未续期则判定离线并回收其名下的排队/进行中会话。

```mermaid
flowchart LR
    Q["排队队列 ZSet"] --> D["分配调度器"]
    D --> S["加权打分 select_agent"]
    S --> L["Lua 原子占容"]
    L -->|成功| C["更新 MySQL 任务与推送"]
    L -->|容量不足| W["保留队列等待下轮"]
    H["坐席心跳"] --> T["续期在线 Hash TTL=120s"]
    T -.->|超时| O["强制离线并回池"]
```

---

## 二、SaleBot 打分公式与分步派发

### 2.1 打分公式

\[
\text{score} = 0.5\left(1 - \frac{\text{load}}{\text{max}}\right) + 0.3\min\left(1, \frac{\text{idle}}{600}\right) + 0.2\frac{1}{1 + \text{declines}} + \text{Uniform}(0, 0.05)
\]

权重可在管理端在线调整，带乐观锁版本控制；每次分配将各坐席分项写入 `assignment_records` 便于复盘。

### 2.2 派发与离线回收时序

```mermaid
sequenceDiagram
    autonumber
    participant SCH as 调度器
    participant P as 在线池服务
    participant R as Redis
    participant M as MySQL

    SCH->>P: dispatch_queued（每轮 10 个）
    P->>R: 取队列任务并加互斥锁
    P->>R: 读取在线坐席并计算加权分
    P->>R: Lua 预占坐席 current_load
    P->>M: 更新任务为 accepted 并出队
    P-->>SCH: 推送 agent.assigned
    Note over SCH,R: 另一路每 30s 扫描在线 Key，超 120s 无心跳则回池
```

```mermaid
stateDiagram-v2
    [*] --> offline
    offline --> online: 设置 presence 并启动心跳
    online --> assigned: 原子占容成功
    assigned --> online: 会话结束释放容量
    online --> offline: 120s 未心跳被扫描回收
    assigned --> offline: 离线回池重新排队
```

---

## 三、为什么容量计数容易失真（SB-05 已修复）

在“Redis 管容量、MySQL 管事实”的双写架构中，任何一条旁路漏掉同步都会导致计数漂移。SaleBot 早期存在四类漂移，现已全部收敛：
1. **预占后提前返回**：MySQL 更新前发现任务状态已变，`return False` 但未回滚 Lua 已加的容量 → 现在异常路径统一 `release_agent_capacity`，且释放恰好一次。
2. **手动接单绕过占容**：客服直接接单不检查也不增加 Redis 容量 → 现已统一走 `commit_assignment`，同样先占容再落库。
3. **交还 AI 不释放**：管理员将人工会话退回机器人时未释放坐席容量 → 现已补齐释放路径。
4. **前端未接心跳（SB-01）**：客服前端既未接 WS 也未定时调用心跳接口 → 现已接双心跳（20 秒 HTTP 心跳 + 25 秒 WS ping）。

此外，调度器新增了 `reclaim_expired_accept`（回收超时未确认的接单并释放容量）与 `reconcile_capacity`（以 MySQL 任务状态为准校正 Redis 容量漂移）两个补偿任务。

---

## 本项目代码级步骤

1. `assignment.candidates()` 取 Redis 在线 ZSet 与 MySQL `primary_role='agent'` 的交集，`load` 来自 MySQL 活跃会话数，`capacity` 来自账号 `max_concurrent`。
2. `_score()` 计算 `load_score = 1-load/capacity`、`idle_score = min(1, idle/idle_cap)`、`decline_score = 1/(1+decline)`，加权后加 `Uniform(0, jitter)`。
3. `select_agent()` 取分数最高者，并把当前时间写入 `agent:last_assign:{id}`，供下一次空闲分使用。
4. `commit_assignment()` 先抢 `queue:lock:{task_id}`，再用 Lua 原子检查并 `HINCRBY current_load`，然后才更新 MySQL 任务、队列与会话。
5. MySQL 中任务状态已变时抛 `HANDOFF_ALREADY_ACCEPTED`，`except` 分支按 `occupied` 标记释放已占容量，`finally` 只删锁；容量释放恰好一次。
6. `accept_task()` 走统一的 `commit_assignment`（占容 + 落库 + 出队 + 事件推送）；`decline_task()` 释放容量并重置队列条目；`return_to_ai()` 释放容量。
7. `sweep_offline_agents()` 每 30 秒扫描在线 Key，120 秒无心跳即强制离线，名下活跃会话回池；客服前端已接双心跳，正常接待不会被误回收。

---

## 四、设计取舍

| 方案 | 优点 | 缺点 |
| --- | --- | --- |
| 内存轮询分配 | 实现最简单 | 多实例不共享，无法感知真实负载 |
| Redis ZSet + Lua（本项目） | 全局有序、原子占容 | 需严格保证所有状态变更路径同步容量 |
| 数据库行锁占容 | 强一致 | 高并发下热点行竞争激烈 |

---

## 五、检查清单

- [ ] 接单、拒接、转接、关闭、交还 AI 是否全部覆盖容量增减？
- [ ] 坐席前端是否实现了 30~60s 周期心跳？
- [ ] 多角色账号（如同时是客服和管理员）是否会被分配过滤漏掉？
- [ ] 拒接后是否会被同一坐席立即再次选中？
