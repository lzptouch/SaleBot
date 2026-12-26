# 商城丰富化与三类消息中心：现状分析与代码修改计划

> **文档性质**：需求分析与实施计划（**P0 已于 2026-12-19 落地并通过测试**，P1 秒杀/评价/收藏待后续迭代）
> **事实基准**：2026-12-19 当前工作区代码（商城域首期已上线）
> **表达纪律**：正文只写模块名、组件名、类/函数符号与稳定契约（接口 URL、配置键、表名、字段名、枚举值、WS 事件名），不写源码文件路径与行号。未来新增的 Python 文件一律以「模块名」描述（如 `modules/mall/promotion`），不虚构源码路径。
> **关联现状文档**：[18-商城域](../analysis/18-mall-domain.md)、[03-接口清单与契约](../analysis/03-api-inventory-and-contracts.md)、[12-数据模型与存储](../analysis/12-data-model-and-storage.md)、[04-会话编排与主链路](../analysis/04-conversation-orchestration.md)

---

## 一、需求解读与现状差距分析

### 1.1 原始需求拆解

| 编号 | 原始诉求 | 目标拆解 | 交付物 |
|---|---|---|---|
| R1 | 优化商城功能，界面内容更加丰富，参考开源商城项目 | 补齐商城首页运营位（轮播图、多级类目、热销/秒杀专区）、营销能力（优惠券、满减、限时大促）、商品详情（图集、规格平铺、评价）、结算体验（地址簿、优惠试算、订单售后入口）与管理端运营配置 | 后端营销与目录模型 + 用户端商城 6 页升级 + 管理端运营页 |
| R2 | 用户消息分为三类：① 系统消息（系统推送）；② 优惠大促/热销商品推送 + 用户与销售的会话；③ 售后客服消息 | 将当前纵向堆叠的「消息中心」升级为「左侧三类会话导航 + 右侧内容区」的 IM 布局，支持未读角标、全局侧栏红点与实时推送 | 统一用户收件箱 + 会话未读聚合 + 用户端消息页重构 + 管理端定向推送 |

### 1.2 开源商城对标与取舍

参考主流开源商城的领域设计与前台交互（只借鉴模型与交互，不引入其技术栈与重型依赖）：

| 参考项目 | 可借鉴点 | SaleBot 取舍 |
|---|---|---|
| `newbee-mall`（新蜂商城） | 首页轮播图 + 分类导航 + 热销/新品专区 + 购物车/订单轻量闭环 | **优先借鉴**。结构轻，与 SaleBot 自研 `@salebot/ui` 匹配，不引入 SSR 或 SEO 重型方案 |
| `macrozheng/mall` | 清晰的 SPU/SKU、优惠券（满减/折扣、适用范围）、订单金额拆分（商品总额、优惠、实付） | **优先借鉴**。直接复用到结算计价与订单快照 |
| `CRMEB` | 二级/三级类目树、商品图集与参数表、领券中心、限时秒杀、确认收货后评价、首页组件化运营位 | **分期借鉴**。P0 做二级类目、轮播图、优惠券、评价；P1 做秒杀倒计时与地址簿；不做可视化拖拽装修 |
| `lilishop` | 大促活动与日常库存隔离、平台主动营销推送 | **借鉴思路**。秒杀用独立活动库存，避免污染日常 SKU 库存；不做 B2B2C 多商户结算 |

**明确不做的重功能（避免范围失控）**：多商户入驻与分账、拼团/砍价/分销裂变、积分签到、直播带货、首页可视化拖拽装修、真实微信/支付宝支付网关（沿用现有 `mock / balance / cod` 三通道，修复退款闭环即可）。

### 1.3 当前代码事实基线

| 维度 | 现状（已实现） | 主要缺口 |
|---|---|---|
| 商城后端 | `modules/mall` 下 11 个模块；7 张商城核心表（`product / product_sku / cart_item / order / order_item / payment / account_balance`）+ `user_message`；用户端 15 个操作、管理端 19 个操作 | 无多级类目表、无 Banner/运营位表、无优惠券/秒杀/评价/地址簿；`refund` 只改订单状态，不退余额也不调渠道退款 |
| 商城前端 | 用户端 `/mall` 下 6 个页面（首页、详情、购物车、结算、订单列表、订单详情）；管理端 3 个页面（看板、商品库存、订单履约） | 首页只有「搜索 + 单级类目下拉 + 排序 + 三列网格」；详情页单图 + 下拉选规格；购物车无缩略图；订单列表无图无分页；待支付继续支付写死 `mock` |
| 消息与公告 | `user_message`（按用户存储、带 `read_at` 与 `payload`，当前仅每日热销榜在用）；`system_notice`（全站公告，无已读状态）；销售会话在 MongoDB（单用户单线程），客服会话在 MySQL（单用户多会话） | 下单/支付/发货/退款等系统事件未写入 `user_message`；全站公告与用户消息割裂；无统一未读聚合接口；侧栏无未读红点 |
| 消息中心前端 | `MessagesPage` 纵向堆叠「系统推送（热销榜）+ 我的消息 + 会话（销售/客服按钮切换）」；复用 `SalesConversation` / `ServiceConversation` | 不是三会话 IM 布局；`MessagesPage`、`SalesConversation`、`ServiceConversation` 各自 `new SaleBotSocket()`；用户端无人订阅 WS `notice`；客服会话列表只有 ID 后 10 位，无消息摘要与未读数 |
| 种子数据 | 4 个 SaaS 演示商品（专业版/标准版/企业版/话术训练包），1 条已支付订单，1 条购物车 | 所有商品无 `image_url / gallery / subtitle / detail`，无实物商品，无类目树、Banner、优惠券、公告与消息演示数据 |

### 1.4 既有交互与一致性缺陷（本次顺带修复）

1. **列表页加购默认取首个 SKU**：`MallHomePage` 直接取 `skus[0]`，多规格商品无法选规格。
2. **实物商品「立即购买」必报 422**：`MallProductDetailPage` 未填收货地址直接下单，实物商品被后端校验拒绝。
3. **管理端退款不退钱**：`refund_order` 仅迁移订单状态为 `refunded`，余额支付未原路退回 `account_balance`，也无退款流水。
4. **全局时间基准纪律**：新增时间字段必须沿用既有 UTC 统一基准（引擎与迁移固定 `+00:00`，序列化带 `+00:00`），禁止回退到本地时区混写。

---

## 二、总体架构与领域边界

### 2.1 与既有架构决策的关系（重要）

首期商城实施时确立了「**商城是一个单独的普通商城，与销售过程、客服过程零业务耦合**」的原则。本次升级严格遵守该边界，仅做两处澄清：

- **消息中心的「优惠大促 + 销售会话」同栏是 UI 信息架构聚合**，不代表商城域反向调用销售域的阶段机或报价转订单。销售报价单仍停留在原状态，不强制生成商城订单。
- **售后客服会话关联订单卡片**属于客服域读取订单只读快照（生成包含 `order_no / title / amount` 的结构化卡片写入客服消息），商城下单与履约链路不依赖客服域。若团队希望连「订单卡片进客服」也去掉，可降级为纯文本跳转，不影响主方案。

### 2.2 目标架构图

```mermaid
flowchart TB
    subgraph Admin["管理端 / 客服端"]
        A1["商城运营：Banner / 类目 / 优惠券 / 大促"]
        A2["消息运营：定向优惠推送 / 全站公告"]
        A3["客服坐席：售后会话处理"]
    end

    subgraph Backend["FastAPI 后端"]
        M1["modules/mall/catalog：类目与商品读模型"]
        M2["modules/mall/promotion：Banner / 优惠券 / 大促"]
        M3["modules/mall/checkout：统一计价与下单"]
        M4["modules/mall/notify：系统与优惠消息扇出"]
        M5["platform/operations：全站公告"]
        M6["modules/sales + modules/service：双会话栈"]
        WS["shared/ws：统一 /ws 推送"]
    end

    subgraph DB["存储层"]
        D1[("MySQL：商城 7 表 + 营销新表 + user_message")]
        D2[("MongoDB：销售会话与消息")]
        D3[("Redis：幂等键 / 限流 / 热销缓存")]
    end

    subgraph UserWeb["用户端 user-web"]
        U1["商城首页：类目树 + 轮播 + 秒杀 + 推荐流"]
        U2["详情 / 购物车 / 结算 / 订单"]
        U3["消息中心：系统消息 | 优惠大促与销售 | 售后客服"]
        U4["UserLayout 全局实时连接 + 未读角标"]
    end

    A1 --> M1
    A1 --> M2
    A2 --> M4
    A2 --> M5
    U1 --> M1
    U1 --> M2
    U2 --> M3
    U3 --> M4
    U3 --> M6
    M3 --> M4
    M4 --> D1
    M5 --> M4
    M4 --> WS
    M6 --> WS
    WS --> U4
    U4 --> U3
```

### 2.3 分期交付策略

| 阶段 | 范围 | 目标 |
|---|---|---|
| **P0（本次主体）** | 二级类目树、首页轮播 Banner、热销/推荐专区、优惠券（满减/折扣 + 领券中心 + 结算抵扣）、商品图集与规格平铺、列表选规格弹窗、地址簿、订单退款退余额、**消息中心三类会话 + 未读角标 + 全局 WS 单连接** | 商城界面显著丰富，消息页形成三类会话闭环 |
| **P1（紧随迭代）** | 限时秒杀/大促场次（独立活动库存 + 倒计时）、商品评价与收藏、订单详情一键发起售后并附带订单卡片、种子数据图文化 | 补齐大促氛围与交易信任要素 |
| **P2（暂缓）** | 真实支付网关与回调对账、物流轨迹查询、个性化推荐算法 | 依赖外部商户资质或算法基础设施，本期不做 |

---

## 三、需求一详细设计：商城功能与界面丰富化

### 3.1 数据模型变更（就地演进 + 新增营销表）

沿用既有规范：无外键约束、主键 `gen_id(prefix)`、金额统一 `DECIMAL(12,2)`、时间统一 UTC 基准、新表在 `bootstrap/models` 注册并编写幂等 Alembic 迁移（当前 head 为 `b3c4d5e6f7a8`）。

#### 新增表清单

| 表名 | 主键前缀 | 关键字段 | 说明 |
|---|---|---|---|
| `mall_category` | `mcat_` | `parent_id`(默认 `""`), `name`(64), `icon`(255), `sort_order`(int), `status`(16: `on`/`off`) | 二级类目树；`product` 新增 `category_id` 索引列，原 `category` 字符串保留作冗余展示与兼容回退 |
| `mall_banner` | `bnr_` | `title`(128), `image_url`(512), `link_type`(16: `product`/`category`/`activity`/`url`), `link_value`(255), `sort_order`(int), `status`(16), `starts_at`, `ends_at` | 首页轮播与广告位；仅返回时间窗内且 `on` 的记录 |
| `mall_recommend` | `mrec_` | `pool`(32: `featured`/`new`/`hot`/`seckill`), `product_id`(index), `sort_order`(int), `status`(16) | 运营推荐商品池；唯一约束 `(pool, product_id)`；为空时回退到热销算法 |
| `mall_coupon` | `cpn_` | `title`(128), `type`(16: `cash`/`discount`), `threshold_amount`(DECIMAL), `discount_amount`(DECIMAL), `discount_rate`(DECIMAL 4,3 如 0.900), `total_quantity`(int), `claimed_quantity`(int), `per_user_limit`(int), `valid_type`(16: `fixed`/`relative`), `starts_at`, `ends_at`, `valid_days`(int), `scope_type`(16: `all`/`category`/`product`), `scope_ids`(JSON), `status`(16) | 优惠券模板；`claimed_quantity` 用条件 UPDATE 防超领 |
| `mall_user_coupon` | `ucpn_` | `coupon_id`(index), `account_id`(index), `status`(16: `unused`/`locked`/`used`/`expired`), `order_id`(64), `claimed_at`, `expire_at`, `used_at` | 用户领券记录；下单锁定为 `locked`，支付成功转 `used`，订单取消释放回 `unused` |
| `mall_address` | `addr_` | `account_id`(index), `receiver_name`(64), `receiver_phone`(32), `region`(128), `detail`(255), `is_default`(bool) | 收货地址簿；每用户最多 20 条，设默认时清除同用户其他默认标记 |
| `mall_seckill_activity`（P1） | `msa_` | `title`(128), `starts_at`, `ends_at`, `status`(16), `banner_id`(64) | 限时大促/秒杀场次 |
| `mall_seckill_item`（P1） | `msi_` | `activity_id`(index), `sku_id`(index), `activity_price`(DECIMAL), `activity_stock`(int), `sold`(int), `limit_per_user`(int) | 独立活动库存，扣减用 `WHERE activity_stock >= n` 条件 UPDATE |
| `mall_review`（P1） | `mrv_` | `product_id`(index), `sku_id`, `order_id`(unique), `account_id`(index), `rating`(int 1~5), `content`(Text), `images`(JSON), `status`(16: `published`/`hidden`) | 确认收货后可评价，一单一评；冗余 `display_name` 脱敏展示 |

#### 既有表加列

| 表 | 新增列 | 说明 |
|---|---|---|
| `product` | `category_id`(VARCHAR 64, 默认 `""`, index) | 关联二级类目；为空时回退按 `category` 字符串过滤 |
| `order` | `user_coupon_id`(64, 默认 `""`), `discount_amount`(DECIMAL(12,2), 默认 0), `activity_id`(64, 默认 `""`), `address_id`(64, 默认 `""`) | 金额恒等式：`pay_amount = total_amount - discount_amount`（实付不小于 0.01，0 元单走直接完成） |

### 3.2 统一计价与库存一致性（核心机制）

**为什么必须做统一计价函数**：如果前端结算页自己算一遍优惠、后端下单再算一遍，浮点精度、券门槛和秒杀价叠加规则很容易出现「页面显示 80，实扣 90」。

1. 在 `modules/mall/pricing` 提供唯一入口 `quote_order(account_id, items, user_coupon_id, now)`：
   - 第一步：按 SKU 真实价或有效秒杀价计算 `total_amount`（秒杀价不可与优惠券叠加，或按运营配置互斥，首期建议**秒杀与券互斥**）。
   - 第二步：校验 `mall_user_coupon` 归属、状态为 `unused`、未过期，且商品命中 `scope_type` 范围；按 `cash`（满 `threshold_amount` 减 `discount_amount`）或 `discount`（折后价 = `total_amount * discount_rate`，四舍五入到分）计算 `discount_amount`。
   - 第三步：返回 `{total_amount, discount_amount, pay_amount, coupon_snapshot}`。
2. **结算预览接口** `POST /api/v1/mall/checkout/preview` 与 **创建订单** `POST /api/v1/mall/orders` 调用同一个 `quote_order`，前端只负责展示，不信任前端传过来的金额。
3. **锁券与回滚**：
   - 下单事务内：`unused → locked`（条件 UPDATE 防一券多用），订单写入 `user_coupon_id` 与 `discount_amount`。
   - 支付成功：`locked → used`；取消/超时取消：`locked → unused`；已支付订单全额退款：优惠券默认**不退回**（或按券模板配置，首期统一不退回并在前端提示）。
4. **余额退款闭环**：管理端执行 `refund` 时，若 `order.pay_method == "balance"` 且存在成功支付流水，则在同一事务内将 `pay_amount` 退回 `account_balance.balance`（`total_recharge` 不变），并在 `payment` 表写入 `status="refunded"`、`refunded_at=utcnow()`；`mock` 通道仅标记退款状态，`cod` 未收款直接关闭。

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端结算页
    participant Q as modules/mall/pricing
    participant C as modules/mall/checkout
    participant DB as MySQL

    U->>Q: POST /mall/checkout/preview（items, user_coupon_id）
    Q->>DB: 查 SKU 价格 / 活动价 / 用户券状态
    Q-->>U: 返回总额、优惠额、实付金额
    U->>C: POST /mall/orders（同参 + request_id）
    C->>Q: 复用 quote_order 重算金额
    C->>DB: 条件 UPDATE 扣 SKU 库存
    C->>DB: 条件 UPDATE 锁券（unused → locked）
    C->>DB: 写 order（含 discount_amount）并清购物车
    C-->>U: 返回订单详情
```

### 3.3 后端 API 变更清单

#### 用户端 `/api/v1/mall` 新增/调整

| 方法 + 路径 | 权限码 | 功能说明 |
|---|---|---|
| `GET /categories/tree` | `mall:product.read` | 返回二级类目树（含各节点在售商品数） |
| `GET /banners` | `mall:product.read` | 当前生效的首页轮播图列表 |
| `GET /recommends?pool=` | `mall:product.read` | 运营推荐商品池（空则回退热销榜） |
| `GET /coupons` | `mall:coupon.read` | 可领取优惠券列表（附当前用户已领数量） |
| `GET /coupons/mine?status=` | `mall:coupon.read` | 我的优惠券（未使用/已使用/已过期） |
| `POST /coupons/{coupon_id}/claim` | `mall:coupon.claim` | 领取优惠券（条件 UPDATE 防超发，校验每人限领） |
| `POST /checkout/preview` | `mall:order.create` | 结算试算：返回商品清单、总额、可用券列表、抵扣额与实付额 |
| `GET /addresses` / `POST /addresses` | `mall:address.read` / `mall:address.write` | 地址簿查询与新增 |
| `PATCH /addresses/{id}` / `DELETE /addresses/{id}` | `mall:address.write` | 修改地址、设为默认、删除地址 |
| `GET /seckill/current`（P1） | `mall:product.read` | 当前进行中的大促场次与活动商品 |
| `GET /products/{id}/reviews`（P1） | `mall:product.read` | 商品评价列表与好评率 |
| `POST /orders/{order_id}/review`（P1） | `mall:review.create` | 确认收货后提交评价 |

> 权限码同步登记到 `bootstrap/lifespan` 的权限字典与 `user` 角色，不新增角色。

#### 管理端 `/api/v1/admin/mall` 新增

| 方法 + 路径 | 功能说明 |
|---|---|
| `GET / POST / PATCH / DELETE /categories*` | 类目树维护（有子类目或绑定商品时禁止删除，仅可停用） |
| `GET / POST / PATCH / DELETE /banners*` | Banner 增删改、排序与上下线 |
| `GET / POST / DELETE /recommends*` | 推荐池配置 |
| `GET / POST / PATCH /coupons*` | 优惠券模板创建、停用、发放数据查看 |
| `POST /coupons/{id}/grant` | 按账号或全量用户定向发券（联动优惠消息推送） |
| `GET / POST / PATCH /seckill*`（P1） | 大促场次与活动 SKU 配置 |
| `POST /orders/{id}/refund`（改造） | 增加余额原路退回与退款流水 |

### 3.4 前端界面改造（用户端 `user-web`）

#### 商城首页 `/mall` 重构（信息密度升级）

```text
┌──────────────────────────────────────────────────────────────────┐
│  搜索框（热门搜索词）          [优惠券] [我的订单] [购物车(3)]     │
├────────────┬──────────────────────────────────┬──────────────────┤
│ 全部类目   │  Banner 轮播图（自动播放/指示器） │  我的购物卡      │
│ ▸ 软件会员 │  点击进入商品 / 类目 / 大促活动   │  余额：¥xxx      │
│ ▸ 实物周边 │                                    │  优惠券：x 张    │
│ ▸ 企业服务 │  金刚区：热销榜 | 领券中心 | 新品  │  待付款 / 待收货 │
├────────────┴──────────────────────────────────┴──────────────────┤
│  限时大促（倒计时 + 横向活动卡片，P1） / 每日热销 TOP5              │
├──────────────────────────────────────────────────────────────────┤
│  分类 Tab（全部 / 会员 / 周边 / 服务） + 价格区间筛选 + 排序        │
│  ┌──────┐ ┌──────┐ ┌──────┐ ┌──────┐                            │
│  │商品卡 │ │商品卡 │ │商品卡 │ │商品卡 │  4 列响应式网格            │
│  │券后价 │ │销量  │ │加购  │ │收藏  │  多规格点击弹出选规格弹窗    │
│  └──────┘ └──────┘ └──────┘ └──────┘                            │
└──────────────────────────────────────────────────────────────────┘
```

- 新增组件：`MallHeroSection`（类目树 + Banner 轮播 + 购物卡）、`MallBannerCarousel`（纯 React Hook 实现定时切换，不引入轮播库）、`MallQuickNav`、`MallCouponStrip`、`MallSpecModal`（列表页选规格弹窗）、`MallProductCard`（支持缩略图占位、券后价、已售/浏览双指标、收藏按钮）。
- 全局商城工具条在 `MallLayout`（或商城各页头部）展示购物车数量角标，进入 `/mall/*` 时拉取购物车条目数。
- 无 Banner 或推荐池为空时自动隐藏对应区块，不影响原有筛选列表布局。

#### 其余 5 个用户端页面改造

| 页面 | 改造点 |
|---|---|
| 商品详情 `/mall/products/:productId` | 左侧消费 `product.gallery` 做多图缩略图切换；价格区展示秒杀价/券后价与「领券」浮层；规格由 `<select>` 改为平铺按钮（解析 SKU `spec_text` 或扩展结构化规格 JSON）；补商品参数表、评价区（P1）、相关推荐；新增「咨询客服 / 找销售聊聊」按钮（带商品名跳转消息中心） |
| 购物车 `/mall/cart` | 渲染商品缩略图与规格徽标；支持全选/单选；失效商品（下架/无库存）置灰分组并支持一键清空；底部展示预估优惠与合计 |
| 订单结算 `/mall/checkout` | 地址簿卡片选择 + 新增/编辑地址弹窗；优惠券下拉选择并实时调用 `checkout/preview`；增加「余额充值」入口（接通既有 `mallApi.recharge`）；价格明细展示「商品总额 - 优惠券 = 实付」 |
| 订单列表 `/mall/orders` | 增加商品缩略图组、订单状态中文徽标、待付款倒计时（基于 `pay_expire_at`）、完整分页器 |
| 订单详情 `/mall/orders/:orderId` | 「继续支付」支持选择 `mock / balance / cod`（余额不足时展示充值入口）；新增「申请退款/售后」按钮与「联系客服」入口（P1 携带订单号发起售后会话） |

#### 管理端 `admin-web` 新增页面

在商城菜单下新增「商城运营」与「营销中心」：
- **运营位管理**：Banner 列表（缩略图预览、跳转类型、时间窗、排序）、类目树管理、推荐池选品。
- **优惠券管理**：券模板列表（发放量/已领/已用/核销率）、新建满减/折扣券弹窗、定向发券操作。
- **商品编辑增强**：类目树级联选择、图集 URL 列表编辑、规格图片维护。
- **订单履约增强**：退款确认弹窗明确提示「余额支付将原路退回 ¥xxx 至用户钱包」。

### 3.5 种子数据丰富化

扩展 `scripts/seed`（保持幂等，仅在空表或 `--force-demo` 时写入）：
- 补充 8~12 个演示商品（含 4 个原有 SaaS 商品 + 实物周边如机械键盘/马克杯/卫衣，覆盖多 SKU 规格）。
- 为商品补齐可公开访问的占位图或本地静态图 URL、`gallery`、`subtitle`、`detail` 与参数 JSON。
- 初始化 4 个一级类目 + 8 个二级类目、3 张 Banner、3 张优惠券模板、1 条已发布公告、若干系统通知与优惠信息。

---

## 四、需求二详细设计：用户消息页三类会话

### 4.1 三类会话的信息架构（IA）

将 `MessagesPage` 从「纵向堆叠卡片」改为「左侧会话列表 + 右侧会话窗口」的双栏 IM 布局：

```text
┌────────────────────────────────────────────────────────────────────┐
│  消息中心                                    [全部已读] [刷新]      │
├──────────────────┬─────────────────────────────────────────────────┤
│ 🔍 搜索会话/消息  │  右侧内容区（随左侧选中项切换）                   │
├──────────────────┤                                                 │
│ 📢 系统消息    (3)│  ┌─ 选中「系统消息」时 ──────────────────────┐   │
│  订单已发货 · 2h  │  │ 订单支付成功通知                          │   │
├──────────────────┤  │ 订单 SO2026... 已支付 ¥699.00 [查看订单] │   │
│ 🎁 优惠大促与销售 │  └──────────────────────────────────────────┘   │
│  ├ 优惠活动    (2)│                                                 │
│  │ 昨日热销榜·1h │  ┌─ 选中「销售顾问」或「售后客服」时 ────────┐   │
│  └ 专属销售顾问   │  │ 复用 SalesConversation / ServiceConversation│ │
│     报价已更新·1d │  │ 保留阶段徽标/转人工/CSAT/图片上传等完整能力  │   │
├──────────────────┤  └──────────────────────────────────────────┘   │
│ 🎧 售后客服消息(1)│                                                 │
│  ├ 会话 a1b2...  │                                                 │
│  │ 请问如何退款·5m│                                                │
│  └ [+ 新建售后咨询]│                                                │
└──────────────────┴─────────────────────────────────────────────────┘
```

URL 查询参数约定（保持可刷新恢复与旧链接兼容）：
- `/messages?tab=system`（默认或记忆上次选中）：系统消息列表。
- `/messages?tab=promotion&view=campaigns|sales`（默认 `sales` 或按未读优先）：优惠大促与销售会话。
- `/messages?tab=service&session_id=xxx`：售后客服消息。
- 旧链接 `?tab=sales` 自动重定向到 `?tab=promotion&view=sales`。

### 4.2 统一用户收件箱：`user_message` 扩展

**设计选择：复用并扩展 `user_message`，而不是新建第三套通知表。**
现有 `user_message` 已具备 `account_id`、`kind`、`title`、`content`、`payload`、`read_at`、`published_at`，且热销榜已经在做「全量用户扇出写入 + WS 定向推送」，完全满足三类消息中的「系统通知」与「优惠活动」需求。

#### 表结构加列

- `user_message` 新增 `category`（VARCHAR 16，索引，默认 `system`）：取值 `system`（系统消息）/ `promotion`（优惠大促）/ `service`（售后客服系统提示）。
- 新增索引 `(account_id, category, read_at)`，加速分类列表与未读计数。
- 幂等防重：新增 `dedup_key`（VARCHAR 128，默认 `""`）+ 普通索引 `(account_id, dedup_key)`。对订单状态变更类消息写入 `order:{order_id}:{status}`，防止定时任务重试或重复回调导致同一事件推送多条。

#### `kind` 与 `category` 映射

| category | kind | 触发时机 | payload 关键字段 | 前端跳转 |
|---|---|---|---|---|
| `system` | `order_created` | 下单成功 | `order_id`, `order_no`, `pay_amount`, `pay_expire_at` | `/mall/orders/{id}` |
| `system` | `order_paid` | 支付成功 | `order_id`, `order_no`, `pay_amount`, `pay_method` | `/mall/orders/{id}` |
| `system` | `order_shipped` | 管理端发货 | `order_id`, `order_no`, `logistics_no` | `/mall/orders/{id}` |
| `system` | `order_cancelled` | 用户/管理员/超时取消 | `order_id`, `order_no`, `reason` | `/mall/orders/{id}` |
| `system` | `order_refunded` | 退款完成 | `order_id`, `order_no`, `refund_amount` | `/mall/orders/{id}` |
| `system` | `notice` | 管理端发布全站公告 | `notice_id`, `level` | 消息内展开或跳公告页 |
| `system` | `account_security` | 密码修改/MFA 变更（可选） | `event` | `/profile` |
| `promotion` | `hot_product` | 每日热销榜（已有） | `date`, `items[]`, `fallback` | 展开榜单卡片 / 跳商品详情 |
| `promotion` | `campaign` | 管理员定向推送大促/活动 | `activity_id`, `banner_url`, `link` | 跳活动或商城首页 |
| `promotion` | `coupon_granted` | 定向发券 / 领券成功 | `coupon_id`, `user_coupon_id`, `title`, `expire_at` | 跳领券中心/我的券 |

#### 全站公告 `system_notice` 的整合策略

当前 `system_notice` 只有全站广播（WS `notice`），无已读状态。整合方案：
- 保留 `system_notice` 作为公告主档（管理端发布/撤回不变）。
- 发布公告时，复用 `hot.py` 已有的 `_user_account_ids()` 扇出模式，为每位用户写入一条 `user_message(category="system", kind="notice", dedup_key=f"notice:{notice_id}")`。
- 撤回公告时，将该公告对应的未读 `user_message` 标记撤回或删除（避免用户点进已撤回公告）。
- 前端 `UserLayout` 的全局 WS 连接同时监听 `notice`（弹 Toast 提醒并刷新未读）与 `message.pushed`（刷新列表与角标）。

### 4.3 会话未读数体系

三类会话的未读统计口径必须统一，否则会出现「系统消息 0、销售会话 99+」的混乱。

| 会话类型 | 未读来源 | 计算方式 | 标记已读方式 |
|---|---|---|---|
| 系统消息 | `user_message`（`category="system"`） | `read_at IS NULL AND status="published"` 计数 | 单条已读（已有）+ 新增「本类全部已读」 |
| 优惠活动 | `user_message`（`category="promotion"`） | 同上 | 单条已读 + 全部已读 |
| 专属销售顾问 | MongoDB `conversations` | 新增 `user_last_read_at` 字段；统计 `sales_messages` 中 `created_at > user_last_read_at` 且 `type` 为 `ai_sent / human_sent / system` 的消息数（无会话时为 0） | 进入销售会话或拉取消息时调用 `POST /user/sales/threads/{id}/read` 更新游标 |
| 售后客服 | MySQL `service_sessions` + `service_messages` | `service_sessions` 新增 `user_last_read_seq`（默认 0）；未读数 = 该会话中 `seq > user_last_read_seq` 且 `sender_role IN ('bot','agent')` 的消息数 | 拉取会话消息或切换会话时调用 `POST /user/service/sessions/{id}/read` 更新游标 |

**新增聚合接口**：

- `GET /api/v1/user/messages/summary`
  - 返回：`{system_unread, promotion_unread, sales_unread, service_unread, total_unread, previews: [{tab, title, last_text, last_at, unread}]}`。
  - 用途：左侧三类会话的角标 + 最后一条消息摘要 + 全局侧栏「消息中心」红点（`total_unread > 0` 时显示数字或红点）。
- `POST /api/v1/user/messages/read-all`
  - 请求体：`{category: "system" | "promotion"}`，批量将该类未读 `user_message` 标记已读。

### 4.4 WebSocket 实时推送与全局单连接治理

**现状问题**：`MessagesPage`、`SalesConversation`、`ServiceConversation` 各自实例化 `SaleBotSocket`，切换 Tab 时反复握手，且首页/侧栏无法实时感知新消息。

**改造方案**：
1. 在用户端新增共享上下文 `shared/realtime/UserRealtimeProvider.tsx`（挂载于 `UserLayout` 内）：
   - 全端仅维护一个 `SaleBotSocket` 实例，自动重连与心跳沿用 `packages/ws-client` 既有实现。
   - 统一订阅 `ready`、`notice`、`message.pushed`、`message.final`、`message.recalled`、`handoff.updated`、`session.closed`。
   - 收到事件后：更新全局未读计数状态 + 派发轻量自定义事件或 Context 通知给当前激活的会话组件；非当前页收到消息时展示顶部 Toast（点击直达对应 `tab`）。
2. `UserLayout` 侧栏「消息中心」项增加未读徽标（需 `@salebot/ui` 的导航项支持可选 `badge` 属性，向后兼容其余三端）。
3. WS `message.pushed` 的 `data` 中补充 `category` 字段；客服消息推送补充 `session_id` 与 `sender_role`，便于前端判断是否为非当前会话的新消息。

### 4.5 `MessagesPage` 与双会话组件重构

为适配双栏嵌入，`SalesConversation` 与 `ServiceConversation` 增加可选属性（默认保持原行为，`/sales` 与 `/service` 旧路由不受影响）：
- `embedded?: boolean`：隐藏组件自带的页面级标题卡片与冗余外边距，只保留聊天主体。
- `onUnreadChange?: () => void`：消息读取后通知外层刷新 `summary`。
- `initialSessionId?: string`（仅客服）：支持从订单详情页带参跳入指定售后会话。

售后会话列表增强：
- 左侧会话项展示「会话主题（如：订单售后 / 产品咨询）+ 最后一条消息摘要（截断 30 字）+ 相对时间 + 未读红点」，替代当前仅显示 session id 后 10 位的写法。
- 点击「新建售后咨询」弹出简短表单（咨询类型：退款/退货/物流/其他 + 关联订单号可选），创建会话后自动发送首条上下文消息。

### 4.6 管理端与客服端主动触达

| 端 | 新增能力 | 实现路径 |
|---|---|---|
| 管理端 | 「消息推送」页：向指定账号/全量用户发送优惠大促通知（`category="promotion", kind="campaign"`） | 新增管理端 `POST /admin/mall/messages/campaign`（或平台通知路由），写 `user_message` 后通过 `manager.send_account` 发 `message.pushed` |
| 管理端 | 优惠券模板「定向发券」 | 写 `mall_user_coupon` + `user_message(category="promotion", kind="coupon_granted")` + WS 推送 |
| 客服端 | 售后工单/会话处理完成后，系统自动回写一条 `system` 或 `service` 摘要通知（如「您的退款已原路退回」） | 复用 `modules/mall/notify` 统一写入，不另起推送通道 |

---

## 五、代码修改清单（按工程分层）

### 5.1 后端（`backend/`）

| 模块 / 位置 | 变更类型 | 具体内容 |
|---|---|---|
| `modules/mall/models` | 修改 | 新增 `MallCategory / MallBanner / MallRecommend / MallCoupon / MallUserCoupon / MallAddress`（及 P1 的 `MallSeckillActivity / MallSeckillItem / MallReview`）ORM 模型；`UserMessage` 增加 `category` 与 `dedup_key` |
| `modules/sales/models` | 修改 | `Product` 增加 `category_id`；`Order` 增加 `user_coupon_id / discount_amount / activity_id / address_id` |
| `modules/service/models` | 修改 | `ServiceSession` 增加 `user_last_read_seq`（默认 0） |
| `bootstrap/models` | 修改 | 注册全部新增 ORM 模型 |
| `bootstrap/lifespan` | 修改 | 注册 `mall:coupon.read / mall:coupon.claim / mall:address.read / mall:address.write`（P1 加 `mall:review.create`）等权限并绑定 `user` 角色 |
| `alembic/versions` | 新增迁移 | 在 head `b3c4d5e6f7a8` 之后新增 1~2 个幂等 revision（先 `sa.inspect` 判断表/列是否存在），同步更新 `12-data-model-and-storage.md` 迁移台账 |
| `modules/mall/catalog` | 修改 | 支持按 `category_id` 过滤、类目树聚合、图集与推荐池查询 |
| `modules/mall/promotion` | 新增模块 | Banner 生效查询、优惠券领取/核销/释放、（P1）秒杀场次与独立库存扣减 |
| `modules/mall/pricing` | 新增模块 | `quote_order` 统一计价函数（总额、优惠、实付） |
| `modules/mall/checkout` | 修改 | 下单接入 `quote_order`、锁券/释放券；下单与支付成功后调用 `notify` 写系统消息 |
| `modules/mall/service` | 修改 | 发货/取消/退款触发系统通知；修复 `refund_order` 余额原路退回与退款流水 |
| `modules/mall/notify` | 新增模块 | 从 `hot` 抽出通用扇出与定向推送逻辑，提供 `notify_order_event` / `notify_users_campaign`；`hot` 改为写入 `category="promotion"` |
| `platform/operations` | 修改 | 发布公告时扇出写入 `user_message(category="system", kind="notice")`，撤回时同步处理 |
| `modules/sales`（会话读服务） | 修改 | 支持 `user_last_read_at` 更新与未读数统计 |
| `modules/service`（会话服务） | 修改 | 支持 `user_last_read_seq` 更新、会话列表返回 `last_message` 摘要与 `unread_count` |
| `api/mall` / `api/admin/mall` | 修改 | 新增 3.3 节列出的用户端与管理端路由；请求体补充手动校验（保持现有 `dict[str, Any]` 风格或按需引入 Pydantic Schema） |
| `api/user` | 修改 | 新增 `GET /user/messages/summary`、`POST /user/messages/read-all`、`POST /user/messages/read-category`、`POST /user/sales/threads/{id}/read`、`POST /user/service/sessions/{id}/read`；`/user/messages` 支持 `category` 与分页游标 |
| `api/ws` | 修改 | `message.pushed` 载荷补充 `category`；确保客服/销售投递后推送未读变更提示 |
| `shared/config` / `.env.example` | 修改 | 新增 `MALL_BANNER_INTERVAL_SECONDS`（默认 5）；原拟新增的 `MALL_COUPON_MAX_PER_ORDER`、`MALL_SECKILL_ENABLED` 因当前无消费方已在死代码清理中移除，待 P1 落地时按需引入 |
| `scripts/seed` | 修改 | 补充图文商品、类目树、Banner、优惠券、公告与演示消息 |

### 5.2 前端（`frontend/`）

| 位置 | 变更类型 | 具体内容 |
|---|---|---|
| `packages/types` | 修改 | 新增 `MallCategoryNode / MallBanner / MallCoupon / MallUserCoupon / MallAddress / CheckoutPreview / MessageSummary` 等类型；`UserMessage` 增加 `category`；`MallProduct` 补充 `category_id` |
| `packages/ui` | 修改 | 侧栏导航项支持可选未读 `badge`；补充 `.sb-carousel`、`.sb-category-panel`、`.sb-mall-hero`、`.sb-message-layout` 等纯 CSS 样式（沿用既有 CSS 变量，不引第三方 UI 库） |
| `user-web/shared/realtime` | 新增 | `UserRealtimeProvider`：全局单 `SaleBotSocket`、未读状态聚合、Toast 通知 |
| `user-web/layouts/UserLayout` | 修改 | 挂载 `UserRealtimeProvider`，「消息中心」显示未读角标 |
| `user-web/features/mall` | 修改+新增组件 | 首页 Hero/轮播/金刚区/推荐流；详情图集/规格平铺/领券；列表选规格弹窗；购物车缩略图/全选/失效分组；结算页地址簿/选券/充值；订单页分页/倒计时/继续支付选通道/退款入口；`api.ts` 补齐新接口 |
| `user-web/features/messages` | 重构 | `MessagesPage` 改为「左侧三类会话列表 + 右侧内容区」；拆分 `SystemMessagePanel`、`PromotionPanel`（优惠活动 + 内嵌销售会话）、`AfterSalesPanel`（客服会话列表 + 内嵌客服会话） |
| `user-web/shared/conversations` | 修改 | `SalesConversation` / `ServiceConversation` 增加 `embedded` 与已读上报；客服会话列表显示摘要与未读红点 |
| `admin-web/features/mall` | 新增+修改 | 新增 Banner、类目、优惠券/发券、推荐池管理页；商品编辑支持类目与图集；退款弹窗提示退余额 |
| `tests/e2e` | 新增+修改 | 扩展商城 E2E（领券→下单抵扣→支付→发货→系统消息已读），新增三类消息中心 E2E 用例 |

---

## 六、实施步骤与里程碑

```mermaid
flowchart LR
    P0["Phase 0：基线与迁移"] --> P1["Phase 1：商城后端丰富化"]
    P0 --> P2["Phase 2：三类消息中心后端"]
    P1 --> P3["Phase 3：用户端商城 UI 升级"]
    P2 --> P4["Phase 4：消息中心三栏重构"]
    P3 --> P5["Phase 5：管理端运营页与验收"]
    P4 --> P5
```

| 阶段 | 任务 | 验收标准 | 预估工作量 |
|---|---|---|---|
| **Phase 0：基线与迁移** | 跑通现有 177 单测 + 商城 77 项冒烟；编写 Alembic 幂等迁移（新表 + 加列）；注册权限码 | `alembic upgrade head` 重复执行两次不报错；既有单测全绿 | 0.5 天 |
| **Phase 1：商城后端** | 类目树、Banner、推荐池、优惠券、地址簿、`pricing` 统一计价、下单锁券、退款退余额、订单事件写 `user_message` | 新增单测 ≥ 20 例；商城专项冒烟扩展至 ≥ 100 项断言通过 | 2 天 |
| **Phase 2：消息中心后端** | `user_message` 增加 `category/dedup_key`；公告扇出；销售/客服已读游标与未读统计；`summary` / `read-all` 接口；`message.pushed` 带 `category` | 三类未读数精确；同一订单事件不重复推送；越权读他人消息返回 404/403 | 1.5 天 |
| **Phase 3：用户端商城 UI** | 首页 Hero（类目+轮播+购物卡）、图集与规格平铺、列表选规格弹窗、购物车/结算/订单页升级 | 桌面与窄屏布局不溢出；实物商品立即购买走地址簿成功下单 | 2.5 天 |
| **Phase 4：消息中心前端** | 全局单 WS Provider、侧栏未读角标、三类会话双栏布局、嵌入模式复用双会话组件、客服会话摘要 | 切换 Tab 不重复建 WS 连接；收到发货推送时角标实时 +1，点击可跳订单 | 2 天 |
| **Phase 5：管理端与总验收** | 管理端 Banner/类目/优惠券/发券页面；退款提示；种子数据丰富化；六道门禁 + Playwright + 浏览器走查 | 管理端配券→用户领券→下单抵扣→消息通知全链路走查通过；文档同步更新 | 1.5 天 |

> 注：P1（限时秒杀、商品评价、收藏、售后订单卡片）建议在 P0 验收后作为独立迭代实施，避免一次性改动面过大。

---

## 七、测试与门禁验收计划

### 7.1 自动化测试

1. **后端单元/集成测试**：
   - 计价：满减券门槛边界、折扣券四舍五入、秒杀与券互斥、券过期/超范围/重复使用拒绝。
   - 库存与券并发：库存 1 并发 10 单仅 1 成功（既有用例保留）；同一用户券并发下两单仅 1 单锁券成功。
   - 退款：余额支付订单退款后钱包余额精确增加、重复退款幂等返回 409。
   - 消息：订单各状态触发对应 `category="system"` 消息；公告发布后全员可见且可标已读；销售/客服已读游标更新后未读清零。
2. **冒烟脚本**：扩展商城专项冒烟 `tests/mall_e2e_smoke.py`，新增三类消息断言（含全路由覆盖检查 `scripts/api_smoke`）。
3. **前端测试**：Vitest 覆盖计价展示与未读聚合 reducer；Playwright 新增「领券下单闭环」与「三类消息中心未读与切换」用例。
4. **工程与文档门禁**：改完代码后跑 Ruff、后端 pytest、四端 `tsc --noEmit`、`vite build`（含前端边界检查）、后端六道门禁（含指标双向校验、模块可导入性）；若新增指标（如 `salebot_mall_coupon_claim_total`、`salebot_mall_notification_total`），必须同步在监控文档登记。

### 7.2 文档同步清单（实施完成后执行）

- 更新 [18-商城域](../analysis/18-mall-domain.md)：补充营销模型、计价流程、三类消息中心与浏览器走查结果。
- 更新 [03-接口清单与契约](../analysis/03-api-inventory-and-contracts.md)、[12-数据模型与存储](../analysis/12-data-model-and-storage.md)、[00-总览与事实基线](../analysis/00-overview-and-baseline.md) 与 [15-测试与验证](../analysis/15-testing-and-verification.md) 的规模数字。
- 修改 `docs/analysis/README.md` 的 `status-matrix` 后执行 `python3 scripts/doc_status_sync.py --apply`，并确认无 `[preview]` 残留。

---

## 八、风险与回滚策略

| 风险点 | 影响 | 应对与回滚 |
|---|---|---|
| 历史商品 `category_id` 为空 | 新类目树筛选漏掉旧商品 | 迁移脚本按 `product.category` 字符串自动匹配/创建二级类目并回填 `category_id`；查询保留字符串回退 |
| 公告扇出写放大 | 用户量大时发布公告耗时增加 | 单事务批量 INSERT；在线推送异步逐账号发送，失败不影响公告落库；用户量超 10 万时再改为「公共公告 + 已读游标表」 |
| 全局 WS 单连接改造影响流式回复 | 客服 `message.delta` 路由错乱 | Provider 仅做事件分发与未读计数，流式缓冲仍保留在 `ServiceConversation` 内，按 `ref.session_id` 精确匹配 |
| 优惠券金额精度 | 折扣券出现 1 分钱偏差 | 全链路 `Decimal` 计算，`ROUND_HALF_UP` 量化到分，禁止 float 参与中间运算 |
| 迁移回滚 | 新表与加列可逆 | Alembic `downgrade` 删除新增列与新表；`user_message` 既有热销数据默认归为 `promotion` 不丢失 |

---

## 九、待确认决策点

1. **秒杀与优惠券是否互斥**：本计划默认互斥（避免低价叠加导致资损），是否需要支持「秒杀价基础上再用券」？
2. **售后是否支持部分退款/换货**：现有订单状态机仅支持整单全额退款，本计划 P0 保持整单退款；如需部分退款或换货，需要扩展订单明细级售后单（建议放 P1/P2）。
3. **「优惠大促与销售」默认选中项**：进入该 Tab 时默认展示「专属销售顾问」聊天窗，还是优先展示「优惠活动」列表？（本计划默认优先展示有未读的一侧，均无未读时展示优惠活动。）
4. **管理端定向推送对象**：P0 支持「全量用户 + 指定账号列表」是否足够，是否需要按标签/消费金额圈选人群？
