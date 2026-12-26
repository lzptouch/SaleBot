# RBAC、CSRF、MFA 与字段加密安全

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：权限、会话、CSRF 与 TOTP
> - 状态：**✅ 已实现**
> - 实现证据：`require_permission`、`x-csrf-token`、TOTP、Fernet
> - 关键缺口 / 偏差：动态 RBAC 已生效（F-05）；Cookie `secure=False` 为本地开发配置
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解 Web 应用认证与授权的核心机制，以及 SaleBot 在安全治理上的实现与边界。

---

## 一、通用原理

### 1.1 认证（Authentication）与授权（Authorization）

- **认证**：确认“你是谁”。密码使用慢哈希算法（如 Argon2id）存储，登录态使用服务端会话（Redis）+ HttpOnly Cookie。
- **授权**：确认“你能做什么”。RBAC 将权限点（`resource:action`）绑定到角色，接口按权限点校验，服务层再校验对象归属（如只能操作自己的会话）。

### 1.2 CSRF 双提交防护

由于浏览器会自动携带 Cookie，跨站请求可能伪造用户操作。采用“Cookie + 自定义请求头”双提交：前端从非 HttpOnly 的 CSRF Cookie 读取值，放入 `X-CSRF-Token` 请求头，后端比对一致性（跨站页面无法读取目标站 Cookie）。

### 1.3 TOTP 多因素认证

基于时间的一次性密码（RFC 6238）：服务端与用户认证器共享密钥，按 30s 时间窗计算 6 位动态码；配合一次性恢复码应对设备丢失。

```mermaid
flowchart LR
    U["用户请求"] --> A{"已登录且会话有效？"}
    A -->|否| R401["401 AUTH_REQUIRED"]
    A -->|是| C{"非 GET 请求？"}
    C -->|是| CS{"X-CSRF-Token 匹配？"}
    CS -->|否| R403["403 CSRF_INVALID"]
    C -->|否| P{"角色权限点匹配？"}
    CS -->|是| P
    P -->|否| F403["403 FORBIDDEN"]
    P -->|是| O["对象归属校验"] --> H["业务处理"]
```

---

## 二、SaleBot 分步落位

### 2.1 登录、MFA 与受限会话

1. 用户提交账号密码（Argon2id 校验），连续失败 5 次锁定 900 秒。
2. 若 `MFA_ENFORCED=true` 且角色为 `reviewer/admin`，未完成动态码验证前会话标记 `restricted=true`，除 `/me` 和 `/mfa/*` 外全部拒绝，前端自动跳转 `/mfa` 绑定页。
3. 验证成功后解除受限标记，下发完整权限会话。

```mermaid
sequenceDiagram
    autonumber
    participant C as 前端
    participant A as 认证服务
    participant R as Redis
    participant M as 管理端接口

    C->>A: 提交账号密码
    A-->>C: 下发受限会话（restricted=true）
    C->>A: POST /auth/mfa/enroll 获取 TOTP 密钥
    C->>A: POST /auth/mfa/verify 提交 6 位动态码
    A->>R: 更新会话 restricted=false
    C->>M: 携带正常会话访问管理接口
    M-->>C: 200 返回数据
```

### 2.2 CSRF 双提交校验时序

```mermaid
sequenceDiagram
    autonumber
    participant P as 前端页面
    participant A as api-client
    participant B as FastAPI 认证依赖

    P->>A: 发起写操作（POST/PATCH/DELETE）
    A->>A: 读取 salebot_csrf_{app}
    A->>B: 请求头 X-CSRF-Token + Cookie
    B->>B: 比对请求头、Cookie 与 Redis 会话 Token
    alt 三者一致
        B-->>P: 进入业务处理并返回结果
    else 缺失或不一致
        B-->>P: 403 CSRF_INVALID
    end
```

### 2.3 字段级加密

对敏感字段使用 Fernet（基于 AES-128-CBC + HMAC）对称加密，密钥由 `FIELD_CRYPTO_KEY` 注入；生产环境必须替换默认 `dev-only`。

---

## 三、动态 RBAC 与硬编码字典的合并（SB-08 已修复）

SaleBot 在 MySQL 中维护了 `role / permission / role_permissions` 三张表，并提供了管理端修改角色权限的接口；但运行时鉴权函数 `permissions_for()` 只读取代码中的 `ROLE_PERMISSIONS` 字典。这意味着：
- 修改数据库权限**不会**改变任何角色的实际访问能力。
- 新增自定义角色若无硬编码映射，无法获得预期权限。

---

## 本项目代码级步骤

1. `login()` 按用户名/邮箱/手机查账号，校验停用与锁定；密码错误累加失败次数，5 次锁 900 秒。
2. `create_session()` 生成 sid 与 csrf，写 `auth:sid:{sid}` 与 `auth:acct:{id}` 集合，TTL 43200 秒。
3. `read_session()` 按 `X-Client-App` 选 Cookie，非 GET 且不在豁免路径时校验 `X-CSRF-Token`，每次请求滑动续期。
4. `require_permission()` 调用 `permissions_for_db(account.roles)`，取「内置 `ROLE_PERMISSIONS` 字典 ∪ MySQL `role_permissions` 表」的并集，并带 60 秒缓存；管理端改角色权限表会即时生效（改权时使缓存失效）。管理员角色以 `*` 通配放行。
5. MFA 绑定把密钥加密存库，10 个恢复码明文写 Redis Set；验证支持 TOTP 与恢复码，成功后解除 `restricted`。
6. 用户销售线程校验 `thread_id=customer:{id}`，客服会话校验 `assignee_id`，工单评论校验归属。
7. 字段加密用 SHA-256 派生 Fernet 密钥；默认 `dev-only`，无轮换机制。

---

## 四、设计取舍与已知边界

| 决策 | 优点 | 边界 |
| --- | --- | --- |
| 服务端 Redis 会话而非 JWT | 支持即时吊销、滑动续期与受限会话 | 每次请求多一次 Redis 读 |
| 四端独立 Cookie 名 | 支持同浏览器多角色同时在线 | 生产环境需显式注入端标识 |
| 硬编码字典 + 动态表合并 | 启动无需查库，同时支持管理端热改权限 | 需处理缓存失效与字典与表的并集语义 |
| TOTP 默认关闭 | 降低演示环境使用门槛 | 生产高权限角色建议强制开启 |

其他边界：Cookie `secure=False` 未强制 HTTPS；TOTP 恢复码在 Redis 明文存储且前端无恢复码登录入口；审计日志的 IP 与 User-Agent 字段尚未填充。

---

## 五、检查清单

- [ ] 修改密码或停用账号后，旧会话是否被立即吊销？
- [ ] 非幂等写请求是否全部经过 CSRF 校验？
- [ ] 高权限接口是否同时校验了功能权限与数据归属？
- [ ] 生产环境是否启用了 HTTPS、Secure Cookie 与强加密密钥？
