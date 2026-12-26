# 安全权限与数据存储面试 50 题

> **覆盖范围**：Argon2id、Redis 会话、四端 Cookie/CSRF、RBAC、MFA、Fernet 加密；MySQL 47 张业务表、MongoDB 17 个集合、Redis Key 模式与 Alembic 迁移。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知缺陷分开描述，不使用源码路径与行号。

---

## 0. 速查卡片

| 层 | 技术 | 关键数字 / 契约 |
|---|---|---|
| 认证 | Argon2id + Redis 会话 | 5 次失败锁 900s、TTL 12h |
| 防护 | 四端 Cookie + CSRF + TOTP + Fernet | `salebot_sid_{app}` |
| 授权 | RBAC + 对象归属 | 运行时读硬编码字典 |
| 存储 | MySQL + MongoDB + Redis | 47 张业务表 / 17 个集合 / 多类 Key |

```mermaid
flowchart LR
    C["客户端"] --> A["认证与 CSRF"]
    A --> R["RBAC 与对象归属"]
    R --> M[("MySQL 47 张业务表")]
    R --> D[("MongoDB 17 集合")]
    A --> S[("Redis 会话/队列")]
```

---

## 一、认证与授权（Q1–Q18）

### Q1. 密码如何存储？
使用 Argon2id（`time_cost=3, memory_cost=65536, parallelism=4`）慢哈希，抗 GPU 暴力破解。

### Q2. 登录防爆破机制是什么？
同一账号连续 5 次密码错误锁定 900 秒，返回 429 `AUTH_LOCKED`；成功登录后清零失败计数。

### Q3. 为什么用 Redis 服务端会话而不是 JWT？
便于即时吊销会话、滑动续期、记录账号活跃会话集合以及实现 MFA 受限会话；代价是每次请求多一次 Redis 读。

### Q4. 四端同时登录如何实现？
Cookie 按域名隔离不区分端口，因此后端按 `X-Client-App` 读写 `salebot_sid_user/agent/reviewer/admin` 四个不同 Cookie 名。

### Q5. 同端多标签页登录会互相覆盖吗？
会。同端共享同一个 Cookie，后登录的账号会覆盖先登录的账号，旧标签页在下一次请求 401 时感知掉线。

### Q6. 如何把一个账号的所有端踢下线？
登录时把 sid 加入 `auth:acct:{account_id}` 集合，调用 `logout-all` 时遍历删除对应 `auth:sid:{sid}`。

### Q7. 会话集合有什么 TTL 缺陷？
单条 sid 滑动续期时不会同步刷新 `auth:acct` 集合的 TTL，长期活跃账号的集合可能提前过期，导致批量吊销漏删。

### Q8. CSRF 双提交如何校验？
非 `GET/HEAD/OPTIONS` 请求必须携带 `X-CSRF-Token` 头，后端校验其与 Cookie/会话中的 Token 一致；登录和 MFA 验证接口豁免。

### Q9. Cookie 的安全属性配置如何？
设置了 `samesite="lax"`、`httponly=True`（仅 sid）、`path="/"`，但 `secure=False`，生产环境需配合 HTTPS 开启。

### Q10. RBAC 权限点如何命名？
采用 `resource:action` 格式（如 `sales:chat`、`candidate:approve`、`monitor:read`），`admin` 角色拥有 `"*"` 通配权限。

### Q11. 除了功能权限，还做对象级鉴权吗？
做。例如客服写消息需校验是否为当前会话负责人（否则 403 `SERVICE_NOT_ASSIGNED`），用户只能读自己的会话（`.own` 权限）。

### Q12. 管理端在线修改角色权限为什么无效？
运行时 `permissions_for_db()` 取「内置 `ROLE_PERMISSIONS` 字典 ∪ MySQL `role_permissions` 表」的并集并带 60 秒缓存，管理端改角色权限会即时生效（SB-08 已修复）；新增自定义角色若既不在字典中也不在表中，才拿不到预期权限。

### Q13. 如何防止停用最后一个管理员？
身份域在停用或降级账号时检查系统内剩余管理员数量，若为最后一个则返回 409 `ACCOUNT_LAST_ADMIN`。

### Q14. 普通用户和内部员工角色能混用吗？
不能。创建账号时禁止 `user` 与 `agent/reviewer/admin` 等内部角色混用。

### Q15. MFA 默认开启吗？对哪些角色强制？
`MFA_ENFORCED` 默认 `false`；开启后仅对 `reviewer/admin` 强制 TOTP，普通用户和客服不强制。

### Q16. MFA 未完成前会话有什么限制？
会话标记 `restricted=true`，仅放行 `/me` 与 `/mfa/*` 接口，前端路由守卫自动重定向到 `/mfa`。

### Q17. MFA 恢复码如何存储和使用？
绑定 TOTP 时生成 10 个恢复码，以 Set 结构明文存于 Redis `mfa:recovery:{account_id}`；后端提供 `/mfa/recovery` 接口，但前端尚无入口。

### Q18. 敏感字段如何加密？
使用 `cryptography` 的 Fernet 对称加密，密钥来自 `FIELD_CRYPTO_KEY`（默认 `dev-only`，生产必须替换）。

---

## 二、MySQL 数据模型（Q19–Q30）

### Q19. 系统有多少张 MySQL 表？
47 张业务表，全部集中在 ORM 模型，覆盖账号权限、配置审计、销售候选、客服会话、转人工、工单 CSAT、商品交易和运营监控。

### Q20. 外键约束多吗？
全仓 **0 个 `ForeignKey`**，表间关联完全由应用层维护，跨表写入依赖应用事务和补偿逻辑。

### Q21. 销售候选表有哪些关键唯一约束和索引？
`request_message_id` 唯一（幂等去重），以及 `idx_candidate_status_created` 组合索引加速待审队列查询。

### Q22. 转人工任务如何防止重复活跃任务？
通过持久化计算列 `active_key` 建立唯一索引，利用数据库约束保证同一会话只有一个活跃任务。

### Q23. 客服消息如何保证会话内顺序？
`service_messages` 对 `(session_id, seq)` 建唯一约束，并按 `session_id` 建索引。

### Q24. 有哪些已定义但未写入数据的死表？
`monitor_metric` 与 `agent_session_history` 目前仍全仓无写入点，相关维度取不到值；绩效统计已改按任务受理人与评价坐席统计，不再依赖这两张表。

### Q25. 商品与交易域有哪些表？
`product`（`sku` 唯一）、`order`（`order_no` 唯一）、`order_item`、`cart_item`（`(account_id, product_id)` 唯一）。

### Q26. CSAT 如何防重？
`csat_responses` 对 `(domain, ref_id)` 建唯一约束，重复评价返回 409。

### Q27. 审计日志表记录哪些内容？
`audit_log` 记录操作者、动作、前后 JSON 快照、IP、UA 和 `trace_id`，按 `actor_id/action/created_at` 建索引。

### Q28. 时间戳字段如何处理时区？
`utcnow()` 返回去掉时区的 UTC naive datetime，配合 MySQL `DATETIME(fsp=3)` 毫秒精度存储，避免时区混淆。

### Q29. MySQL 连接池配置是多少？
`pool_size=10, max_overflow=20`，单进程最大 30 连接，开启 `pool_pre_ping=True`。

### Q30. 为什么离线消息表也要建 `msg_id` 唯一索引？
防止调度器补投或 WS 重连重推时重复写入同一条离线消息。

---

## 三、MongoDB 与 Redis（Q31–Q42）

### Q31. MongoDB 承担哪些职责？
存储销售线程与消息、记忆事件/事实/摘要、LLM 用量、合规记录、评测数据、用户反馈和前端遥测，共 17 个集合。

### Q32. 销售消息和线程如何组织？
`conversations` 按 `thread_id` 唯一存储阶段与历史；`sales_messages` 按 `msg_id` 唯一存储消息正文、候选关联、图片附件和撤回标记。

### Q33. 记忆事实为什么有两套集合？
新旧双写架构：`unified_facts` 带版本链，`memory_facts` 覆盖写且是上下文实际读取源，存在删除不同步问题（SB-11）。

### Q34. MongoDB 有 Schema 强校验吗？
没有统一 Schema 校验，如 WS `feedback.submit` 可写入任意字段；连接超时设置为 3s。

### Q35. 评测结果集合有 TTL 吗？
没有，`eval_results` 会随评测次数无限增长，需要定期归档或加 TTL 索引。

### Q36. Redis 在线坐席用什么数据结构？
`Hash`（`salebot:agents:online:{agent_id}`，TTL 120s）存详情，`ZSet`（`by_load`）按剩余容量排序。

### Q37. Redis 排队队列的 score 怎么设计？
`priority * 1e13 + priority_score`，利用 ZSet 字典序保证高优先级任务先出队。

### Q38. WS 一次性票据如何存取？
`auth:ws-ticket:{ticket}` 存 60 秒，读取后立即删除，防止重放。

### Q39. 分配互斥锁如何实现？
`SET salebot:queue:lock:{task_id} NX EX 60`，保证同一任务不会被并发重复派发。

### Q40. 记忆事件流在 Redis 中如何限制大小？
使用 Stream `events:stream:{thread_id}`，设置 `maxlen=2000` 和 30 天 TTL。

### Q41. Redis 客户端有关闭和鉴权配置吗？
未配置密码、连接池上限和 socket 超时，服务关闭时也未显式调用 `aclose()`。

### Q42. 跨 MySQL、Mongo、Redis 有分布式事务吗？
没有。例如投递先写 Mongo 消息，再写 MySQL 离线表或推 WS，靠幂等键和调度器补偿达到最终一致。

---

## 四、迁移与数据治理（Q43–Q50）

### Q43. 服务启动时会自动建表吗？
会，`lifespan` 直接执行 `Base.metadata.create_all`，只创建缺失表，不修改已有表结构。

### Q44. Alembic 迁移现状如何？
当前已有 10 个 revision（单头线性，最新 `d5e6f7a8b9c0` 删除图像审核表与分类列），增量迁移通过 `sa.inspect` 保证幂等，启动时仍需先执行 `alembic upgrade head`。

### Q45. 给已有表新增字段会发生什么？
`create_all` 不会自动 `ALTER TABLE`，必须手写增量 Alembic 迁移脚本并执行。

### Q46. 执行 Alembic `downgrade` 有什么风险？
baseline 的 `downgrade()` 调用 `drop_all`，会直接删除全部表，生产环境严禁随意执行。

### Q47. 前端 `/uploads` 静态目录在何时创建？
后端模块导入时即执行 `mkdir(parents=True, exist_ok=True)` 并挂载静态路由。

### Q48. 为什么管理端有些配置改了不生效？
除了 RBAC 硬编码外，配置中心里自动通过与自动转人工开关也只读环境变量，只有 `assignment.strategy` 真正读库。

### Q49. 如何清理新旧记忆双写？
先确定唯一读取源（建议使用带版本链的新表），编写数据回填脚本，修复 DELETE 同步，再下线旧集合。

### Q50. 数据存储层最大的三个改进点是什么？
① 补齐增量 Alembic 迁移并接管启动建表；② 统一 RBAC 与配置中心的读写口径；③ 修复客服容量计数一致性并清理死表。
