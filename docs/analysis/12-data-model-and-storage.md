# 12 · 数据模型与存储

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：54 张 MySQL 业务表、17 个 Mongo 集合与 Redis
> - 状态：**🟡 部分实现**
> - 实现证据：`Base.metadata`、Motor 调用、Redis Key
> - 关键缺口 / 偏差：全仓 0 外键；Alembic 共 13 个 revision 单头线性（商城评价/收藏秒杀/积分售后等 2026-12-24 批次），后续改表仍需显式 revision
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐表登记 54 张 MySQL ORM 表的关键字段、唯一约束与应用层关联，登记 17 个 MongoDB 集合与 Redis Key 模式，并说明 Alembic 迁移风险。
> **事实基准**：2026-12-19 当前代码，按 ORM 模型、Mongo 客户端、安全模块、在线池与 Alembic 迁移文件的实现单元 核对。规模数字见 [00-总览与事实基线](./00-overview-and-baseline.md)。

---

## 一、多存储职责分工

```mermaid
flowchart LR
    subgraph MYSQL["MySQL 8（事实源，48 表）"]
        M1["账号/RBAC/配置/审计"]
        M2["销售候选/客服会话/转人工/分配"]
        M3["工单/CSAT/公告/离线消息"]
        M4["商品/订单/购物车/笔记/报表快照"]
    end
    subgraph MONGO["MongoDB 7（文档与事件，17 集合）"]
        D1["销售线程/销售消息"]
        D2["记忆事件/事实/摘要"]
        D3["LLM 用量/合规/评测/反馈/遥测"]
    end
    subgraph REDIS["Redis 7（热态与队列）"]
        R1["登录会话/WS 票据/MFA 恢复码"]
        R2["坐席在线态/排队 ZSet/互斥锁"]
        R3["记忆事件 Stream"]
    end
    subgraph DISK["本地磁盘"]
        F1["data/uploads 图片附件"]
    end
```

- **跨库一致性**：MySQL、MongoDB、Redis 与本地磁盘之间**没有分布式事务**；销售投递先写 Mongo 消息，再写 MySQL 离线表或推 WS，失败依赖幂等与调度补偿。
- **ORM 约束特征**：54 张业务表共 **0 个 `ForeignKey`**，显式 `UniqueConstraint` 与应用层事务共同保证关联完整性。
- **时间戳**：`TimestampMixin` 使用 `DATETIME(fsp=3)`，`server_default=CURRENT_TIMESTAMP(3)`，`updated_at` 加 `onupdate`；`utcnow()` 返回去掉时区的 UTC naive datetime。

### 1.1 核心表关联关系（应用层维护，无外键）

```mermaid
flowchart LR
    ACC["accounts"] --> CP["customer_profiles"]
    ACC --> SC["sales_candidates"]
    ACC --> SS["service_sessions"]
    SS --> SM["service_messages"]
    SS --> HT["handoff_tasks"]
    HT --> QE["queue_entries"]
    HT --> HE["handoff_events"]
    HT --> AR["assignment_records"]
    ACC --> TK["ticket"]
    TK --> TC["ticket_comment"]
    PRD["product"] --> OI["order_item"] --> ORD["order"] --> ACC
```

---

## 二、MySQL 54 张业务表逐表说明

### 2.1 账号与权限（6）

| 表 | 主键 | 关键字段 | 约束 |
| --- | --- | --- | --- |
| `accounts` | `id`（`acc_...`） | `username`、`email`、`phone`、`password_hash`、`password_algo`、`display_name`、`avatar`、`roles`(JSON)、`primary_role`、`status`、`failed_count`、`locked_until`、`must_change_password`、`mfa_secret`、`mfa_enabled`、`work_no`、`dept_id`、`max_concurrent`、`decline_count`、`last_login_at`、`last_login_ip` | `username/email/phone/work_no` 唯一；`primary_role`、`status` 索引 |
| `customer_profiles` | `account_id` | `nickname`、`vip_level`、`vip_expire_at`、`tags`(JSON)、`blacklist_until`、`blacklist_reason`、`remark`、`last_channel_code`、`last_active_at` | 与 `accounts` 一一对应（应用层） |
| `personas` | `id`（`per_...`） | `name`、`role_type`、`prompt_profile`、`status` | `name` 唯一 |
| `role` | `id`（`role_...`） | `code`、`name`、`description`、`is_builtin` | `code` 唯一 |
| `permission` | `id`（`perm_...`） | `code`、`resource`、`action`、`name` | `code` 唯一 |
| `role_permissions` | `(role_id, permission_id)` | — | 联合主键；运行时不被读取（SB-08） |

### 2.2 配置与审计（2）

| 表 | 关键字段 | 约束 / 边界 |
| --- | --- | --- |
| `system_config` | `config_key`(PK)、`config_value`、`value_type`、`category`、`description`、`is_sensitive`、`version`、`updated_by` | `version` 用于乐观锁；列表接口对 `is_sensitive` 打码 |
| `audit_log` | `id`(BigInt PK)、`actor_id`、`actor_role`、`action`、`resource_type`、`resource_id`、`before_data`、`after_data`、`ip`、`user_agent`、`trace_id`、`created_at` | `actor_id/action/created_at` 索引；IP/UA 常未填充 |

### 2.3 销售域（1）

`sales_candidates`：

- 主键 `candidate_id`（`cand_...`）。
- `thread_id`、`account_id`、`persona_id`、`persona_reason`。
- `content / edited_content / final_content`。
- `status`（`pending / claimed / approved / rejected / delivered / expired`）、`risk_level`、`compliance`(JSON)、`approval_mode`（`human / auto`）、`auto_rule`、`auto_rule_snapshot`(JSON)、`qa_sample`、`auto_approved_at`。
- `request_message_id` **唯一**，用于请求幂等。
- 认领：`claimed_by / claimed_at / lease_until`；审核：`reviewed_by / reviewed_at / reject_reason`；投递：`delivered_message_id / delivered_at`；撤回：`recalled_at / recall_reason`。
- 组合索引 `idx_candidate_status_created(status, created_at)` 加速待审队列。

### 2.4 客服会话与转人工（6）

| 表 | 关键字段 | 约束 |
| --- | --- | --- |
| `service_sessions` | `id`（`sess_...`）、`account_id`、`type`、`stage`、`status`、`intent`、`intent_confidence`、`last_seq`、`assignee_id`、`handoff_at`、`assigned_at`、`last_active`、`close_reason`、`csat_response_id`、`ticket_id` | `account_id/stage/status/assignee_id` 索引 |
| `service_messages` | `id`（`msg_...`）、`session_id`、`seq`、`sender_role`、`sender_id`、`msg_type`、`content`、`citations`(JSON)、`cards`(JSON)、`extra_data`(JSON)、`created_at` | `(session_id, seq)` 唯一 |
| `handoff_tasks` | `id`（`ho_...`）、`domain`、`ref_id`、`account_id`、`reason`、`risk_level`、`status`、`source`、`assignee_id`、`resolution`、`metadata`(JSON)、`active_key`、`assigned_at/accepted_at/resolved_at` | `active_key` 为持久化计算列：状态 ∈ `pending/queued/assigned/accepted` 时 `CONCAT(domain, ':', ref_id)`，否则 NULL，并建唯一索引 |
| `queue_entries` | `id`（`q_...`）、`task_id`(唯一)、`domain`、`ref_id`、`queue_name`、`priority`、`priority_score`、`enqueue_time`、`assign_time`、`assignee_id`、`status`、`accept_deadline`、`timeout_at`、`timeout_notified` | `task_id` 唯一；`ref_id/status` 索引 |
| `handoff_events` | `id`（`evt_...`）、`task_id`、`event_type`、`payload`(JSON)、`operator_role`、`operator_id`、`created_at` | `task_id` 索引 |
| `assignment_records` | `id`（`asg_...`）、`task_id`、`candidates`(JSON)、`scores`(JSON)、`policy_version`、`mode`、`result`、`reason`、`operator_id`、`created_at` | `task_id` 索引；自动分配 `operator_id` 为空（SB-16） |

### 2.5 工单与 CSAT（5）

| 表 | 关键字段 | 约束 |
| --- | --- | --- |
| `ticket` | `id`（`tk_...`）、`domain`、`ref_id`、`account_id`、`type`、`title`、`content`、`assignee_id`、`created_by`、`priority`、`status`、`resolution`、`cancel_reason`、`resolved_at`、`closed_at`、`sla_due_at` | `ref_id/account_id/assignee_id/status` 索引 |
| `ticket_comment` | `id`（`tcm_...`）、`ticket_id`、`author_id`、`author_role`、`content`、`visibility` | `ticket_id` 索引 |
| `csat_survey` | `id`（`cs_...`）、`scene`、`title`、`status` | — |
| `csat_responses` | `id`（`csr_...`）、`domain`、`ref_id`、`account_id`、`agent_id`、`score`、`comment` | `(domain, ref_id)` 唯一 |
| `csat_summary` | `id`（`csm_...`）、`domain`、`ref_id`、`score`、`comment`、`response_id` | `ref_id` 唯一 |

### 2.6 运营触达（2）

| 表 | 关键字段 | 约束 |
| --- | --- | --- |
| `system_notice` | `id`（`nt_...`）、`title`、`content`、`level`、`status`、`created_by`、`published_at`、`revoked_at` | — |
| `offline_message` | `id`（`off_...`）、`account_id`、`domain`、`ref_id`、`msg_id`(唯一)、`content`、`status`、`delivered_at`、`ack_at` | `msg_id` 唯一；`account_id` 索引 |

### 2.7 商城交易与营销（14）

商城是独立业务域，与客服域 / 销售域无耦合。`product / order / order_item / cart_item` 四张表沿用销售域既有表名就地演进，未新建平行表；其余 16 张为商城专属表：二期 6 张（类目、Banner、推荐池、优惠券、用户券、地址簿）+ P0 评价 + P1 收藏/秒杀场次/秒杀商品/积分钱包/积分流水 + P2 售后单。

| 表 | 关键字段 | 约束 |
| --- | --- | --- |
| `product` | `id`（`prd_...`）、`sku`、`title`、`subtitle`、`category`、`image_url`、`gallery`(JSON)、`price`、`min_price`、`stock`、`sales`、`views`、`status`、`delivery_type`、`vendor`、`description`、`detail`、`published_at` | `sku` 唯一；`price/min_price` 为 `DECIMAL(12,2)`；`sales` 是购买量（下单时按 SKU 维度累加已售再聚合同步回写），`views` 是浏览量（用户端详情页每次访问 +1，管理端查看不计数） |
| `product_sku` | `id`（`psku_...`）、`product_id`、`code`、`spec_text`、`price`、`stock`、`sold`、`status`、`sort_order`、`image_url` | `code` 唯一；`product_id` 索引；承载真实成交价与独立库存 |
| `order` | `id`（`ord_...`）、`order_no`、`account_id`、`status`、`total_amount`、`pay_amount`、`pay_method`、`paid_at`、`shipped_at`、`completed_at`、`cancelled_at`、`cancel_reason`、`receiver_name`、`receiver_phone`、`receiver_address`、`address_snapshot`、`logistics_no`、`remark`、`pay_expire_at`、`idempotency_key`、`source` | `order_no` 与 `idempotency_key` 唯一；`account_id/status` 索引；金额列 `DECIMAL(12,2)` |
| `order_item` | `id`（`oi_...`）、`order_id`、`product_id`、`sku_id`、`title`、`sku_title`、`image_url`、`price`、`quantity`、`subtotal` | `order_id` 索引；标题 / 规格 / 图片 / 单价一律快照 |
| `cart_item` | `id`（`cart_...`）、`account_id`、`product_id`、`sku_id`、`quantity`、`selected`、`added_price` | `(account_id, sku_id)` 唯一（同商品多规格并存） |
| `payment` | `id`（`pay_...`）、`payment_no`、`order_id`、`order_no`、`account_id`、`amount`、`method`、`channel`、`status`、`provider_txn_id`、`idempotency_key`、`paid_at`、`refunded_at`、`raw_payload`(JSON) | `payment_no` 与 `idempotency_key` 唯一；幂等键为 `order_id:method`，并发重复支付靠唯一约束兜底 |
| `account_balance` | `id`（`bal_...`）、`account_id`、`balance`、`frozen`、`total_recharge` | `account_id` 唯一；演示用余额钱包 |
| `user_message` | `id`（`umsg_...`）、`account_id`、`category`(system/promotion)、`kind`、`title`、`content`、`payload`(JSON)、`status`、`dedup_key`、`read_at`、`published_at` | `(account_id, category, read_at)` 组合索引；`dedup_key` 防同一订单事件/公告重复投递 |
| `mall_category` | `id`（`mcat_...`）、`parent_id`、`name`、`icon`、`sort_order`、`status` | 二级类目树；`product.category_id` 关联 |
| `mall_banner` | `id`（`bnr_...`）、`title`、`image_url`、`link_type`、`link_value`、`sort_order`、`status`、`starts_at`、`ends_at` | 首页轮播运营位，按时间窗过滤 |
| `mall_recommend` | `id`（`mrec_...`）、`pool`、`product_id`、`sort_order`、`status` | `(pool, product_id)` 唯一 |
| `mall_coupon` | `id`（`cpn_...`）、`title`、`type`(cash/discount)、`threshold_amount`、`discount_amount`、`discount_rate`、`total_quantity`、`claimed_quantity`、`per_user_limit`、`valid_type`、`scope_type`、`scope_ids` | 条件 UPDATE 防超领；金额 `DECIMAL(12,2)` |
| `mall_user_coupon` | `id`（`ucpn_...`）、`coupon_id`、`account_id`、`status`(unused/locked/used/expired)、`order_id`、`expire_at`、`used_at` | 下单锁定、支付核销、取消释放 |
| `mall_address` | `id`（`addr_...`）、`account_id`、`receiver_name`、`receiver_phone`、`region`、`detail`、`is_default` | 每用户最多 20 条 |

### 2.8 协同与监控（4）

| 表 | 关键字段 | 边界 |
| --- | --- | --- |
| `notes` | `id`（`note_...`）、`domain`、`ref_id`、`account_id`、`author_id`、`content`、`visibility` | `ref_id` 索引 |
| `monitor_metric` | `id`(BigInt)、`metric_key`、`metric_value`、`dimension`、`bucket_ts` | **全仓无写入点（死表）** |
| `dashboard_snapshot` | `id`、`snapshot_type`、`bucket_date`、`bucket_hour`、`metric_key`、`metric_value`、`dimension` | `(snapshot_type, bucket_date, bucket_hour, metric_key)` 唯一 |
| `agent_session_history` | `id`（`ash_...`）、`session_id`(唯一)、`domain`、`agent_id`、`account_id`、`message_count`、`duration_seconds`、`transfer_count`、`csat_score`、`notes`、`closed_at` | **全仓无写入点（死表）**，导致 CSAT/接入量统计恒为 0 |

---

## 三、MongoDB 17 个集合

| 集合 | 写入方 | 关键字段 / 索引 |
| --- | --- | --- |
| `conversations` | `ensure_thread`、`append_sales_message`、`record_transition` | `thread_id`（唯一）、`account_id`、`phase`、`phase_history[]`、`last_message_at`、`status`；启动建 `thread_id` 唯一与 `(account_id, updated_at)` 索引 |
| `sales_messages` | `append_sales_message`、阶段系统消息、撤回 | `msg_id`（唯一）、`thread_id`、`type`、`content`、`candidate_id`、`attachments[]`、`ocr_text`、`display_text`、`recalled`；启动建 `(thread_id, created_at)` 与 `msg_id` 唯一索引 |
| `memory_events` | `legacy.record_event` | `event_id`、`domain`、`ref_id`、`account_id`、`event_type`、`content`、`payload`、`actor_role`、`created_at`；`(ref_id, created_at)` 与 `(account_id, created_at)` 索引 |
| `memory_facts` | `legacy.upsert_fact` | `(account_id, key)` 唯一；`value`、`source`、`confidence`、`created_at/updated_at` |
| `memory_summaries` | `legacy.refresh_summary` | `(ref_id, domain)` 唯一；`event_count`、`counts`、`facts`、`text`、`updated_at` |
| `events` | `EventStore._append_mongo` | `event_id`、`thread_id`、`role`、`kind`、`content`、`metadata`、`timestamp`、`seq`；`(thread_id, timestamp)` 索引；TTL 365 天（依赖 BSON Date） |
| `unified_facts` | `FactStore.apply` | `fact_id`、`persona_id`、`fans_id`、`fact_key`、`fact_value`、`confidence`、`status`、`version`、`mention_count`、`superseded_by`、`decay_score`、`last_mentioned_at`；两组组合索引 |
| `user_facts` | 移植仓储（主链路未用） | 与 `unified_facts` 双写过渡 |
| `compliance_reviews` | `operations.compliance_review` | `review_id`、`text`、`verdict`、`findings`、`rule_version`、`created_by/at`；无启动索引 |
| `llm_usage` | `LLMGateway._record` | `trace_id`、`provider`、`kind`、`model`、`scene`、`input/output_tokens`、单价、`estimated_cost`、`latency_ms`、`streaming`、`ok`、`created_at`；无启动索引 |
| `eval_cases` | `evaluation.save_db_case` | `id`、`scene`、`input`、`expected_keywords`、`reference_answer`、`rubric` |
| `eval_runs` | `start_batch_run` | `run_id`、`case_ids`、`status`、`total/completed`、`summary` |
| `eval_results` | `eval_judge`、批量运行 | `id`、`case_id`、`judge`、`dimensions`、`overall`、`rationale`、`invalid`、`created_at`；无 TTL |
| `message_feedback` | WS `feedback.submit`、REST `/user/feedback` | `account_id` + 任意 `data`；无 Schema 校验 |
| `client_errors` | 公开遥测 | `app`、`message`、`stack`、`url`、`trace_id`、`created_at` |
| `web_vitals` | 公开遥测 | `app`、`metric`、`value`、`rating`、`url`、`created_at` |
| `uploaded_files` | 移植结构化抽取（未接线） | 主链路不写入 |

---

## 四、Redis Key 模式

| Key | 类型 | TTL | 用途与注意事项 |
| --- | --- | --- | --- |
| `auth:sid:{sid}` | String(JSON) | 43200s（滑动续期） | 会话、CSRF、`restricted` |
| `auth:acct:{account_id}` | Set | 43200s | 活跃 sid 集合；滑动续期不同步刷新 TTL |
| `auth:ws-ticket:{ticket}` | String | 60s | WS 一次性票据，读取即删 |
| `mfa:recovery:{account_id}` | Set | 无 | 恢复码明文 |
| `salebot:agents:online:{agent_id}` | Hash | 120s | `presence/current_load/last_heartbeat` |
| `salebot:agents:online:by_load` | ZSet | 无 | score = `max_concurrent - current_load` |
| `salebot:queue:{queue_name}` | ZSet | 无 | score = `priority × 1e13 + priority_score` |
| `salebot:queue:lock:{task_id}` | String | 60s | 分配互斥锁 `SET NX EX` |
| `agent:last_assign:{agent_id}` | String | 无 | 上次分配时间戳（缺 `salebot:` 前缀） |
| `sb:image:analysis:{image_id}` | String(JSON) | 86400s | 图像分析结果缓存（Cache-Aside 读 / Write-Through 写，Redis 故障 Fail-Open 回源 MySQL） |
| `sb:image:failcd:{kind}:{scope}` | String | 300s | 提取（`extract`）失败冷却标记（分类冷却已随分类节点移除，Fail-Open） |

### 4.0 图像识别域 MySQL 3 表（已移除已审核图像表）

| 表 | 关键约束 | 说明 |
| --- | --- | --- |
| `image_analysis` | `uk_image_analysis_image_id(image_id)` UNIQUE | 单图 = md5；多图 = `m_{N}_{avg32}` 批次指纹；含 `account_id` 归属、MySQL `ON DUPLICATE KEY UPDATE` 幂等 upsert；`trade_result` 存购物场景结构化字段 |
| `image_request_logs` | `message_id` / `account_id` / `trace_id` 索引 | 请求早期同步写（`share_price/share/cycle` 为源系统历史列，当前不再写入） |
| `image_response_logs` | `request_id` / `trace_id` 索引 | 响应发出后经 `core/deferred` 后置写（`transaction_type` 复用记录 `scene_type`，`target` 记录商品名或订单号） |

### 4.1 跨库投递写入顺序

```mermaid
sequenceDiagram
    autonumber
    participant S as 销售域服务
    participant M as MongoDB
    participant Y as MySQL
    participant W as WS 连接管理器

    S->>Y: 原子更新候选状态为 approved
    S->>M: 写入 ai_sent 消息（msg_id 唯一）
    alt 用户在线
        S->>W: 推送 message.final
    else 用户离线
        S->>Y: 写入 offline_message（msg_id 唯一）
    end
    Note over S,Y: 无跨库事务，失败依赖幂等重试与调度补偿
```

---

## 五、Alembic 迁移现状与风险（SB-15）

- 基线迁移（`0e0f4c986b39`）的 `upgrade()` 执行 `Base.metadata.create_all(checkfirst=True)`，`downgrade()` 执行 `drop_all`（会删全表）。
- 首条增量迁移（`a7c91e2d4f60`，G-04）为 `sales_candidates` 增加 `qa_verdict / qa_verdict_by / qa_verdict_at` 三列；通过检查列存在性保证「新库跑完基线再跑增量」与「老库直接补列」均幂等。
- 服务启动 `lifespan` 仍调用 `create_all`，**不会修改已有表结构**：后续新增列或改字段类型必须新增 Alembic revision 并在存量库执行 `alembic upgrade head`。
- Mongo 新增 `persona_speech_examples` 集合（G-07），索引 `(role_type, lang, intent)` 与 `(persona_id, role_type)` 在启动时创建。
- 商城迁移（`d4e5f6a7b8c9`）新建 `product_sku / payment / account_balance` 三表，并就地演进 `product / order / order_item / cart_item`（新增列、金额列改 `DECIMAL(12,2)`、`cart_item` 唯一约束从 `(account_id, product_id)` 改为 `(account_id, sku_id)`）。迁移手写为**幂等**：先查列是否存在再 `ALTER`，`downgrade` 可回退到 `-1`。
- 用户消息迁移（`b3c4d5e6f7a8`）新建 `user_message` 表（用户级消息：`account_id` / `kind` / `title` / `content` / `payload` / `status` / `read_at` / `published_at`），幂等（表已存在则跳过），`downgrade` 删表。之所以要新表而不是复用 `system_notice`：那张表没有 `account_id`，是面向所有用户的全站公告，塞个人推送会导致「一个用户看到别人该看的推送」。新表已登记进商城域隐私擦除处理器（个人数据随擦除删除）。
- 浏览量迁移（`a2b3c4d5e6f7`）为 `product` 纯新增 `views` 列（`INT NOT NULL DEFAULT 0`），幂等：列已存在则跳过，`downgrade` 丢列。浏览量与购买量必须分开看：浏览量高购买量低说明主图或标题有问题，浏览量低购买量高说明入口太深。浏览量只在用户端商品详情接口计数，管理端看详情不计数，避免运营自己刷新把数据刷脏；计数带 `view_token` 幂等令牌（Redis `SETNX`，TTL 1 小时），防止前端开发模式 StrictMode 双发请求导致翻倍。
- 时间基准迁移（`f1a2b3c4d5e6`）是**纯数据迁移**：把 34 张带 `TimestampMixin` 的表里由 `server_default CURRENT_TIMESTAMP(3)` 写入的存量 `created_at / updated_at` 统一回拨 8 小时，改成 UTC。根因是 MySQL 容器时区 `Asia/Shanghai` 与 Python 侧 `utcnow()`（UTC）不同基准，导致同一行出现「创建时间 10:33 / 支付时间 02:33」的错位。配套修复在引擎侧：`app/shared/db.py` 建连时执行 `SET time_zone = '+00:00'`，`alembic/env.py` 迁移会话同样固定 UTC，`app/shared/serialization.py` 输出统一补 `+00:00` 时区后缀。迁移谓词只命中「首次部署日 08:00 之后且不晚于 UTC 当前」的写入，正确写入与未来数据不受影响；**必须在应用启动前执行**，否则引擎修正后新写入的行会被误回拨。

---

## 六、维护触发

- 新增/删除 ORM 表、Mongo 集合、Redis Key 或补充增量 Alembic 迁移。
- 清理死表（`monitor_metric`、`agent_session_history`）或统一新旧事实集合。
