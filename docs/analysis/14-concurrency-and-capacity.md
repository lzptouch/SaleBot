# 14 · 并发与容量

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：单事件循环、连接池、舱壁与容量模型
> - 状态：**📄 索引与基线**
> - 实现证据：连接池配置、LLM/RAG/Vision 信号量、Lua 占容
> - 关键缺口 / 偏差：容量推导属模型而非实测压测；无真实压测报告
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐步建立单进程事件循环、数据库连接池、LLM/RAG/视觉舱壁、WS 连接与客服容量的一致性模型，并给出容量推导口径。
> **事实基准**：2026-12-13 当前代码静态配置与调用路径。**本篇为容量模型推导，非实测压测报告。**

---

## 一、单进程资源瓶颈模型

```mermaid
flowchart TB
    subgraph LOOP["单 asyncio 事件循环"]
        HTTP["HTTP 协程"]
        WS["WS 长连接协程"]
        SCH["30s 调度器协程"]
        LLM["LLM 网关 Semaphore=20"]
        RAG["RAG Semaphore=16"]
        VIS["Vision Bulkhead=4"]
    end
    DB[("MySQL 连接池：10 + 20 = 30")]
    MDB[("MongoDB 默认池：100")]
    RDS[("Redis：无显式上限")]
    HTTP --> DB
    WS --> DB
    SCH --> DB
    LLM --> EXT1["上游 LLM API"]
    RAG --> EXT2["外部 Kquery"]
    VIS --> EXT3["云端视觉模型"]
    WS --> MDB
    WS --> RDS
```

**核心结论**：

1. 290 个 HTTP 操作、1 个 WS 通道、12 任务调度器共享同一个事件循环与同一个 MySQL 连接池（最多 30 连接），不能按路由数或端口数线性放大。
2. LLM 网关并发上限为 **20/Provider**，第 21 个请求开始排队；排队时间超过 `spec.timeout`（默认 60s）抛 `LLMRateLimited`，不触发熔断。
3. RAG 并发 16、视觉并发 4，分别独立；图片理解不会占用文本 LLM 槽位，但会占用内存与独立 HTTP 连接。
4. MongoDB 与 Redis 没有应用层连接上限；Redis 是会话、在线态、队列、锁、MFA 恢复码的共同热点。

---

## 二、关键资源上限与等待行为

| 资源 | 上限 / 配置 | 等待与超限 | 风险点 |
| --- | --- | --- | --- |
| MySQL 连接 | `pool_size=10` + `max_overflow=20` | 获取连接排队，无显式获取超时 | 调度器全表扫描与慢查询会拖垮全部请求 |
| LLM 并发 | 每 Provider `LLM_MAX_CONCURRENCY=20`（可被 `max_concurrency` 覆盖） | `wait_for(sem.acquire(), timeout=spec.timeout)` 超时抛 `LLMRateLimited` | 先扣 RPM 再抢信号量，超时不退令牌 |
| LLM RPM | `LLM_RPM=0`（默认不限），60s 滑动窗口 | 窗口满则计算等待；等待超过 deadline 抛限流 | 半开探测遇限流泄漏 `_probing`（SB-09） |
| RAG 并发 | `RAG_MAX_CONCURRENCY=16` | 信号量等待受 10s 总 deadline 约束 | 上游慢查询会占满 16 个槽位 |
| Vision 并发 | `VISION_MAX_CONCURRENCY=4`，排队 10s | 超时快速拒绝 503 | 路由先读全文件入内存，10MB × 并发存在内存峰值 |
| 客服容量 | 每坐席 `max_concurrent`（默认 3） | 无可用坐席时任务留在 ZSet | 手动接单/拒接/交还 AI 不增减容量（SB-05） |
| WS 连接 | 进程内存字典，无最大连接数 | 同账号多连接并存 | 无全局连接数限流或慢消费者断开 |
| 调度器 | 单协程，每 30s | 12 任务串行，无单步超时 | 全表扫描会拖长周期并占用连接 |

### 2.1 多级并发闸排队路径

```mermaid
flowchart LR
    REQ["进入对话请求"] --> DBQ["竞争 MySQL 连接池（≤30）"]
    DBQ --> R{"路由到外部能力"}
    R -->|文本生成| LQ["LLM RPM + 信号量（≤20）"]
    R -->|知识检索| RQ["RAG 信号量（≤16）"]
    R -->|图片理解| VQ["Vision 舱壁（≤4）"]
    LQ -->|超时| E1["LLMRateLimited"]
    VQ -->|超时| E2["503 VISION_UNAVAILABLE"]
    LQ -->|成功| OUT["流式或同步返回"]
    RQ -->|成功| OUT
    VQ -->|成功| OUT
```

---

## 三、客服容量的逐路径分析（SB-05）

### 3.1 正常路径：自动分配

1. `dispatch_queued` 从 ZSet 取前 10 个任务；为空时从 MySQL 补入。
2. `assignment.select_agent` 从 MySQL 计算 `load`（活跃会话数），从 Redis 取在线态；按加权分选第一。
3. `commit_assignment`：
   - `SET queue:lock:{task_id} NX EX 60`；
   - Lua 检查 `current_load < max_concurrent`，成功则 `HINCRBY +1` 并更新 ZSet 分值；
   - MySQL 校验任务状态 ∈ `{queued, pending, assigned}`，更新 `accepted`、队列 `assigned`、会话 `team`；
   - `ZREM`、推送 `agent.assigned` 与 `handoff.updated`。
4. 正常路径下容量与真实会话数一致。

### 3.2 泄漏路径 1：任务状态提前变更

`commit_assignment` 在 Lua 占容成功后，如果 MySQL 里任务状态已不是 `queued/pending/assigned`，会**直接 `return False`**。此时：

- `finally` 只删除互斥锁；
- `except` 没有执行，`release_agent_capacity` 不会调用；
- Redis `current_load` 永久 +1，但 MySQL 没有对应会话。

### 3.3 泄漏路径 2：手动接单

`accept_task`：

- 只校验任务状态 ∈ `{queued, assigned, pending}`；
- 不校验 `assignee_id` 是否已是他人；
- 不调用 `try_occupy_agent_capacity`，也不写 `current_load`；
- 会话改为 `team`、`assignee_id=当前账号`。

因此手动接单的会话不占 Redis 容量，坐席可被继续分配，形成超卖。

### 3.4 泄漏路径 3：拒接

`decline_task`：

- 校验 `assignee_id == 本人`；
- 任务回 `queued`、清空 `assignee_id`、`decline_count+1`；
- 不释放原坐席容量；
- 不更新 `queue_entries` 状态（仍可能是 `assigned`）。

调度器随后可能再次选中同一坐席，而该坐席容量仍停留在旧值。

### 3.5 泄漏路径 4：交还 AI

`return_to_ai`：

- 活跃任务置 `resolved(returned_to_ai)`、队列 `cancelled`、会话 `bot`、清空 `assignee_id`；
- 不调用 `release_agent_capacity`；
- 不向原坐席推送通知。

坐席槽位永久 +1。

### 3.6 其他不一致

- `close_session` 若 `assignee_id` 存在会释放容量，但**不关闭关联 `HandoffTask`**，任务残留 `accepted`。
- `resolve_task` 正常释放容量并派发队列。
- 分配候选只取 `primary_role='agent'`，多角色账号漏分配。
- 客服前端未调用 `/heartbeat`，120s 后 `sweep_offline_agents` 强制离线并回池（SB-01）。

```mermaid
stateDiagram-v2
    [*] --> available: 坐席上线（presence=online）
    available --> occupied: Lua 原子预占 current_load +1
    occupied --> available: resolve 或管理员转接释放 -1
    occupied --> leaked: 提前返回 / 手动接单 / 拒接 / 交还 AI
    available --> offline: 120s 无心跳（前端未接心跳）
    offline --> available: 重新上线或调用心跳
    note right of leaked: 容量计数与真实会话数脱节（SB-05）
```

---

## 四、背压与流式缓冲

- **WS 下行**：`ConnectionManager.send` 直接 `await ws.send_json(payload)`，没有单连接有界队列、发送超时或慢消费者断开策略；慢客户端会拖累 `asyncio.gather`。
- **LLM 流式背压**：`stream_chat` 逐 chunk 读取 SSE 并 `await on_delta`，上游产生速度受客户端发送速度自然反压；若客户端很慢，读取循环也会变慢。
- **部分失败保护**：已输出 token 后上游断流，立即抛 `retryable=False` 并计 `stream_partial_failures`，不切换 Provider，避免重复前缀。
- **调度器背压**：`run_once` 串行执行 12 个任务，多个步骤为全表扫描；当数据量增长时，单轮耗时可能超过 30s，导致下一轮立即开始，形成持续占用。

---

## 五、容量估算方法（示例模型）

以单实例支撑客服并发会话为例，需同时校核四个约束（数字仅演示推导，不是实测）：

1. **LLM 约束**：单次客服回答平均生成 8 秒、LLM 并发 20 → 理论生成吞吐约 \(20 / 8 = 2.5\) 次/秒。
2. **数据库约束**：单轮对话 4 次读写、每次占用连接 10ms → 30 连接池理论可支撑约 \(30 / 0.01 / 4 = 750\) 次对话/秒；但调度器慢查询会显著抬高平均占用时间。
3. **坐席约束**：平均接待 15 分钟、单坐席并发 3～5 → 单坐席每小时约 12～20 次转人工；10 名在线坐席需保证峰值排队不超过 1800s 超时窗口。
4. **调度与记忆约束**：每 30 秒全表扫描候选/离线消息，数据量超过万级后应改为按时间索引分页；记忆语义召回同步索引事件，会额外占用 Milvus 与 Embedding 配额。

---

## 六、并发参数总表

| 参数 | 默认值 | 作用域 | 超限行为 |
| --- | ---: | --- | --- |
| `pool_size + max_overflow` | 10 + 20 | MySQL | 排队等待，无获取超时 |
| `LLM_MAX_CONCURRENCY` | 20 | 每 Provider | 排队超 `spec.timeout` 抛限流 |
| `LLM_RPM` | 0 | 每 Provider | 0 不限；>0 时 60s 滑动窗口 |
| `LLM_CIRCUIT_FAILURE_THRESHOLD` | 3 | 每 Provider | 连续失败跳闸 30s |
| `LLM_RETRIES` | 1 | 单节点 | 指数退避 0.5s→2s |
| `RAG_MAX_CONCURRENCY` | 16 | 全局 | 信号量等待受 10s deadline |
| `RAG_MAX_RETRIES` | 2 | 单请求 | 429/5xx/网络错误退避 |
| `VISION_MAX_CONCURRENCY` | 4 | 全局 | 排队 10s 后 503 |
| `AGENT_ONLINE_TTL` | 120s | 每坐席 | 无心跳强制离线回池 |
| `SCHEDULER_INTERVAL_SECONDS` | 30s | 进程 | 单轮串行，无单步超时 |
| `max_concurrent` | 3 | 每坐席 | 达到上限不再分配 |

## 七、维护触发

- 调整连接池大小、LLM/RAG/Vision 并发参数或引入多副本部署。
- 完成真实压测后，用实测 P95/P99 延迟替换本篇估算模型。
