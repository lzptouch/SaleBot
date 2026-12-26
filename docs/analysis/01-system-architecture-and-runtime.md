# 01 · 系统架构与运行时

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：单进程架构、启停、中间件与调度器
> - 状态：**✅ 已实现**
> - 实现证据：`lifespan`、`trace_middleware`、`scheduler`
> - 关键缺口 / 偏差：关闭阶段未显式释放 Mongo/Redis 客户端；无全局 HTTP 限流（仅遥测端点有 IP 限流）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：说明 SaleBot 单进程 FastAPI 应用的进程拓扑、启动与关闭的每一步、中间件真实执行顺序、共享连接池与后台调度器。
> **事实基准**：2026-12-13 当前代码，按 应用入口、数据库、Mongo 客户端、WS 路由、调度器与在线池 逐函数核对。规模数字见 [00-总览与事实基线](./00-overview-and-baseline.md)。

---

## 一、进程拓扑与组合根

SaleBot 后端只有一个 ASGI 入口（`app.main:app`），由 `uvicorn` 监听 `0.0.0.0:8100`（`APP_PORT`）。进程内同时承载四类工作：

1. **REST 接入**：14 个路由模块 + `GET /api/v1/meta`，共 290 个 HTTP 操作。
2. **WebSocket 接入**：`/ws` 统一通道，按 `app` 参数或一次性 `ticket` 区分身份。
3. **静态资源托管**：`/uploads` 挂载本地上传目录，模块导入时即 `mkdir(parents=True, exist_ok=True)`。
4. **后台定时补偿**：`SCHEDULER_ENABLED=true`（默认）时启动单协程 `salebot-scheduler`，每 30 秒串行执行 6 个步骤。

```mermaid
flowchart TB
    subgraph PROC["单 Python 进程 / 单 asyncio 事件循环"]
        direction TB
        MW["Trace 中间件（最外层）→ CORS"]
        subgraph ROUTERS["7 个 APIRouter"]
            R1["auth / user / agent"]
            R2["reviewer / admin / system"]
            R3["ws /ws"]
        end
        subgraph DOMAINS["领域与编排层"]
            SALES["销售域 + 7 节点图"]
            SERV["客服域 + 8 节点图"]
            SCH["调度器 salebot-scheduler"]
        end
        subgraph SINGLETONS["进程内共享单例"]
            ENG["SQLAlchemy AsyncEngine"]
            MGO["Motor MongoClient"]
            RDS["redis.asyncio 客户端"]
            GW["LLMGateway（httpx + 信号量）"]
            RAG["ExternalRagClient（httpx）"]
            WSM["WS ConnectionManager"]
            REG["自研指标 Registry"]
        end
        MW --> ROUTERS --> DOMAINS --> SINGLETONS
    end
    EXT1[("MySQL 13307")]
    EXT2[("MongoDB 17018")]
    EXT3[("Redis 16380")]
    EXT4["外部 LLM / Vision / Kquery"]
    ENG --> EXT1
    MGO --> EXT2
    RDS --> EXT3
    GW --> EXT4
    RAG --> EXT4
```

**原理与取舍**：单进程组合根避免了分布式事务和跨进程 WS 广播的复杂度，适合开发演示与中小规模单实例部署；代价是所有端口共享同一个事件循环、同一个 MySQL 连接池和同一个 LLM 信号量，任何同步阻塞或上游慢调用都会影响全站。

**中间件真实顺序**：`app.add_middleware(CORSMiddleware)` 先注册，`@app.middleware("http")` 的 Trace 中间件后注册；Starlette 每次 `add_middleware` 都插入 `user_middleware` 列表头部，构建时再逆序包裹，因此 **Trace 在最外层、CORS 在内层**。请求路径是 `Trace → CORS → 路由`，而不是 CORS 先于 Trace。

---

## 二、启动的逐步生命周期

`lifespan` 在接收首个请求前严格串行执行 10 步。注意：**Mongo 相关索引没有 `try/except`，Mongo 不可用时启动会直接失败**，并非“视可达性跳过”。

| 顺序 | 步骤 | 实现单元 | 具体动作 | 失败是否致命 |
| --- | --- | --- | --- | --- |
| 1 | MySQL 建表兜底 | `engine.begin()` → `Base.metadata.create_all` | 仅非生产环境执行；只创建缺失表，不修改已有表结构，不更新 `alembic_version` | **致命** |
| 2 | 销售 Mongo 索引 | `sales.ensure_mongo_indexes` | `conversations.thread_id` 唯一、`conversations(account_id, updated_at)`、`sales_messages(thread_id, created_at)`、`sales_messages.msg_id` 唯一 | **致命**（无异常捕获） |
| 3 | 记忆索引 | `memory.ensure_indexes` | 旧集合建 `memory_events(ref_id/account_id, created_at)`、`memory_facts(account_id, key)` 唯一、`memory_summaries(ref_id, domain)` 唯一；`FactStore.ensure_indexes` 内部有 try；再建 `events(thread_id, timestamp)` | **致命**（`events` 建索引无捕获） |
| 4 | 话术样本索引 | `ensure_persona_speech_indexes` | 人设话术样本集合索引 | **致命** |
| 5 | 保留策略索引 | `ensure_retention_ttl_indexes` | 事件流 365 天、前端遥测 90 天的 TTL 索引 | **致命** |
| 6 | 基础种子数据 | `seed_base` | 幂等写入 4 个内置角色与 `ROLE_PERMISSIONS` 权限点；写入 6 个配置键（候选自动通过三件套、客服自动转人工、分配策略、环境）；写入 3 个人设（主顾问/服务专员/陪伴顾问）；写入 1 个 CSAT 模板与 4 篇默认帮助文章 | **致命**（依赖 MySQL） |
| 7 | 图像域自检 | `image_startup_check` | 校验视觉能力开关与模型可用性 | 否（内部降级） |
| 8 | 注册后台任务 | `register_default_jobs` | 注册 12 个补偿任务（幂等：已注册则跳过） | 否 |
| 9 | 注册隐私擦除处理器 | `register_default_purge_handlers` | 注册 5 个域的擦除处理器（客服 / 销售 / 图像 / 记忆 / 商城） | 否 |
| 10 | 后台调度器 | `scheduler.start(stop)` | 创建 `asyncio.create_task(loop(stop), name="salebot-scheduler")`，任务在后台立即开始首轮 `run_once()` | 否（仅建协程） |

> **启动探针盲区**：Redis 在启动阶段不被检查；即使 Redis 未启动，进程也能开始监听，直到登录、会话读取或 `/health/ready` 时才暴露故障。Mongo 则相反，索引步骤会让启动直接失败。

---

## 三、关闭顺序与真实收尾边界

收到退出信号后，`finally` 块按以下顺序执行：

1. `stop.set()` 通知调度器停止。
2. `await task` 等待调度器当前轮次完成；`run_once()` 内部对 12 个任务分别 `try/except`，单步异常只记 warning，但整轮没有硬超时，慢查询会拖长关闭时间。
3. `deferred.drain(settings.image.shutdown_drain_sec)` 等待响应后延迟任务收尾（默认 5 秒）。
4. `close_gateway()` 关闭 LLM 网关共享 `httpx.AsyncClient`，并把全局实例置空。
5. `close_rag_client()` 关闭外部 RAG 共享 `httpx.AsyncClient`。
6. `engine.dispose()` 释放 MySQL 连接池。

**已知缺口**：
- `mongo_client.close()` 与 `redis_client.aclose()` **均未调用**；Motor 与 redis 客户端依赖进程退出时事件循环销毁兜底。
- `FactStore` 与 `EventStore` 的进程级实例没有关闭钩子。
- `WS ConnectionManager` 没有主动广播 1001 关闭帧，也不等待在途流式生成；在途的 `ainvoke` / `astream` 会随进程退出中断，图中没有 checkpointer，无法断点续跑。

---

## 四、HTTP 请求执行栈与异常路径

请求执行顺序为：`trace_middleware`（最外层）→ `CORSMiddleware` → 路由依赖（认证/RBAC/参数校验）→ 业务处理 → 响应序列化。

1. **Trace 中间件**：读取或生成 `x-trace-id`（`trc_<16hex>`），写入 `trace_id_var` 上下文变量，并记录开始时间。
2. **CORS**：`allow_origins` 来自 `CORS_ORIGINS`（默认四端 5273~5276），`allow_credentials=True`，方法与请求头全放开。
3. **认证与鉴权**（路由依赖内）：解析 `X-Client-App` 选择 Cookie 名，校验 Redis 会话、CSRF Token 和 `ROLE_PERMISSIONS`；WS 走独立握手逻辑。
4. **响应返回**：Trace 中间件在 `call_next` 返回后读取 `request.scope["route"].path`（取路由模板而非原始 URL，降低指标标签基数），记录 `salebot_http_requests_total` 与 `salebot_http_request_duration_seconds`，写入 `X-Trace-Id` 与 `X-Response-Time-Ms`。
5. **统一异常处理**：`DomainError` 按业务状态码返回；Starlette `HTTPException` 映射 401/403/其他；`RequestValidationError` 返回 422；未捕获异常由最外层 `Exception` 处理器记录日志并返回 500。

```mermaid
sequenceDiagram
    autonumber
    participant C as 前端客户端
    participant T as Trace 中间件
    participant M as CORS 中间件
    participant A as 认证与 RBAC 依赖
    participant H as 路由处理器
    participant E as 全局异常处理器

    C->>T: HTTP 请求（X-Client-App + Cookie）
    T->>T: 生成 trace_id 并计时
    T->>M: 进入 CORS
    M->>A: 校验会话与权限
    alt 鉴权或校验失败
        A->>E: 抛出 DomainError / HTTPException
        E-->>C: 统一错误信封（含 code 与 trace_id）
    else 业务处理
        A->>H: 进入业务逻辑
        alt 正常返回
            H-->>M: ok(data) 信封
            M-->>T: 响应回到最外层
            T->>T: 记录 HTTP 指标并写响应头
            T-->>C: 200 响应
        else 未捕获异常
            H->>E: 异常冒泡至 ServerErrorMiddleware
            E-->>C: 500 INTERNAL_ERROR
            Note over T: call_next 抛异常，Trace 中间件后续指标与响应头不执行
        end
    end
```

> **缺陷（SB-07 相关）**：`trace_middleware` 没有对 `call_next` 包 `try/except`；未捕获异常直接穿透到最外层 `Exception` 处理器，导致该次请求不产生 HTTP 指标、也没有 `X-Trace-Id` / `X-Response-Time-Ms` 响应头，排障时无法用 trace 关联。

---

## 五、共享连接池与后台调度器

### 5.1 连接池与超时配置

| 资源 | 配置 | 边界 |
| --- | --- | --- |
| MySQL（aiomysql） | `pool_size=10`，`max_overflow=20`，`pool_pre_ping=True` | 单进程最多 30 连接；未设 `pool_recycle` 与连接获取超时 |
| MongoDB（Motor） | `serverSelectionTimeoutMS=3000`，其余默认 | 驱动默认最大连接数 100；关闭未显式释放 |
| Redis | `decode_responses=True`，无密码、无 socket 超时 | 会话、在线态、队列、锁、MFA 恢复码共用同一客户端 |
| LLM 网关 | `httpx.AsyncClient(timeout=60, connect=5, pool=10)`，`max_connections=100`，`max_keepalive=50` | 并发由每 Provider 信号量（默认 20）与 RPM 滑动窗口约束 |
| 外部 RAG | `httpx.AsyncClient(timeout=10, connect=3, pool=10)`，连接上限 `2 × RAG_MAX_CONCURRENCY` | 默认并发 16；上传单独 120s 超时 |

### 5.2 十二任务后台调度器（逐步骤）

`SCHEDULER_INTERVAL_SECONDS` 默认 30 秒（`max(5, interval)` 下限）。`run_once()` 按固定顺序串行执行，单步异常只记 warning 并写入该步结果：

| 步骤 | 函数 | 具体查询与写入 | 广播与边界 |
| --- | --- | --- | --- |
| 1 `handoff` | `scan_handoff_timeouts` | `SELECT * FROM handoff_tasks WHERE status='queued'`（无 LIMIT）；`created_at` 早于 `now - HANDOFF_TIMEOUT_SECONDS` 的任务置 `expired`，对应 `queue_entries` 置 `timeout` 并写 `timeout_at` | 向 `agent` 角色广播 `queue.timeout`；**不改 `service_sessions.stage`**，会话仍停在 `transferring` |
| 2 `pool_sweep` | `pool_service.sweep_offline_agents` | `SCAN salebot:agents:online:*`（跳过 `:by_load`），`last_heartbeat` 缺失或早于 `now - 120s` 的坐席 `force_offline`；查其名下 `service_sessions(status=active)`，把关联 `assigned/accepted` 任务置 `queued`、`queue_entries` 置 `waiting` 并重新 `ZADD`；会话置 `transferring` 且清空 `assignee_id`；写 `handoff_events(reclaim)` | 每个坐席独立 `try/except`，一个失败不影响其他 |
| 3 `pool_reclaim` | `pool_service.reclaim_expired_accept` | 回收超过 `AGENT_ACCEPT_TIMEOUT_SECONDS` 仍未确认的接单确认，把任务退回排队并释放预占容量 | 写 `handoff_events(reclaim)` |
| 4 `pool_reconcile` | `pool_service.reconcile_capacity` | 以 MySQL 任务状态为准校正 Redis 在线容量计数，修复漂移 | 幂等条件更新 |
| 5 `pool_dispatch` | `pool_service.dispatch_queued` | `ZRANGE salebot:queue:default 0 9`；为空时从 MySQL 取最近 10 条 `queue_entries(status=waiting)` 补入 ZSet；逐个任务校验 `queued/pending`，调用 `assignment.select_agent` 与 `commit_assignment`；成功后把候选数与得分写入 `handoff_tasks.metadata` | 无可用坐席立即 `break`；`commit_assignment` 失败也 `break`；任务保留在队列 |
| 6 `sales_delivery` | `sales.reconcile_undelivered_candidates` | 扫描未成功投递的候选，按 `delivery_attempts` 与 `next_retry_at` 重试投递 | 失败累计 `salebot_sales_delivery_failures_total` |
| 7 `sla` | `help_center.scan_sla` | 按 SLA 策略扫描首次响应超期与工单 SLA 违约，写违约时间并告警 | 广播 `sla.alert`；累加 `salebot_sla_breaches_total` |
| 8 `candidate` | `expire_candidates` | `SELECT * FROM sales_candidates WHERE status IN ('pending','claimed')`；`claimed` 且 `lease_until < now` → `pending` 并清空 `claimed_by/claimed_at/lease_until`；`created_at` 超 `CANDIDATE_TTL_SECONDS` → `expired` | 有过期时向 `reviewer` 角色广播 `candidate.expired` |
| 9 `offline` | `expire_offline` | `SELECT * FROM offline_message WHERE status='pending'`；`created_at` 早于 `now - OFFLINE_MESSAGE_TTL_SECONDS`（7 天）→ `expired` | 只改状态，不物理删除 |
| 10 `replay` | `delivery.replay_pending` | 取 `manager.online_account_ids()`；对每个在线账号查最多 200 条 `pending` 离线消息，逐条 `send_account(message.final)`，成功置 `delivered` 并写 `delivered_at` | 推送帧带 `offline_id`；离线消息 `msg_id` 唯一，重复补投不会重复落库 |
| 11 `mall_order_expire` | `mall.expire_unpaid_orders` | 扫描超 `PAY_EXPIRE_MINUTES`（30 分钟）未支付的订单，置 `cancelled` 并回补库存 | 返回过期订单数与回补库存数 |
| 12 `hot_product_daily` | `mall_hot.daily_hot_products` | 按日计算热销榜并推送到用户消息中心 | 同日幂等（Redis 键 `hot:product:{date}`，TTL 7 天）；`force` 可强制重推 |

```mermaid
flowchart LR
    T["每 30s 触发 run_once"] --> S1["1. 排队超时扫描"]
    S1 --> S2["2-5. 坐席回收 / 容量对账 / 队列派发"]
    S2 --> S3["6-7. 候选投递重试 / SLA 扫描"]
    S3 --> S4["8-10. 候选过期 / 离线过期 / 消息补投"]
    S4 --> S5["11-12. 订单超时 / 热销榜推送"]
    S5 --> W["等待 30s 或 stop 信号"]
    W --> T
    S1 -.->|异常仅记日志| S2
    S3 -.->|异常仅记日志| S4
```

**原理与取舍**：把补偿任务收敛到单个常驻循环，避免了 Celery/Redis Queue 等额外中间件依赖；但多步都有全表扫描（`handoff_tasks`、`sales_candidates`、`offline_message` 均未加 `LIMIT` 或时间范围索引过滤），数据量大时会拖慢事件循环与数据库，且多副本部署时各副本会重复执行扫描，仅靠条件更新和 Redis 锁做部分幂等保护。

---

## 六、维护触发

- 新增中间件、启动初始化步骤或关闭钩子；调整中间件顺序会改变 CORS 预检与 Trace 指标行为。
- 调整连接池参数、调度器周期或增删补偿步骤。
- 修复 Trace 中间件异常路径、为 Mongo/Redis 补充关闭逻辑，或为调度器加分布式选主。
