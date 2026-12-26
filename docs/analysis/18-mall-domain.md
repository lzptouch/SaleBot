# 18 · 商城域

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：独立商城：目录、营销、下单支付、履约、售后、三类消息中心、商品评价、收藏足迹、秒杀、积分、物流、网关支付与 AI 双域联动
> - 状态：**✅ 已实现**
> - 实现证据：`modules/mall`（23 模块，含 `search` / `review` / `favorite` / `seckill` / `points` / `refund` / `stock_hold` / `logistics`）、商城操作 94 个、20+ 张商城相关表、三类会话消息中心、user/admin 双端页面
> - 关键缺口 / 偏差：真实微信/支付宝为沙箱异步通道（验签回调 + 对账 job），生产需配置 `MALL_GATEWAY_SECRET`；快递 100 配置 `EXPRESS100_KEY` 前为确定性 mock 轨迹；与双域联动为只读快照 + 下单编排复用，禁止跨域写表
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **定位**：回答「商城在 SaleBot 里是什么、下单支付怎么保证不超卖、订单状态怎么流转、管理端能做什么、商城与既有三域是什么关系」。
> **来源**：2026-12-19 商城首期实施及二期 P0 丰富化（类目树/Banner/优惠券/地址簿/统一计价/余额退款/三类消息中心），按当前代码树重写；商城 109 项专项冒烟断言与 5 条商城 Playwright 用例已实跑通过。

---

## 一、摘要：七个核心事实

1. **商城是独立业务域，与销售 / 客服过程零业务耦合**。首期明确取消「客服卡片指向商城」「销售阶段联动」「付款凭证对账」三项联动设计，商城只服务自身浏览、购物、下单、支付与履约链路。
2. **不新建平行表，改为就地演进**。`product / order / order_item / cart_item` 四张表沿用销售域既有表名与主键前缀，新增 `product_sku / payment / account_balance` 三张商城专属表。
3. **SPU 与 SKU 分离**：SPU 只承载展示基准价与汇总库存，SKU 承载真实成交价与独立库存；所有 SKU 变动都必须走聚合同步函数，避免出现两个价格口径。
4. **库存扣减用条件 UPDATE 而非先查后改**：单条 `UPDATE ... WHERE stock >= n` 完成判断与扣减，从根上消除超卖；实测库存 1 并发 10 单，恰好 1 单成功、9 单返回 409 库存不足。
5. **幂等由数据库唯一约束兜底**：下单幂等键 `account_id:request_id`，支付幂等键 `order_id:method`。重复支付命中既有成功流水直接返回，不重复扣款。
6. **订单状态机集中在一处**：合法迁移由状态机模块断言，非法迁移统一 409，不允许各业务方法各自判断。
7. **权限码用 `mall:` 前缀复用既有角色**，不新增角色；用户端 28 个操作、管理端 34 个操作（共 62 个），全部走同一套权限校验。
8. **浏览量与购买量是两个独立口径**：`sales` 是购买量（下单成交后按 SKU 累加已售再聚合同步回写 SPU），`views` 是浏览量（用户端详情页每次访问 +1）。浏览量高购买量低说明主图或标题有问题，浏览量低购买量高说明入口太深，两者必须分开看。
9. **删除是受限操作**：有成交记录的商品与规格不物理删除（订单明细是快照，删了就对不上账），只返回 409 并提示改用下架；无成交记录的商品才连带删除其规格与购物车行。

```mermaid
flowchart LR
    subgraph U["用户端 /api/v1/mall"]
        U1["商品目录"] --> U2["购物车"] --> U3["下单"] --> U4["支付"] --> U5["订单管理"]
    end
    subgraph A["管理端 /api/v1/admin/mall"]
        A1["商品与 SKU 维护"] --> A2["库存调整"]
        A3["订单履约"] --> A4["退款"]
        A5["交易看板"]
    end
    U3 -. "订单落库" .-> DB[("MySQL<br/>product / order / order_item<br/>cart_item / product_sku<br/>payment / account_balance")]
    U4 -. "支付流水" .-> DB
    A3 -. "状态流转" .-> DB
```

---

## 二、模块构成与职责

商城域代码集中在后端应用包下的 `modules/mall/` 目录，共 23 个业务模块：

| 模块 | 职责 |
| --- | --- |
| `models` | SKU、支付流水、余额钱包、用户消息、类目/Banner/推荐池/券/地址、评价、收藏、秒杀场次与商品、积分钱包与流水、售后单 ORM 模型 |
| `states` | 订单状态机：合法迁移集合、状态中文标签、非法迁移断言 |
| `money` | 金额口径：统一两位小数量化，避免二进制浮点误差 |
| `catalog` | 商品读模型：列表（含二级类目与价格区间）/ 详情 / 类目聚合 / SPU 聚合同步（价格/库存/销量/评价/收藏数） |
| `search` | 双域统一商品检索：SQL 关键字 + 销量排序，统一商品卡结构；`MALL_SEARCH_BACKEND=es` 时走外部检索服务，失败降级 SQL |
| `pricing` | 统一计价 `quote_order`：结算预览与正式下单同源，计算满减/折扣券抵扣与实付 |
| `promotion` | 类目树、Banner、推荐池、优惠券领取/核销/定向发放、收货地址簿 |
| `favorite` | 商品收藏（`ON DUPLICATE KEY UPDATE` 幂等、收藏数回写 SPU）与 Redis zset 浏览足迹（50 条/30 天，静默降级） |
| `review` | 商品评价：按订单明细创建（唯一约束防重复）、合规规则层待审、审核三态、商家回复、评分聚合回写 SPU |
| `seckill` | 秒杀场次与商品：独立活动库存条件 UPDATE（不扣日常 SKU）、下单/取消/超时回补活动库存、券互斥 |
| `points` | 积分：支付返积分（流水 ref_id 幂等）、结算抵现（100 分=¥1、上限 20%）、条件扣减与取消回补、会员等级、SystemConfig 配置 |
| `refund` | 售后单：部分退款/退货退款独立子状态机、金额不超明细可退余额、退款执行（余额原路退回 + 退款流水留痕）、订单主状态不回退 |
| `stock_hold` | 库存预占（体验层）：Redis hash 15 分钟 TTL，试算口径 = 库存 − 预占；权威扣减仍是下单条件 UPDATE，Redis 降级静默跳过 |
| `logistics` | 物流：单号识别公司、确定性 mock 轨迹（4 节点按时长推进）、配 `EXPRESS100_KEY` 走实时查询失败降级 |
| `payments` | 五条支付通道：`mock` / `balance` / `cod` / `wechat` / `alipay`（后两者为沙箱异步渠道：pending 流水 + HMAC 验签回调） |
| `checkout` | 下单与支付编排：统一计价（券 + 积分抵扣）、条件扣库存、锁券/核销/释放、幂等下单、支付流水、结算试算、网关回调结算、积分返/扣/回补 |
| `service` | 购物车（含全选/失效清理）、订单查询、发货、余额原路退款、售后看板统计（GMV 趋势/漏斗/复购/动销/退款原因）、商品与规格增删改 |
| `hot` | 每日热销榜：按昨日已成交订单聚合销量、生成与推送用户级优惠消息 |
| `remind` | 营销自动化：加购未付款 30 分钟提醒（按天 dedup）、完成订单 30 天复购唤醒（按订单 dedup），SystemConfig 开关 |
| `jobs` | 定时任务：超时未支付订单自动取消、回补库存与释放优惠券、pending 流水对账（超 1 小时标记 failed） |
| `purge` | 隐私擦除处理器：商城相关个人数据清理（含评价自由文本，订单与金额口径保留） |

API 层两个文件：用户端 `api/mall.py`（45 个操作）与管理端 `api/admin/mall.py`（49 个操作）。两者分别挂在 `/api/v1/mall` 与 `/api/v1/admin/mall` 前缀下。

> **跨域依赖边界**：商城域允许引用销售域的 `models` 模块（模型定义位置复用，不是业务耦合）；销售/客服域反向只读取商城快照与下单编排，布局门禁放行 7 条白名单（`sales→mall.search/checkout/states`、`service→mall.search/states/models/logistics`），禁止跨域写商城表。

---

## 三、核心流程

### 3.1 下单：幂等 + 条件扣库存

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端
    participant C as checkout
    participant DB as MySQL

    U->>C: POST /mall/orders（items, request_id, 收货信息）
    C->>DB: 按 idempotency_key 查既有订单
    alt 命中已存在
        DB-->>C: 订单 + 明细
        C-->>U: 200 idempotent=true
    else 新单
        C->>C: 解析商品 / 规格，校验在售，计算小计
        C->>DB: UPDATE product_sku SET stock = stock - n WHERE id = ? AND stock >= n
        alt 影响行数为 0
            C-->>U: 409 MALL_OUT_OF_STOCK
        else 扣减成功
            C->>DB: 写 order + order_item，同步 SPU 汇总值
            C-->>U: 200 订单详情
        end
    end
```

**为什么用条件 UPDATE**：先查库存再改库存存在 TOCTOU 窗口，并发下会超卖。单条 `UPDATE` 把「判断够不够」和「扣减」交给数据库的行锁完成，是唯一的正确写法。

**幂等键的作用**：`account_id:request_id` 建唯一索引，两个并发请求拿到同一个 `request_id` 时，后到的那个在 INSERT 处触发唯一约束冲突，不会产生第二张订单、不会二次扣库存。

### 3.2 支付：五条通道统一落流水（含沙箱异步网关）

```mermaid
flowchart TB
    P["POST /mall/orders/{id}/pay"] --> K{"payment 表已有<br/>order_id:method 的成功流水?"}
    K -- 是 --> R1["直接返回既有流水<br/>idempotent=true，不重复扣款"]
    K -- 否 --> S{"订单状态是否为 created?"}
    S -- 否 --> R2["409 MALL_ORDER_INVALID_TRANSITION"]
    S -- 是 --> E{"支付窗口是否过期?"}
    E -- 是 --> R3["409 MALL_ORDER_EXPIRED"]
    E -- 否 --> CH{"支付方式"}
    CH -- "balance" --> B{"余额是否充足?"}
    B -- 否 --> R4["409 MALL_BALANCE_NOT_ENOUGH"]
    B -- 是 --> D1["扣减余额"]
    CH -- "mock" --> D2["生成模拟流水（立即成功）"]
    CH -- "cod" --> D3["货到付款，挂起不扣款"]
    CH -- "wechat / alipay" --> D4["沙箱异步渠道：写 pending 流水<br/>订单保持 created"]
    D1 --> W["写 payment 流水（幂等键唯一）"]
    D2 --> W
    D3 --> W
    D4 --> W2["等待验签回调"]
    W --> O["订单转 paid；虚拟商品直接 completed"]
    W2 --> CB{"POST /mall/payments/callback<br/>HMAC-SHA256 验签"}
    CB -- 失败 --> R5["403 MALL_PAYMENT_SIGN_INVALID"]
    CB -- 成功 --> ST["settle：流水 success + 订单推进<br/>重复回调幂等"]
    ST --> O
```

**为什么幂等判断放在状态判断之前**：虚拟商品支付后状态直接变成「已完成」，若只按 `created` 判断，第二次支付会误报 409。正确做法是先查成功流水，命中就返回。

### 3.3 订单状态机

```mermaid
stateDiagram-v2
    [*] --> created: 下单成功
    created --> paid: 支付成功
    created --> cancelled: 用户 / 管理员取消
    paid --> shipped: 管理员发货
    paid --> refunded: 退款
    paid --> completed: 虚拟商品自动完成
    shipped --> completed: 确认收货
    shipped --> refunded: 退款（货已发出，不回补库存）
    completed --> refunded: 退款
    cancelled --> [*]
    refunded --> [*]
    completed --> [*]
```

**回补库存的差异**：`created → cancelled` 一定回补库存（货没出）；`paid → refunded` 与 `shipped → refunded` 的处理不同 —— 未发货的回补，已发货的不回补（货已发出）。这个分支是商城最容易写错的地方。

**已取消 / 已退款是终态**，不可再迁移。运营漏斗统计仍按 `paid` 字面量计数，改名会让漏斗归零，因此状态字面量不可随意变更。

### 3.4 超时未支付自动取消

后台调度器每 30 秒串行执行商城任务 `mall_order_expire`：把超过支付窗口（默认 30 分钟）仍是「待支付」的订单取消，并回补库存（秒杀单回补活动库存、普通单回补 SKU 库存、含积分回补）。同一调度器还跑 `mall_payment_reconcile`（超 1 小时 pending 流水标记 failed）、`mall_cart_remind`（加购提醒）与 `mall_repurchase_remind`（复购唤醒），提醒类任务内部 `dedup_key` 幂等，每 30 秒扫描无副作用。

### 3.5 秒杀：活动库存与日常库存隔离

秒杀下单只扣 `mall_seckill_item.activity_stock`（单条条件 UPDATE），**全程不动 `product_sku.stock`**；取消 / 超时 / 未发货退款经 `_restore_stock` 的秒杀分支回补活动库存。订单以 `source="seckill" + activity_id=session_id` 标记，回补靠这两个字段识别，普通订单路径不受影响。实测活动库存 1 并发 10 单恰好 1 单成功。秒杀价订单与优惠券互斥（`MALL_SECKILL_NO_COUPON` 422）。

### 3.6 售后：独立子状态机，主状态不回退

`mall_refund_request` 走自己的状态机（`applied → approved → received → refunded`，`applied` 可被 `rejected / cancelled`），**订单主状态不因售后回退**（漏斗口径稳定），只累计 `order.refunded_amount`。金额纪律：单笔售后 ≤ 明细行实付小计 − 该行走款累计；退款执行时余额支付原路退回钱包，所有通道写一条 `channel=refund` 的退款流水留痕（`raw_payload.partial_of` 指向原支付流水）。

### 3.7 积分：返、抵、回补三段幂等

- **返**：支付成功按实付金额返积分（默认 1 元 = 1 分），流水 `ref_id=order_pay:{payment_id}` 账户内唯一，重复发放幂等；
- **抵**：结算试算与正式下单同源，100 积分 = ¥1、单笔上限 20%（SystemConfig 可调），下单时条件 UPDATE 扣余额，不足 409；
- **回补**：取消 / 超时经 `order_restore:{order_id}` 幂等回补；扣减与回补都写流水，余额永远可从流水重建。

---

## 四、数据模型要点

商城共涉及 20 张表，其中 4 张是就地演进的既有表，16 张为商城专属新增表：

| 表 | 归属 | 关键设计 |
| --- | --- | --- |
| `product` | 就地演进 | `subtitle / image_url / gallery / min_price / delivery_type / vendor / detail / published_at / views / category_id / avg_rating / review_count / favorite_count`；金额改 `DECIMAL(12,2)`；`sales` 是购买量，`views` 是浏览量 |
| `product_sku` | 商城新增 | 承载真实成交价与独立库存；`code` 唯一 |
| `order` | 就地演进 | `pay_amount / pay_method / 各时间戳 / receiver_* / idempotency_key / source / user_coupon_id / discount_amount / activity_id / address_id / points_used / refunded_amount`；`idempotency_key` 唯一 |
| `order_item` | 就地演进 | 新增 `sku_id / sku_title / image_url`；标题、规格、图片、单价一律快照 |
| `cart_item` | 就地演进 | 唯一约束从 `(account_id, product_id)` 改为 `(account_id, sku_id)`，支持同商品多规格并存 |
| `payment` | 商城新增 | 每次支付尝试一条流水；`idempotency_key` 唯一；退款时标记 `refunded` 与 `refunded_at`，部分退款另写 `channel=refund` 流水 |
| `account_balance` | 商城新增 | 演示用余额钱包，`account_id` 唯一；余额支付退款原路退回 |
| `user_message` | 商城新增 | **用户级消息**（区别于全站公告 `system_notice`）：`category`(system/promotion)、`kind`、`payload`、`dedup_key` 幂等、`read_at` |
| `mall_category` | 商城新增 | 二级类目树（`parent_id`），`product.category_id` 关联，原 `category` 字符串回退 |
| `mall_banner` | 商城新增 | 首页轮播运营位：跳转类型、排序、上下线与生效时间窗 |
| `mall_recommend` | 商城新增 | 运营推荐商品池，`(pool, product_id)` 唯一 |
| `mall_coupon` | 商城新增 | 满减券（`cash`）/ 折扣券（`discount`）模板，条件 UPDATE 防超领 |
| `mall_user_coupon` | 商城新增 | 用户领券记录：`unused → locked → used`，取消释放回 `unused` |
| `mall_address` | 商城新增 | 收货地址簿（每人最多 20 条），默认地址唯一 |
| `mall_review` | P0 新增 | 商品评价：`(order_item_id, account_id)` 唯一防重复；`status` pending/visible/hidden；商家回复与有用数 |
| `mall_favorite` | P1 新增 | 商品收藏：`(account_id, product_id)` 唯一，`ON DUPLICATE KEY UPDATE` 幂等 |
| `mall_seckill_session` | P1 新增 | 秒杀场次：时间窗 + 上下线 |
| `mall_seckill_item` | P1 新增 | 秒杀商品：`(session_id, sku_id)` 唯一；秒杀价与独立活动库存，条件 UPDATE 防超卖 |
| `mall_point_account` | P1 新增 | 积分钱包：`account_id` 唯一；余额与累计获得 |
| `mall_point_flow` | P1 新增 | 积分流水：`(account_id, ref_id)` 唯一，重试/重放幂等 |
| `mall_refund_request` | P2 新增 | 售后单：`refund_no` 唯一；独立子状态机；`type` refund_only / return_refund |

**SPU 汇总值的单一来源**：展示价、最低价、汇总库存、汇总销量全部由 SKU 明细同步而来。SPU 层的价格字段是「展示基准」，不是可下单价格 —— 下单永远按 SKU 价结算。

**浏览量列的边界**：`views` 由用户端商品详情接口 +1，管理端详情接口不计数（运营自己刷新会把数据刷脏）。计数带 `view_token` 幂等令牌，用 Redis `SETNX` 去重（TTL 1 小时）—— 前端开发模式 React StrictMode 会把 effect 跑两遍，不去重浏览量直接翻倍。Redis 不可用时降级为直接计数，不影响详情可读。

**为什么金额列必须用 DECIMAL**：浮点数存金额会出现 `0.1 + 0.2 != 0.3` 类误差。全部金额列改为 `DECIMAL(12,2)`，序列化时统一转 float 输出给前端。

---

## 五、前端形态

### 5.1 用户端

商城用户端 7 个页面，路径前缀 `/mall`：

| 页面 | 路径 | 职责 |
| --- | --- | --- |
| 商城首页 | `/mall` | Hero 三栏（二级类目树 + 轮播 Banner + 购物卡）、金刚区、精选推荐、限时秒杀专区（1 秒级倒计时 + 抢购弹窗）、每日热销榜、价格区间筛选与分页商品流 |
| 商品详情 | `/mall/products/:productId` | 图集切换、规格平铺、一键领券、收藏按钮（实时计数）、评价区（评分分布 + 列表）、数量、加购、立即购买、相关推荐与售后入口 |
| 购物车 | `/mall/cart` | 缩略图、全选、改数量、改选中态、失效商品清理、去结算 |
| 我的收藏 | `/mall/favorites` | 收藏商品网格（可取消收藏）+ 最近浏览横滑条（Redis 足迹） |
| 订单结算 | `/mall/checkout` | 地址簿选择/新增、优惠券实时试算、积分抵扣开关（返/抵实时联动）、余额充值、选支付方式（含微信/支付宝沙箱）、提交并支付 |
| 领券中心 | `/mall/coupons` | 可领取优惠券列表、立即领取、我的优惠券（待使用/已使用/已过期） |
| 我的订单 | `/mall/orders` | 按状态筛选、商品缩略图、待支付倒计时与分页 |
| 订单详情 | `/mall/orders/:orderId` | 订单信息、优惠明细（券 + 积分）、商品明细、评价入口（完成后）、售后申请（按明细行，已支付/已发货/已完成）、售后记录状态、物流轨迹时间线、支付方式切换 / 取消 / 确认收货 / 联系客服 |

**结算流程的一处关键约束**：购物车页的「去结算」只做页面跳转，**不提前建单**。建单与支付统一在结算页完成 —— 因为下单成功后会清空购物车里已结算的行，若购物车页先建单，结算页再读购物车就会读不到商品。

### 5.2 管理端

管理端 4 个页面，路径前缀 `/mall`：

| 页面 | 路径 | 职责 |
| --- | --- | --- |
| 交易看板 | `/mall` | 订单量 / 成交额 / 客单价 / 分类分布 |
| 商品与库存 | `/mall/products` | 商品增删改查（含二级类目与图集）、规格增删改、上下架、库存增减 |
| 订单履约 | `/mall/orders` | 发货写物流单号、取消、退款（余额支付弹窗提示原路退回钱包） |
| 运营与营销 | `/mall/operations` | 轮播 Banner、类目树、精选推荐池、优惠券创建/定向发放与大促消息推送 |

**上架前过合规复核**：商品转「在售」时对标题与描述跑一次合规分类，命中 block 规则直接 422 拒绝上架。

**管理端商品维护的三个入口**：列表行内「编辑 / 删除」按钮、详情面板的「编辑商品 / 删除商品」、详情面板内嵌的规格维护（新增 / 编辑 / 删除 + 库存增减）。删除商品与删除规格都会二次校验成交记录，命中则返回 409 并在页面上给出错误提示，不会误删有账的商品。

**编辑弹窗里的基准价是只读的**：SPU 展示价由「在售规格的最低价」聚合而来，有规格时改 SPU 基准价没有意义 —— 后端 `sync_product_aggregate` 会用 SKU 价覆盖回去。因此有规格的商品打开编辑弹窗时，基准价输入框置灰并标注「由规格最低价决定」，提交时也不带 `price` 字段；要改价就去改对应规格的单价。规格或商品变动后前端会重新拉一次管理端详情，让总库存 / 最低价等聚合值与库对齐。

**管理端商品列表必须包含草稿**：早期实现里管理端列表反而排除了草稿，导致新建的草稿商品在管理端看不到、永远无法上架。当前实现改为管理端不加状态过滤，用户端才排除草稿。

### 5.3 浏览器走查与展示层修正

首期实现完成后用真实浏览器把用户端与管理端 9 个页面走查了一遍，闭环链路（下单 → 支付 → 发货 → 确认收货）实测通过，同时暴露 3 个展示层缺陷，均已修掉：

| 缺陷 | 现象 | 根因 | 修法 |
| --- | --- | --- | --- |
| 全局时间基准错位 8 小时 | 订单详情页出现「创建时间 10:33:51 · 支付时间 02:33:51」 | `created_at` 由 MySQL `server_default CURRENT_TIMESTAMP(3)` 写入（容器时区 `Asia/Shanghai`），`paid_at / shipped_at / completed_at` 由 Python `utcnow()` 写 UTC；同一行两套基准 | 引擎建连固定 `SET time_zone = '+00:00'`；存量数据用迁移 `f1a2b3c4d5e6` 回拨 8 小时；序列化统一补 `+00:00` 时区后缀 |
| 管理端订单列表时间未格式化 | 创建时间列显示原始串 `2026-12-19T10:33:51.385000` | 列定义直接渲染原始字段 | 改用共享的 `formatTime`，详情区补创建 / 支付 / 发货 / 完成四行时间 |
| 已取消订单显示「待支付」 | 已取消订单列表行写「¥699.00 · 待支付」，与状态徽标矛盾 | 列表页按「有无 `pay_method`」判断文案，未看订单状态 | 改为按状态取值：`created` → 待支付，`cancelled / refunded` → 已取消 / 已退款，其余 → 中文支付方式（模拟支付 / 余额支付 / 货到付款） |

同一批走查还统一了管理端看板「数据生成时间」的格式化，以及用户端与管理端支付方式的枚举值中文映射（此前显示 `mock` / `balance` 原始英文）。

---

### 5.4 消息中心与每日热销推送

2026-12-19 新增「消息中心」页面，把销售顾问与在线客服两个入口合并，并加入每日热销商品推送。

**首期合并形态是「页签并列」而非「统一会话流」（二期已升级为三类会话双栏 IM 布局，见 §5.5）**：销售会话存 MongoDB（`thread_id` 固定为 `customer:{account_id}`，一个用户一条，消息类型在 `type` 字段），客服会话存 MySQL（`session_id`，一个用户多条，消息类型在 `sender_role` 字段），两者的会话粒度、消息类型字段、交互能力都不同（销售有阶段机与方案报价，客服用 CSAT 评价）。硬揉成一条时间线会把两套语义搞乱。页签并列同样达成了「入口合并」的目标，且不破坏既有会话语义。实现上，两页的会话主体分别抽为 `SalesConversation` / `ServiceConversation` 组件下沉到前端共享目录，消息页与原 `/sales`、`/service` 路由渲染**同一个组件**，不存在两套实现漂移的风险。

**热销榜的口径**：`order.paid_at` 落在昨日窗口内、且订单状态为 `paid` / `completed` 的明细，按 `SUM(order_item.quantity)` 聚合取 TOP 5。**不能直接用 `product.sales`** —— 那列在下单时就累加（订单还是 `created` 未支付），直接拿它当日榜会把「下单未付款」算成热销。窗口内无成交时回退到累计销量榜并打 `fallback` 标记，避免冷启动与演示库出现空榜。

**推送走双通道**：WS `message.pushed` 事件按账号定向投递（在线用户即时收到），REST `GET /user/messages` 补齐离线用户下次进页面能看到。榜单本身用独立端点 `GET /user/messages/hot-products` 提供 —— 榜单是「当前生效的公共内容」，与「个人已读状态」正交，塞进消息列表会导致用户一标记已读卡片就消失。

**幂等靠 job 内部判定**：定时器每 30 秒跑一遍所有 job，热门榜生成必须自己判「今日是否已生成」（Redis 日期键 + 数据库存在性双保险），否则会每 30 秒推一次。强制重推（管理端手动触发）会先清掉当日旧消息，避免同一用户收到多条重复榜单。

**实施时暴露并修掉的一处跨域缺陷**：客服商品卡片的 `price` 直接取 `Product.price`，而商城金额列是 `DECIMAL(12,2)` —— Decimal 不可 JSON 序列化，`INSERT INTO service_messages` 整条 500。这是商城金额改 Decimal 时埋下的潜伏缺陷，直到消息中心用例走到客服商品卡片路径才被触发。修法两件套：源头把卡片价格转 float，落库前再统一过一遍 `json_value` 兜底。**教训：跨域读对方域的字段时，类型转换的责任在读取方** —— 对方存 Decimal 不代表自己拿到的是 float。

---

### 5.5 二期 P0 升级：商城丰富化与三类消息中心（2026-12-19）

在保持「商城与销售 / 客服过程零业务耦合」的前提下，完成 P0 范围升级：

1. **商城目录与运营位**：新增 `mall_category`（二级类目树，`product.category_id` 关联，原字符串冗余回退）、`mall_banner`（时间窗 + 上下线 + 商品/类目/URL 跳转）、`mall_recommend`（精选推荐池，空池回退热销榜）；首页升级为用户端 Hero 三栏（类目树 + 纯 React 轮播 + 购物卡）、金刚区、精选推荐、每日热销榜、类目 Tab 与价格区间筛选。
2. **优惠券与统一计价**：新增 `mall_coupon`（满减 `cash` / 折扣 `discount`）与 `mall_user_coupon`（`unused → locked → used`，取消释放回 `unused`）。结算试算与正式下单共用 `modules/mall/pricing` 的 `quote_order`，金额恒等式为 `pay_amount = total_amount - discount_amount`（实付最低 0.01），锁券用条件 UPDATE 防并发一券多用。
3. **地址簿与退款闭环**：新增 `mall_address`（每人最多 20 条），结算页支持地址簿选择、优惠券选择与演示充值；管理端退款在余额支付场景下原路退回 `account_balance` 并将 `payment` 标记 `refunded`，修复此前「退款不退钱」缺陷。商品编辑与 Banner、类目、地址均支持部分字段 PATCH 合并更新。
4. **三类消息中心**：`user_message` 增加 `category`（`system` / `promotion`）与 `dedup_key`（如 `order:{id}:{event}`、`notice:{id}` 防重）。下单、支付、发货、取消、超时取消、退款均写入系统消息；全站公告发布时扇出写入、撤回时清理。消息中心升级为「左侧三类会话（系统消息 / 优惠大促与销售 / 售后客服）+ 右侧内容区」，销售与客服会话通过已读游标（Mongo `user_last_read_at`、MySQL `user_last_read_seq`）统计未读；用户端由 `UserRealtimeProvider` 维护全局唯一 WS 连接，驱动侧栏未读角标与实时 Toast。

```mermaid
flowchart LR
    subgraph Inbox["消息中心三类会话"]
        S["系统消息<br/>user_message(category=system)"]
        P["优惠大促与销售<br/>user_message(promotion) + Mongo 销售会话"]
        V["售后客服消息<br/>MySQL 客服会话 + 已读游标"]
    end
    O["订单 / 支付 / 履约 / 公告"] -->|"dedup_key 幂等写入"| S
    M["热销榜 / 优惠券 / 大促推送"] -->|"fanout"| P
    R["UserRealtimeProvider 单连接"] -->|"message.pushed / notice"| Inbox
```

### 5.6 P0 商城×AI 双域联动（2026-12-24）

1. **客服域商城工具**：新增售后只读工具（订单状态卡 / 退款进度卡，意图 + 关键词双触发），客服图 `service_tools` 命中售后意图时优先出订单卡（跳过商品卡），提示词约束「只陈述事实，不承诺未发生的退款/物流时效」。卡片经 `json_value` 兜底防 Decimal 序列化回归。
2. **检索式推荐**：`modules/mall/search` 统一商品卡（`id / product_url / float 价`），销售图 price/product/renewal/sales 意图与客服商品卡全部改走关键字检索（替换旧的「在售前 4 个」拍脑袋逻辑）；`MALL_SEARCH_BACKEND=es` 可切外部检索服务，失败降级 SQL。
3. **对话式下单**：`POST /user/sales/threads/{id}/quick-order` 经用户显式确认后复用商城 `checkout` 编排（条件扣库存 + 幂等键），订单卡回写销售会话（Mongo `type=system` + WS 推送）。**安全红线：AI 输出不允许携带可执行下单指令**，下单动作只能由用户点击触发。
4. **商品评价**：确认收货/完成后按明细行评价（`(order_item_id, account_id)` 唯一防重复），内容过合规规则层进 `pending` 待审；管理端审核三态 + 商家回复；评分聚合回写 SPU `avg_rating / review_count`。

### 5.7 P1 营销标配（2026-12-24）：秒杀、收藏足迹、积分、看板、自动化

秒杀场次与商品管理（管理端「秒杀场次」页签）、首页倒计时专区；收藏与 Redis 足迹（`/mall/favorites`）；积分返/抵/回补 + 会员等级 + 管理端比例配置；看板增强（漏斗/复购/动销/退款原因）；加购提醒与复购唤醒两个后台 job（`dedup_key` 幂等，管理端开关）。

### 5.8 P2/P3 售后与工程加固（2026-12-24）：部分退款、AI 质检、检索开关、预占、网关、物流

售后单独立子状态机（管理端「售后审核」面板）；客服会话关闭后异步 AI 质检摘要（`service_sessions.summary`，LLM 故障静默降级）；库存预占体验层（Redis 15 分钟，DB 条件 UPDATE 仍为权威）；微信/支付宝沙箱通道（pending 流水 + HMAC 验签回调 + 对账 job）；物流轨迹（单号识别 + mock/快递 100）。

---

## 六、已知缺口与边界

| 项 | 现状 | 说明 |
| --- | --- | --- |
| 真实支付网关 | 沙箱异步通道 | 微信/支付宝为沙箱适配（pending 流水 + 验签回调 + 对账 job）；生产需配置 `MALL_GATEWAY_SECRET` 并替换为真实渠道参数 |
| 发票与换货 | 未实现 | 部分退款/退货已落地（售后单独立状态机），无发票与换货流程 |
| 物流轨迹 | mock / 快递 100 二选一 | 未配置 `EXPRESS100_KEY` 时为确定性 mock 轨迹（按发货时长推进四节点）；真实查询失败自动降级 mock |
| 库存预占 | 体验层 | Redis 预占只影响结算页可售提示，权威扣减仍是下单条件 UPDATE；Redis 不可用时静默跳过（不许诺强一致） |
| 积分回收 | 简化口径 | 退款不回爪已发放积分，仅回补未使用抵扣分；流水完整可审计 |
| 多商户 | 未实现 | 商品有 `vendor` 字段但没有多租户隔离 |
| 检索后端 | SQL 默认 | `MALL_SEARCH_BACKEND=es` 需配 `MALL_SEARCH_ES_URL`，未配置/失败自动降级 SQL |

---

## 七、验证口径

| 层 | 用例 | 结果 |
| --- | --- | --- |
| 单元测试 | 商城纯逻辑 28 例 + 管理端集成 14 例 + 热销榜集成 10 例 + 营销与消息集成 8 例 + P0 联动 11 例（检索/订单工具/对话式下单幂等/评价聚合与审核）+ P1 秒杀收藏 7 例（场次窗口/并发恰一成功/活动库存隔离/取消回补）+ P2/P3 10 例（积分幂等与上限/售后状态机与金额护栏/网关验签与回调幂等/对账/mock 物流确定性/LLM 降级） | 全过 |
| 后端全量单测 | 211 例 | 全过 |
| HTTP 冒烟 | 商城专项 161 项断言（原 109 项 + P0 14 项 + P1 18 项 + P2/P3 23 项：quick-order 幂等与越权、评价闭环与审核、收藏足迹、秒杀全链路、积分返/抵/回补、超额退款 409、微信 bad-sign 403 → 验签回调结算、物流识别、看板新键） | 全过 |
| 并发验证 | 库存 1 并发 10 单；秒杀活动库存 1 并发 10 单 | 均恰好 1 单成功、9 单 409 |
| 前端构建与单测 | 四端 `tsc --noEmit` + `vite build`（前端边界检查 133 文件 0 违规）+ Vitest 12 例 | 全过 |
| 前端 E2E | Playwright 16 个 spec 27 条通过（商城相关：P0 联动 3 条、P1 秒杀收藏 3 条、P2 积分/售后/物流 2 条、二期 8 条；5 条因上游 LLM 欠费在完整套件中失败，单独复跑通过） | 27 通过 |
| 静态门禁 | 布局、模块导入、文档链接、文档路径扫描、监控引用 | 0 违规 |

---

## 八、维护触发

- 新增商城端点、支付通道、订单状态或商品字段。
- 修改 SPU / SKU 的价格或库存口径。
- 商城相关表结构变更（必须新增 Alembic revision）。
- 商城任务（超时取消）执行频率或支付窗口变更。
