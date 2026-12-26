# 03 · 接口清单与契约

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：352 HTTP + 1 WS、错误码与帧协议
> - 状态：**✅ 已实现**
> - 实现证据：14 个路由模块（含商城 62 操作、图像 23 操作）、`ws_event` 统一信封、`register_errors`
> - 关键缺口 / 偏差：`agent.assigned` 部分路径缺统一信封字段；`dlq/replay` 仅对 `default` / `dlq` 生效
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：登记 293 个 OpenAPI 路径、352 个 HTTP 操作、1 个 WebSocket 通道的鉴权边界、统一响应信封、错误码与实时帧协议，并逐模块给出端点与依赖。
> **事实基准**：2026-12-19 通过 AST 与 FastAPI `app.openapi()` 双重核对，并按 `api/*.py` 逐路由阅读。规模数字见 [00-总览与事实基线](./00-overview-and-baseline.md)。

---

## 一、统一响应信封与访问边界

### 1.1 响应信封

- **成功**：HTTP 200，`{"code": 1, "message": "ok", "data": ...}`；前端 `api-client` 自动解包 `data`。
- **失败**：`{"code": "<STRING_CODE>", "message": "<msg>", "data": null, "http_status": <int>, "path": "<url>", "method": "<method>", "trace_id": "trc_..."}`。
- **非 OpenAPI 路由**：`/docs`、`/redoc`、`/openapi.json`、`/uploads/*` 静态文件、`/ws` WebSocket。

### 1.2 鉴权与请求头

| 请求头 / 参数 | 作用 | 边界 |
| --- | --- | --- |
| `X-Client-App` | `user/agent/reviewer/admin`，决定读取哪个 Cookie | 缺省回退 `salebot_sid`；WS 用查询参数 `app` |
| `Authorization: Bearer {sid}` | 无 Cookie 时把 sid 放请求头 | **不是 JWT**，只是会话 ID 的另一种携带方式 |
| `X-CSRF-Token` | 非 `GET/HEAD/OPTIONS` 必须与会话 `csrf` 一致 | 豁免 `/auth/login`、`/auth/mfa/verify`、`/auth/mfa/recovery` |
| `X-Trace-Id` | 链路追踪标识，缺省自动生成 | 写入 `trace_id_var` 与错误响应体 |
| `X-Internal-Token` | 内部运维接口鉴权，对比 `INTERNAL_TOKEN` | 默认 `salebot-internal` |
| `ticket`（WS 查询参数） | 60 秒一次性 WS 票据 | 由 `POST /auth/ws-ticket` 签发，读取即删除 |

---

## 二、错误码全表（88 个业务码 + 3 个框架码）

项目未定义错误码枚举类，`DomainError.code` 为裸字符串。全仓实际使用的错误码如下：

| 分类 | 错误码 | HTTP | 触发场景 |
| --- | --- | --- | --- |
| 认证会话 | `AUTH_REQUIRED` | 401 | 未登录/会话失效；框架 401 也映射到此码 |
| | `AUTH_INVALID_CREDENTIALS` | 401 | 账号或密码错误、原密码错误 |
| | `AUTH_LOCKED` | 429 | 连续 5 次登录失败锁定 900 秒 |
| | `AUTH_MFA_REQUIRED` | 401 | 已绑定 MFA 但未提交动态码 |
| | `AUTH_MFA_INVALID` | 401 | 动态码或恢复码错误 |
| | `ACCOUNT_DISABLED` | 401 / 403 | 账号已停用 |
| 账号权限 | `ACCOUNT_NOT_FOUND` | 404 | 目标账号不存在 |
| | `ACCOUNT_EXISTS` | 409 | 用户名重复 |
| | `ACCOUNT_LAST_ADMIN` | 409 | 尝试停用最后一个管理员 |
| | `ACCOUNT_BLACKLISTED` | 403 | 拉黑客户创建新会话 |
| | `FORBIDDEN` | 403 | 无权限/越权；框架 403 也映射到此码 |
| | `CSRF_INVALID` | 403 | CSRF Token 不匹配 |
| 通用参数 | `VALIDATION_ERROR` | 400 / 413 / 422 | 参数非法、图片/文件超限、框架校验失败 |
| | `HTTP_ERROR` | 原状态码 | 其他 Starlette HTTP 异常 |
| | `INTERNAL_ERROR` | 500 | 未捕获异常（含对话链路未捕获的 RAG 异常） |
| 配置分配 | `CONFIG_VERSION_CONFLICT` | 409 | 配置/分配策略乐观锁冲突 |
| | `ASSIGNMENT_STRATEGY_INVALID` | 422 | 分配三项权重之和 ≤ 0 |
| 候选审核 | `CANDIDATE_NOT_FOUND` | 404 | 候选不存在 |
| | `REVIEW_NOT_FOUND` | 404 | 合规审查记录不存在 |
| | `CANDIDATE_ALREADY_REVIEWED` | 409 | 已审核、自动通过记录或并发已被处理 |
| | `CANDIDATE_CLAIMED` | 409 | 已被他人认领且租约未过期 |
| | `CANDIDATE_LEASE_LOST` | 409 | 释放时不是认领人 |
| | `CANDIDATE_NOT_DELIVERED` | 409 | 撤回未投递候选 |
| 转人工 | `HANDOFF_NOT_FOUND` | 404 / 409 | 任务不存在；或会话没有进行中的任务 |
| | `HANDOFF_ALREADY_ACCEPTED` | 409 | 任务已不是可接单状态 |
| | `HANDOFF_NO_AGENT` | 409 | 目标客服不可用/不在线/满负荷 |
| | `SERVICE_NOT_ASSIGNED` | 403 | 非会话或任务负责人 |
| | `SERVICE_SESSION_NOT_FOUND` | 404 | 客服会话不存在 |
| | `SERVICE_SESSION_CLOSED` | 409 | 会话已关闭仍发消息/关单 |
| 销售阶段 | `PHASE_INVALID` | 422 | 未知阶段枚举 |
| | `PHASE_TRANSITION_INVALID` | 409 | 守卫拒绝迁移 |
| 运营工单 | `TICKET_NOT_FOUND` | 404 | 工单不存在 |
| | `TICKET_INVALID_TRANSITION` | 409 | 工单状态迁移非法 |
| | `CSAT_DUPLICATE` | 409 | 同 `(domain, ref_id)` 重复评价 |
| | `NOTICE_NOT_FOUND` | 404 | 公告不存在 |
| | `ROLE_NOT_FOUND` | 404 | 角色不存在 |
| | `PRODUCT_NOT_FOUND` | 404 | 商品不存在 |
| | `ORDER_NOT_FOUND` | 404 | 订单不存在 |
| | `TOOL_NOT_FOUND` | 404 | 工具不存在 |
| 外部依赖 | `RAG_UNAVAILABLE` | 503 / 502 | RAG 未配置（503）或上游故障（502） |
| | `RAG_FEATURE_UNSUPPORTED` | 501 | Kquery 不支持以文搜图 |
| | `RAG_NOT_FOUND` | 404 | RAG 文档不存在 |
| | `LLM_UNAVAILABLE` | 503 | LLM 网关或合规复核不可用 |
| | `VISION_UNAVAILABLE` | 503 | 图片理解失败/超时 |
| 评测隐私 | `EVAL_JUDGE_INVALID` | 502 | 裁判输出非法 |
| | `EVAL_RUN_NOT_FOUND` | 404 | 评测批次不存在 |
| | `PRIVACY_CONFIRM_REQUIRED` | 409 | 擦除确认串不匹配 |
| 商城交易 | `MALL_PRODUCT_NOT_FOUND` | 404 | 商品不存在 |
| | `MALL_SKU_NOT_FOUND` | 404 / 422 | 商品规格不存在；或下单包含已下架规格 |
| | `MALL_CART_ITEM_NOT_FOUND` | 404 | 购物车条目不存在或不属于本人 |
| | `MALL_ORDER_NOT_FOUND` | 404 | 订单不存在或不属于本人 |
| | `MALL_OUT_OF_STOCK` | 409 | 库存不足（并发超卖防护命中）或库存不能为负 |
| | `MALL_BALANCE_NOT_ENOUGH` | 409 | 余额不足 |
| | `MALL_PAYMENT_FAILED` | 402 | 支付通道返回失败 |
| | `MALL_ORDER_EXPIRED` | 409 | 订单支付超时（默认 30 分钟窗口） |
| | `MALL_ORDER_INVALID_TRANSITION` | 409 | 订单状态机非法迁移 |
| | `MALL_PRODUCT_COMPLIANCE_BLOCKED` | 422 | 商品描述命中合规规则，拒绝上架 |
| | `MALL_PRODUCT_HAS_ORDERS` | 409 | 删除商品时该商品已有成交记录，应改为下架 |
| | `MALL_SKU_HAS_SALES` | 409 | 删除规格时该规格已有成交记录，应改为下架 |
| | `MALL_SKU_CODE_DUPLICATED` | 409 | 商品规格编码重复 |

框架映射：`StarletteHTTPException(401) → AUTH_REQUIRED`、`403 → FORBIDDEN`、其他 → `HTTP_ERROR`；`RequestValidationError → VALIDATION_ERROR(422)`；未捕获 `Exception → INTERNAL_ERROR(500)`。

---

## 三、352 个 HTTP 操作分布与逐模块端点

> **图像识别域（2026-12-19 购物场景工具化）**：`user_images` 4 个操作（经 `analyze_image` 工具发起分析、读本人记录，**无记录写端点**）；`admin_images` 19 个操作（`/api/v1/admin/images/*`：分析记录查改删与按原图重跑、请求/响应审计日志、监控大盘/舱壁/耗时/错误/7 探针/模拟/开关、缓存清理）。已移除图像分类与已审核图像 CRUD。用户调任一管理端图像端点一律 403。
>
> **商城域（2026-12-19 P0 丰富化）**：用户端 `mall` 28 个操作 + 管理端 `admin/mall` 34 个操作，共 62 个（新增类目树、Banner、推荐池、优惠券、地址簿、结算试算与活动推送）。商城是**独立业务域**，只调用 `/api/v1/mall/**` 与 `/api/v1/admin/mall/**`，与客服域 / 销售域端点无交叉；权限码统一用 `mall:` 前缀。

```mermaid
pie showData
    title HTTP 操作按路由模块分布（共 352 个）
    "admin（/api/v1/admin，含 admin/mall 34、admin/images 19）" : 181
    "user（/api/v1/user）" : 42
    "mall（/api/v1/mall，用户端）" : 28
    "agent（/api/v1/agent）" : 28
    "system（健康/指标/内部运维/遥测/widget/webhook）" : 18
    "reviewer（/api/v1/reviewer）" : 11
    "auth（/api/v1/auth）" : 9
```

| 模块 | 操作数 | 方法分布 | 鉴权要求 |
| --- | ---: | --- | --- |
| `admin` | 181 | GET 90 / POST 68 / PUT 6 / PATCH 8 / DELETE 9 | 全部 `require_permission`，admin 通配 |
| `user` | 42 | GET 19 / POST 23 | 本人读/写、销售/客服会话、工单、CSAT、图像分析 |
| `mall` | 45 | GET 16 / POST 20 / PATCH 2 / DELETE 5 | 商城本人操作，权限码 `mall:*` |
| `agent` | 28 | GET 16 / POST 11 / PATCH 1 | 任务处理、客户/商品只读、工单、绩效、上下线 |
| `system` | 18 | GET 9 / POST 9 | 公开探针/指标/遥测与内部运维令牌 |
| `reviewer` | 11 | GET 6 / POST 5 | 候选认领/改稿/驳回、质检、统计 |
| `auth` | 9 | GET 1 / POST 7 / PATCH 1 | `login` 公开，其余需会话 |
| `main` | 1 | GET `/` | 公开根路由（含于 system 分组计数） |

### 3.1 认证模块（9）

| 方法与路径 | 权限 | 行为 |
| --- | --- | --- |
| `POST /auth/login` | 公开 | 账号密码 + 可选 `mfa_code`；写会话与四端 Cookie |
| `GET /auth/me` | 登录 | 返回账号、权限列表、`restricted`、`csrf_token` |
| `POST /auth/logout` | 登录 | 删当前 sid、清 Cookie |
| `PATCH /auth/profile` | 登录 | 改 `display_name / avatar / email / phone`；用户同步昵称 |
| `POST /auth/password` | 登录 | 校验原密码，新密码至少 10 位且含数字；吊销全部会话 |
| `POST /auth/ws-ticket` | 登录 | 生成 60s 一次性票据 |
| `POST /auth/mfa/enroll` | 登录 | 生成密钥与 10 个恢复码，写 Redis Set |
| `POST /auth/mfa/verify` | 登录 | TOTP 校验，解除受限 |
| `POST /auth/mfa/recovery` | 登录 | 恢复码校验并消费，解除受限 |

### 3.2 用户端（29）

- **总览**：`GET /user/overview`（销售线程 + 客服会话 + 最近 5 条公告）。
- **销售（7）**：`GET/POST /user/sales/threads`、`GET/POST /sales/threads/{id}/messages`、`GET /sales/threads/{id}/state`、`POST /sales/threads/{id}/handoff`、`POST /sales/threads/{id}/images`。
- **客服（10）**：`GET/POST /user/service/sessions`、`GET/POST /service/sessions/{id}/messages`、`POST /service/sessions/{id}/close`、`POST /service/sessions/{id}/handoff`、`POST /service/sessions/{id}/handoff/cancel`、`POST /service/sessions/{id}/images`、`GET/POST /service/sessions/{id}/csat`、`GET /service/sessions/{id}/offline`、`POST /service/sessions/{id}/offline/ack`。
- **工单与公告（5）**：`GET/POST /user/tickets`、`GET /user/tickets/{id}`、`POST /user/tickets/{id}/comments`、`GET /user/notices`。
- **反馈（1）**：`POST /user/feedback`。
- **消息中心（6）**：`GET /user/messages`（支持 `category` / `before` / `paged` 游标分页）、`POST /user/messages/{id}/read`（标记已读，非本人消息 404）、`GET /user/messages/hot-products`（当前生效的昨日热销榜）、`GET /user/messages/summary`（三类会话未读聚合与最后一条预览）、`POST /user/messages/read-all`（按类全部已读）、`POST /user/sales/threads/{id}/read` 与 `POST /user/service/sessions/{id}/read`（会话已读游标）。

所有销售/客服端点先校验 `thread_id == customer:{account.id}` 或会话归属；图片端点用 `UploadFile` + `Form`，经 `read_upload_limited` + `save_upload_image` 落盘后统一调用 `execute_tool("analyze_image")`，视觉模型不可用时降级保留图片消息并注入提示。

### 3.3 客服端（26）

- **任务（5）**：`GET /agent/inbox`、`GET /agent/tasks/{id}`、`POST /tasks/{id}/accept|decline|transfer|resolve`。
- **会话消息（4）**：`GET/POST /agent/sessions/{id}/messages`、`GET/POST /agent/sales/threads/{id}/messages`。
- **队列与在线（2）**：`GET /agent/queue`、`GET /agent/online-agents`。
- **客户与商品（5）**：`GET /agent/customers/{id}`、`/orders`、`/cart`、`GET /agent/products/search`、`GET /agent/products/{id}`。
- **工单（3）**：`GET /agent/tickets`、`PATCH /agent/tickets/{id}`、`POST /agent/tickets/{id}/comments`。
- **绩效与状态（4）**：`GET /agent/performance`、`POST /agent/presence`、`POST /agent/heartbeat`、`GET /agent/quick-replies`。
- **笔记（2）**：`GET/POST /agent/notes`。

### 3.4 审核员端（11）

候选列表/详情/认领/释放/通过/驳回、质检样本列表与结论、线程消息、历史、统计。所有读取端点用 `mask_contacts=True`，对手机号/邮箱做掩码；`threads/{id}` 只有该线程存在候选记录时才放行。

### 3.5 管理端（194，含商城 19）

| 分组 | 代表端点 | 关键依赖 |
| --- | --- | --- |
| 账号与角色（10） | `GET/POST /admin/accounts`、`PATCH/DELETE /accounts/{id}`、`enable/disable/reset-password/logout-all`、`GET/POST /roles`、`GET /permissions`、`PUT /roles/{code}/permissions` | `account:manage` / `role:manage`；动态权限只写库不生效（SB-08） |
| 客户与拉黑（4） | `POST /customers/{id}/reveal-contact`、`blacklist/unblacklist`、`GET /accounts/{id}` | 解密必须填原因并写审计 |
| 会话与代发（8） | `GET /conversations`、销售线程/客服会话详情、`force-close`、`return-ai`、`transfer`、双域代发、阶段查询/跳转 | `monitor:read` / `service:session.*` / `sales:thread.*` |
| 候选（5） | `GET /candidates`、详情、`approve/reject/recall` | `candidate:*`；撤回不改候选状态（SB-14） |
| 转人工与分配（8） | `GET /handoff/tasks`、详情、改派、`GET /assignments`、`stats/load/strategy`、`PUT strategy`、`reassign` | 策略乐观锁 |
| 工单与 CSAT（8） | `GET/POST /tickets`、`sla-breaches`、详情/更新/分派/评论、`csat/summary|responses|agents/stats` | SLA 只查询不告警 |
| 公告（3） | `GET/POST /notices`、`revoke` | 广播 `notice` |
| 知识库（15） | 文档列表/上传/文件上传/详情/内容/重解析/摄入任务/重试/图谱构建与状态/统计/以文搜图/删除/健康/检索 | 全部捕获 `ExternalRagError` 并映射 501/503/502/404 |
| 评测（8） | `POST /eval/judge`、`results/scenes/cases/history`、`POST /eval/cases`、`PUT /eval/cases/{id}`、`POST /eval/runs`、`GET /eval/runs/{id}` | 批量运行口径见 [10 篇](./10-evaluation-and-quality.md) |
| 合规（6） | `POST /compliance/reviews`、`/sync`、列表/详情/统计/规则 | 两个 POST 实现相同 |
| 审计与隐私（4） | `GET /audit/logs|stats`、`GET /privacy/export`、`POST /privacy/erase` | 擦除范围有限 |
| 配置与监控（12） | `GET/PUT /configs`、`monitor/dashboard|online-agents|sessions`、`monitor/sessions/{id}/messages` | 配置值展示时敏感项打码 |
| 报表（5） | `period/funnel/trend/snapshot/export` | 导出 CSV 仅 dashboard 数值字段 |
| 工具与运行态（5） | `GET /tools`、`POST /tools/{name}/invoke`、`GET /runtime`、`/llm/health|usage`、`POST /llm/test` | 工具执行统一走 `execute_tool` |
| 记忆与回放（6） | `GET /memory/timeline|recall|query|facts`、`POST /memory/facts`、`GET /replay/traces`、`/steps` | 只读旧事实表；回放不执行动作 |
| 商城运营（19） | `GET/POST /admin/mall/products`、`GET/PATCH/DELETE /products/{id}`、`POST /products/{id}/publish`、`POST /products/{id}/skus`、`GET/PATCH/DELETE /mall/skus[/{id}]`、`POST /mall/skus/{id}/stock`、`GET /mall/orders`、详情、`ship|cancel|refund`、`GET /mall/stats` | `mall:*` 权限码；详见 3.6 节 |

### 3.6 商城域（94）

商城是独立业务域，用户端与管理端端点全部挂在 `/api/v1/mall/**` 与 `/api/v1/admin/mall/**` 下，权限码用 `mall:` 前缀（复用 `user` / `admin` 两个既有角色，不新增角色）。用户端 45 个操作 = 原 28 个 + P0 联动 3 个（评价创建/列表/有用）+ P1 四个 8 个（收藏 2 / 足迹 1 / 秒杀 2 / 积分 2）+ P2/P3 6 个（物流 1 / 售后 3 / 库存预占 1）；管理端 49 个 = 原 34 个 + 评价审核 2 + 秒杀 6 + 售后 3 + 积分配置 2 + 营销开关 2。

**用户端（45）**：在商品/购物车/订单/余额基础上，按批次新增：
- 二期：`GET /mall/categories/tree`、`GET /mall/banners`、`GET /mall/recommends`；`GET /mall/coupons`、`GET /mall/coupons/mine`、`POST /mall/coupons/{id}/claim`；`POST /mall/checkout/preview`、`GET/POST /mall/addresses`、`PATCH/DELETE /mall/addresses/{id}`；`POST /mall/cart/select-all`、`DELETE /mall/cart/invalid`；
- P0：`POST /mall/orders/{id}/reviews`（按明细评价）、`GET /mall/products/{id}/reviews`（评价列表含评分分布）、`POST /mall/reviews/{id}/helpful`；
- P1：`POST/DELETE /mall/products/{id}/favorite`（幂等收藏）、`GET /mall/favorites`、`GET /mall/browse-history`（Redis 足迹）、`GET /mall/seckill/sessions`、`POST /mall/seckill/orders`（秒杀下单，券互斥）、`GET /mall/points`、`GET /mall/points/flows`；
- P2/P3：`GET /mall/orders/{id}/logistics`（轨迹）、`POST /mall/orders/{id}/refund-requests`、`GET /mall/refund-requests`、`POST /mall/refund-requests/{id}/cancel`、`POST /mall/stock-hold`（预占）、`POST /mall/payments/callback`（免登录验签回调，CSRF 白名单）。

原核心端点：

| 方法与路径 | 权限 | 行为 |
| --- | --- | --- |
| `GET /mall/products` | `mall:product.read` | 商品列表：关键字 / 类目 / 交付类型 / 排序 / 分页；每项附在售规格摘要 |
| `GET /mall/products/{id}` | `mall:product.read` | 商品详情：含完整在售规格列表；每次访问浏览量 +1（带 `view_token` 时按令牌幂等，同一令牌只计一次） |
| `GET /mall/categories` | `mall:product.read` | 类目聚合（在售商品按类目计数） |
| `GET /mall/cart` | `mall:cart.write` | 购物车：含选中项小计与选中金额 |
| `POST /mall/cart` | `mall:cart.write` | 加购：同 `(account_id, sku_id)` 累加数量而非新增行 |
| `PATCH /mall/cart/{id}` | `mall:cart.write` | 改数量 / 改选中态 |
| `DELETE /mall/cart/{id}` | `mall:cart.write` | 删除购物车行 |
| `POST /mall/orders` | `mall:order.create` | 下单：幂等键 `account_id:request_id`，事务内扣库存 → 写单 → 写明细；实物商品缺收货信息 422 |
| `GET /mall/orders` | `mall:order.read.own` | 我的订单（按状态筛选 + 分页） |
| `GET /mall/orders/{id}` | `mall:order.read.own` | 订单详情：含明细快照 |
| `POST /mall/orders/{id}/pay` | `mall:order.pay` | 支付：幂等键 `order_id:method`；虚拟商品支付即完成，实物商品转已支付待发货 |
| `POST /mall/orders/{id}/cancel` | `mall:order.cancel` | 取消订单：仅待支付可取消，取消即回补库存 |
| `POST /mall/orders/{id}/confirm` | `mall:order.confirm` | 确认收货：已发货 → 已完成 |
| `GET /mall/balance` | `mall:balance.read` | 余额钱包查询 |
| `POST /mall/balance/recharge` | `mall:balance.recharge` | 演示充值：生产环境 403 拒绝 |

**管理端（49）**：在原商品/规格/订单/看板/热销与二期运营操作（类目树、Banner、推荐池、优惠券、大促推送）基础上新增：评价审核 2（`GET /admin/mall/reviews`、`POST /admin/mall/reviews/{id}/moderate`）；秒杀 6（场次 CRUD + 场次商品增改删）；售后 3（`GET /admin/mall/refund-requests`、`POST .../review`、`POST .../receipt`）；积分配置 2 与营销自动化开关 2（SystemConfig `mall_points` / `mall_remind`）。

原核心端点：

| 方法与路径 | 权限 | 行为 |
| --- | --- | --- |
| `GET /admin/mall/products` | `mall:product.manage` | 商品列表（含草稿与下架）；支持按浏览量排序 |
| `POST /admin/mall/products` | `mall:product.manage` | 新建商品：可同时创建多个规格 |
| `GET /admin/mall/products/{id}` | `mall:product.manage` | 商品详情：返回全部状态的规格明细；**不计数浏览量** |
| `PATCH /admin/mall/products/{id}` | `mall:product.manage` | 改商品字段 |
| `DELETE /admin/mall/products/{id}` | `mall:product.manage` | 删除商品：连带删除规格与购物车行；有成交记录返回 409 `MALL_PRODUCT_HAS_ORDERS`，应改用下架 |
| `POST /admin/mall/products/{id}/publish` | `mall:product.manage` | 上架 / 下架 / 转草稿；上架前过合规复核，命中 block 拒绝 |
| `POST /admin/mall/products/{id}/skus` | `mall:product.manage` | 新增商品规格；规格编码重复返回 409 `MALL_SKU_CODE_DUPLICATED` |
| `GET /admin/mall/skus` | `mall:product.manage` | 规格列表（可按 `product_id` 过滤） |
| `PATCH /admin/mall/skus/{id}` | `mall:product.manage` | 修改规格（编码 / 文案 / 价 / 库存 / 状态 / 排序） |
| `DELETE /admin/mall/skus/{id}` | `mall:product.manage` | 删除规格：连带清理购物车行；有成交记录返回 409 `MALL_SKU_HAS_SALES`，应改用下架 |
| `POST /admin/mall/skus/{id}/stock` | `mall:stock.manage` | 库存增减：`delta` 为 0 报 422，减到负数报 409 |
| `GET /admin/mall/orders` | `mall:order.read.all` | 全部订单（非本人过滤） |
| `GET /admin/mall/orders/{id}` | `mall:order.read.all` | 订单详情 |
| `POST /admin/mall/orders/{id}/ship` | `mall:order.fulfill` | 发货：写 `logistics_no` 与 `shipped_at` |
| `POST /admin/mall/orders/{id}/cancel` | `mall:order.fulfill` | 管理员取消：跳过本人归属校验，回补库存 |
| `POST /admin/mall/orders/{id}/refund` | `mall:order.refund` | 退款：未发货回补库存，已发货不回补（货已发出） |
| `GET /admin/mall/stats` | `mall:stats.read` | 交易看板：订单量 / 成交额 / 客单价 / 分类分布 |
| `GET /admin/mall/messages/hot-products` | `mall:product.manage` | 查看当前生效的昨日热销榜 |
| `POST /admin/mall/messages/hot-products/run` | `mall:product.manage` | 手动生成并推送昨日热销榜；同日幂等，`force` 可强制重推 |

**状态机**：`created → paid → shipped → completed`；`created → cancelled`；`paid|shipped|completed → refunded`。非法迁移统一 409 `MALL_ORDER_INVALID_TRANSITION`。

**支付通道**：`mock`（模拟支付，立即到账）、`balance`（余额扣款，余额不足 409 `MALL_BALANCE_NOT_ENOUGH`）、`cod`（货到付款）、`wechat` / `alipay`（沙箱异步渠道：写 pending 流水，经 `POST /mall/payments/callback` HMAC-SHA256 验签后结算；坏签名 403 `MALL_PAYMENT_SIGN_INVALID`，重复回调幂等）。

**新错误码**（2026-12-24 批次）：`MALL_REVIEW_DUPLICATE`、`MALL_ORDER_NOT_REVIEWABLE`、`MALL_SECKILL_*`（SESSION_NOT_FOUND / ITEM_DUPLICATE / ITEM_SOLD / NOT_LIVE / NO_COUPON）、`MALL_POINTS_*`（DISABLED / NOT_ENOUGH）、`MALL_REFUND_*`（NOT_FOUND / NOT_ALLOWED / AMOUNT_EXCEEDED / INVALID_TRANSITION）、`MALL_PAYMENT_SIGN_INVALID`、`MALL_PAYMENT_NOT_FOUND / INVALID`、`MALL_CATEGORY_*` 等沿用既有前缀。

**双域联动端点**：`POST /user/sales/threads/{id}/quick-order`（对话式下单，权限 `mall:order.create`，越权 403，订单卡回写销售会话）。

### 3.7 系统模块（17）

- **公开**：`GET /health/live`、`/health/ready`、`/health`、`/metrics`、`/`、`POST /api/v1/observability/client-errors`、`/web-vitals`、`POST /api/v1/widget/sessions`、`GET/POST /api/v1/widget/sessions/{id}/messages`、`POST /api/v1/webhooks/channels/email`。
- **内部令牌**：`GET /internal/runtime`、`/internal/queues`、`POST /internal/queues/{name}/dlq/replay`、`POST /internal/handoff/timeout-scan`、`/internal/candidates/expire-scan`、`/internal/offline/replay`。
- `dlq/replay` 会真实调用队列补投逻辑（按 ZSet 分数从低到高取排队任务并尝试分配），返回实际分配条数；队列名为 `default` 或 `dlq` 之外时恒返回 0。

### 3.8 接口鉴权决策链

```mermaid
flowchart TB
    R["进入受保护接口"] --> W{"是否内部运维接口？"}
    W -->|是| IT{"X-Internal-Token 匹配？"}
    IT -->|否| E401["401 拒绝"]
    IT -->|是| H["执行处理器"]
    W -->|否| S{"Redis 会话有效？"}
    S -->|否| E401
    S -->|是| M{"restricted=true？"}
    M -->|是且非 MFA 路径| E403["401 AUTH_MFA_REQUIRED"]
    M -->|否| C{"非 GET 请求？"}
    C -->|是| CS{"CSRF Token 匹配？"}
    CS -->|否| E403B["403 CSRF_INVALID"]
    C -->|否| P{"硬编码 RBAC 权限匹配？"}
    CS -->|是| P
    P -->|否| E403C["403 FORBIDDEN"]
    P -->|是| H
```

---

## 四、WebSocket 协议（`/ws`）

### 4.1 建连与统一信封

- **URL**：`/ws?app={user|agent|reviewer|admin}&ticket={optional}`。
- **握手 `ws_account`**：
  1. 按 `app` 取 Cookie 名；读 `salebot_sid_{app}`，回退 `salebot_sid`；
  2. 有 sid 则读 `auth:sid:{sid}`；`restricted=true` 直接返回 `None`；
  3. 没有 sid 或会话无 account 时，读 `ticket`，命中 `auth:ws-ticket:{ticket}` 后**读取即删**；
  4. 查 MySQL 账号，要求 `status=1`；否则 `None`。
- 失败关闭码 `4001`；成功后 `manager.connect` 注册，发 `ready(account_id, roles)`，再 `replay_for_account` 补投离线消息。
- **出站信封**：`{v:1, id:"evt_<ms_ts>", type, domain, ts, data, ref?}`；`id` 与 `ts` 都用毫秒时间戳，同毫秒多事件会重复。
- **契约偏差**：`admin.reassign_session` 手动构造的 `agent.assigned` 只有 `type/domain/data`，缺 `v/id/ts`。

```mermaid
sequenceDiagram
    autonumber
    participant C as 客户端
    participant W as /ws 路由
    participant M as 连接管理器
    participant D as 领域服务

    C->>W: 握手（app + Cookie 或 ticket）
    alt 鉴权失败或 MFA 受限
        W-->>C: close 4001
    else 鉴权通过
        W->>M: 注册连接（同账号多连接并存）
        W-->>C: ready（account_id + roles）
        W->>D: 补投离线 pending 消息
        D-->>C: message.final（带 offline_id）
        loop 消息交互
            C->>W: ping / message.send / handoff.request
            W-->>C: pong / ack / typing / message.delta / message.final
        end
    end
```

### 4.2 入站事件（15 种）逐条处理

| 事件 `type` | 读取字段 | 处理与响应 |
| --- | --- | --- |
| `ping` | — | 返回 `pong` |
| `subscribe` | `domain`, `ref` | 只回 `ready.session`，**不维护订阅过滤表**；同账号广播仍会到达 |
| `message.send`（sales） | `data.text`, `ref.request_message_id` | `send_sales_message`；回 `ack(status, candidate_id, request_message_id)`；候选状态不在 `{delivered, approved}` 时再发 `candidate.pending`（含 `rejected`） |
| `message.send`（service） | `ref.session_id` 或 `data.session_id`, `data.text` | 无会话先 `create_session`；发 `typing`；`request_service_message` 携带 `on_delta` 推 `message.delta`；回 `ack(status)`；`succeeded` 才发 `message.final`；`handoff_required` 只发 `handoff.updated` |
| `message.resume` | `ref.session_id` | 调 `session_messages(session_id, account)`，**默认按用户归属断言**；客服身份会 403；成功回 `message.final(data.messages)` |
| `handoff.request` | `domain`, `ref.thread_id/session_id` | 销售走 `create_sales_handoff`，客服走 `create_handoff`；回 `handoff.updated` |
| `handoff.cancel` | `ref.session_id` | `cancel_handoff`；回 `handoff.updated` |
| `session.close` | `ref.session_id`, `data.reason` | `close_session`；回 `session.closed` |
| `feedback.submit` | `domain`, 任意 `data` | 原样写 Mongo `message_feedback`（`account_id + data`），回 `ack(stored=True)` |
| `agent.message` | `ref.thread_id/session_id`, `data.text` | 销售/客服代发，回 `message.final(message)` |
| `agent.accept` | `ref.task_id` | `accept_task`，回 `handoff.updated`（用结果里的 domain） |
| `agent.decline` | `ref.task_id` | `decline_task`，回 `handoff.updated` |
| `agent.transfer` | `ref.task_id`, `data.target_id` | `transfer_task`，回 `handoff.updated` |
| `agent.close` | `ref.task_id`, `data.resolution` | `resolve_task`，回 `handoff.updated` |
| `review.claim` | `ref.candidate_id` | `claim_candidate`，回 `candidate.pending`（review 域） |

`else` 分支回 `error(UNKNOWN_TYPE)`。所有业务调用包在 `safe_call`：`WebSocketDisconnect` 直接抛出，其他异常转 `error(code, message)` 并返回 `None`，不中断接收循环。

### 4.3 出站事件（25 种）

| 分类 | 事件 |
| --- | --- |
| 连接与控制 | `ready`、`ready.session`、`pong`、`ack`、`error` |
| 流式与消息 | `typing`（`{content?}`）、`message.delta`（`{content}`）、`message.final`（`{message | messages}` + `citations` + `cards`）、`message.replaced`（撤回已推送内容）、`message.recalled`、`message.pushed`（系统推送 / 热销榜） |
| 审核与阶段 | `candidate.pending`、`review.new`、`candidate.expired`、`phase.changed` |
| 队列与会话 | `handoff.updated`、`handoff.cancelled`、`agent.assigned`、`queue.status`、`queue.timeout`、`session.closed`、`notice` |
| 运营与业务 | `sla.alert`、`sales.quote.created`、`sales.appointment.created` |

> 前端订阅情况（2026-12-19 实测）：用户端订阅 `message.final` / `message.delta` / `message.replaced` / `message.recalled` / `typing` / `handoff.updated` / `session.closed` / `phase.changed` / `candidate.pending` / `agent.assigned` / `error` / `image.analysis.completed` / `message.pushed`；客服端与审核端已接 WS（审核端不依赖 WS 包）；管理端 Dashboard 用通配订阅显示最后一条事件类型。

---

## 五、维护触发

- 新增路由模块、调整权限点、修改响应信封或错误码。
- 增删 WS 入站/出站事件，或修复统一信封字段缺失、`message.resume` 客服身份断言问题。
