# 商城与智能客服/智能销售对标分析：现状差距、功能增补与代码修改计划

> **文档性质**：需求分析与实施计划（**全部 15 项功能已于 2026-12-24 落地并通过测试**：P0 = F1 客服商城工具、F2 检索式推荐、F3 对话式下单、F4 商品评价；P1 = F5 秒杀、F6 收藏足迹、F7 积分、F12 看板增强、F13 营销自动化；P2 = F8 部分退款、F14 会话 AI 质检、F15 检索后端开关；P3 = F9 库存预占、F10 支付网关适配层、F11 物流轨迹。分析基线为 2026-12-24 代码树）
> **事实基准**：`backend/app/modules/mall`（13 模块）、`backend/app/modules/sales`（7 节点图 + 六阶段机）、`backend/app/modules/service`（8 节点图 + 人工协同）、`backend/app/api`（用户/客服/管理端路由）、四端 React 前端
> **表达纪律**：正文只写模块名、组件名、类/函数符号与稳定契约（接口 URL、配置键、表名、字段名、枚举值、WS 事件名），不写源码文件路径与行号。未来新增的 Python 一律以「模块名」描述（如 `modules/mall/seckill`），不虚构源码路径。
> **关联现状文档**：[18-商城域](../analysis/18-mall-domain.md)、[04-会话编排与主链路](../analysis/04-conversation-orchestration.md)、[05-销售阶段机](../analysis/05-sales-phase-machine.md)、[09-人机协同与运营闭环](../analysis/09-human-ai-collaboration.md)、[商城丰富化与三类消息中心-分析与实施计划](./mall-enrichment-and-message-centers.md)

---

## 一、任务与结论摘要

本次任务回答四个问题：

1. 当前商城与线上开源商城平台相比处于什么水位？
2. 「智能客服」与「智能销售」在业界是什么关系，SaleBot 的双域设计处于什么位置？
3. 参考知名开源项目，当前代码有哪些功能可以添加、哪些可以优化？
4. 形成可直接开工的分阶段代码修改计划。

**结论先行**：

- **功能广度**：SaleBot 商城已覆盖主流开源商城 B2C 单商户的核心闭环（SPU/SKU、购物车、下单、幂等支付、履约、优惠券、类目/Banner/推荐、消息中心），缺的是开源商城的「营销标配三件套」——**秒杀、评价、收藏**——以及积分会员、拼团/分销等重型营销。这些开源标配恰恰**都不带 AI**。
- **AI 深度**：主流开源商城（mall / newbee-mall / CRMEB / mall4j / RuoYi-Mall）**均无 AI 客服与 AI 销售**；AI 能力只存在于商业 SaaS（Shopify Sidekick、有赞加我智能、微盟 WAI）与独立客服 SaaS（智齿、探迹）。SaleBot 已同时落地双域 AI（销售 7 节点图 + 六阶段机 + 候选审核；客服 8 节点图 + RAG + 人工协同 + CSAT），这是明确的**差异化资产**。
- **最大机会不在补齐营销功能，而在「让已有的 AI 能力看见商城」**：当前商城与销售/客服域是零业务耦合的（这是上期有意的架构决策），导致客服机器人答不了「我的订单到哪了」、销售机器人推荐商品靠「在售前 4 个」拍脑袋。把商城**只读能力**以工具形式注入两个 AI 域，是性价比最高的 P0。
- **计划分四期**：P0 商城×双域 AI 联动 + 评价；P1 营销标配（秒杀/收藏/积分）；P2 售后深化（部分退款/退货）；P3 工程加固（库存预占、支付网关适配层、物流轨迹、看板增强）。

---

## 二、线上开源商城平台对标

### 2.1 平台总览（2026-12-24 抓取，star 为 GitHub/Gitee 大致量级）

| 平台 | Star | 技术栈 | 核心功能 | 智能客服/销售能力 |
| --- | --- | --- | --- | --- |
| macrozheng/mall ★ | ~85k | SpringBoot + MyBatis + Vue + ES | 商品/订单/会员/促销（券/秒杀/限时折扣）/内容/统计/权限 | **无 AI**；前台客户服务为帮助中心/FAQ 性质，推荐为规则式 |
| newbee-mall ★ | ~12k | SpringBoot（Thymeleaf / Vue3 分离版 / 微服务版 / Go 版） | 商品/订单/购物车/会员/分类/轮播；plus 版含券、秒杀、支付 | **无 AI**，无客服系统、无推荐引擎 |
| CRMEB ★ | Gitee ~18k | ThinkPHP6（开源）/ SpringBoot（Java 版）+ Uniapp | 小程序/H5/公众号/PC/APP 全端；分销、拼团、砍价、秒杀、券、积分、会员、直播、DIY 装修 | **开源版无 AI**；客服与 CRM 为商业版能力 |
| lilishop ★ | Gitee ~15k | Java 21 + SpringBoot 4 + Vue3 + uni-app，WS+MQTT | B2B2C 多商户；秒杀、拼团、砍价、券、满减、积分、二级分销、直播、多商家结算 | **无 AI，但有内置 IM 人工客服**（im-api）；无机器人/知识库/智能导购 |
| ShopXO | Gitee ~24k | ThinkPHP8，MIT | 多端、多商户、多门店、多仓库、进销存、DIY 装修、虚拟商品 | **无 AI，有内置 IM 人工客服** |
| Mall4j | Gitee ~17k | SpringBoot3 + Vue3 | 开源版 B2C 基础；商业版 B2B2C/O2O/SaaS/跨境 + 营销分销 | **无 AI**，开源版无客服模块 |
| RuoYi-Mall 系 | 数百 | RuoYi/SpringBoot + Vue + Taro | 商品/SKU/分类/商户/分销/会员 | **无 AI**，纯管理后台型 |
| Django-Oscar / Saleor | ~7k / ~24k | Python/Django（Saleor 为 GraphQL Headless） | 商品/订单/优惠/结账 | **无内置 AI**，Saleor 作 headless 基座可外挂 |
| Shopify（闭源标杆） | SaaS | 闭源 | 建站/商品/订单/支付/物流/营销全链路 | **有 AI**：Shopify Magic（文案/图片生成）、Sidekick（对话式经营助手）、AI Chats |
| 有赞（闭源标杆） | SaaS | 闭源 | 微商城/新零售/CRM/导购 | **有 AI**：加我智能（数字员工）、AI 经营、智能导购 |
| 微盟（闭源标杆） | SaaS | 闭源 | 微商城/智慧零售/私域 | **有 AI**：WAI 矩阵——星拓（AI 销售）、星元（私域管家）、智能客服（客服+销售双线） |

### 2.2 三条规律

1. **开源商城比的是营销功能的广度**（秒杀/拼团/砍价/分销/券/积分是标配），但全部停留在「规则引擎」层面，没有一个把商品、订单、营销数据喂给 AI。
2. **AI 能力全部在闭源 SaaS**：Shopify/有赞/微盟都把 AI 做成了两条线——客服线（问答/工单/接待）与销售线（导购/拓客/转化）。开源世界缺一个「AI 原生商城」的参照实现。
3. **客服与销售是两条产品线而非一个功能的两种配置**（详见 §三），同一厂商常以双品牌并行。SaleBot 用一套账号/RBAC/LLM 网关/合规引擎同时承载双域，工程上比 SaaS 双产品线更收敛。

### 2.3 SaleBot 商城 vs 开源商城功能矩阵

| 能力 | mall(macro) | newbee | CRMEB | lilishop | **SaleBot 现状** | 差距判定 |
| --- | --- | --- | --- | --- | --- | --- |
| SPU/SKU、购物车、订单、支付 | ✅ | ✅ | ✅ | ✅ | ✅（含条件 UPDATE 防超卖、幂等下单/支付） | 持平，工程正确性更强 |
| 类目树 | 三级 | 单级 | 多级 | 多级 | 二级（`mall_category`） | 略窄，够用 |
| 优惠券 | ✅ | plus 版 | ✅ | ✅ | ✅（满减/折扣、定向发放、`unused→locked→used`） | 持平 |
| 秒杀 | ✅ | plus 版 | ✅ | ✅ | ❌ | **缺（P1）** |
| 商品评价 | ✅ | ✅ | ✅ | ✅ | ❌ | **缺（P0）** |
| 收藏/足迹 | ✅ | ✅ | ✅ | ✅ | ❌ | **缺（P1）** |
| 积分/会员等级 | ✅ | ❌ | ✅ | ✅ | ❌ | **缺（P1）** |
| 拼团/砍价/分销 | ❌ | ❌ | ✅ | ✅ | ❌ | 不做（重型裂变营销） |
| 支付通道 | 真实网关 | 真实网关 | 真实网关 | 真实网关 | mock/balance/cod 演示三通道 | **缺真实网关（P3 适配层）** |
| 物流 | 对接快递 | 简单 | 对接 | 对接 | 只写 `logistics_no` | **缺轨迹（P3）** |
| 售后 | 退款/退货 | 退款 | 退款/退货 | 退款/退货 | 整单全额退款（余额原路退回） | **缺部分退款/退货（P2）** |
| AI 客服 | ❌ | ❌ | ❌ | 仅人工 IM | ✅ 8 节点图 + RAG + 转人工 + CSAT | **领先所有开源项** |
| AI 销售/导购 | ❌ | ❌ | ❌ | ❌ | ✅ 7 节点图 + 六阶段机 + 候选审核 | **独有** |

---

## 三、智能客服 vs 智能销售：业界区分与 SaleBot 现状

### 3.1 业界定义对照

| 维度 | 智能客服 | 智能销售 |
| --- | --- | --- |
| 业务目标 | 降本增效：7×24 接待、解答、售后闭环、满意度 | 增收转化：线索获取、商机推进、促单、客单价 |
| 对话方向 | 被动应答（inbound）：意图识别 → 知识库问答 → 多轮澄清 → 解决或转人工 → 未解决建工单 | 主动触达（outbound/导购）：需求挖掘 → 阶段推进 → 异议处理 → 逼单/复购唤醒 |
| 核心指标 | CSAT、机器人解决率、首次响应时长、工单 SLA | 线索转化率、漏斗转化、客单价/AOV、GMV、ROI |
| 产品形态 | 客服工作台（聊天/呼叫中心/工单/质检） | 外呼机器人、SCRM、销售 CRM、AI 导购 |
| AI 技术侧重 | NLU 意图、RAG 知识问答、情绪识别、AI 质检、机器人→人工无缝转接 | 线索画像/评分、话术生成、商机预测、营销物料生成 |
| 典型厂商 | 智齿（客服机器人/工单）、美洽、Udesk、网易七鱼 | 探迹（AI 拓客/外呼）、销售易、尘锋 SCRM、微盟星拓 |

**关键判断**：客服与销售不是同一套对话系统换皮，而是**两套目标函数**——客服的终点是「问题解决率」，销售的终点是「成交」。把两者揉进一条会话流会互相干扰指标归因（见 `18-商城域` §5.4 对消息中心「页签并列而非统一会话流」的论证）。

### 3.2 SaleBot 双域的对应关系（代码事实）

| 业界能力 | SaleBot 客服域 | SaleBot 销售域 |
| --- | --- | --- |
| 对话编排 | `modules/service/graph`：8 节点（inbound → intent → retrieve/tool 并行 → answer 真流式 → guard → handoff_decision → output） | `modules/sales/graph`：7 节点（inbound → intent → strategy → retrieve → answer → role_validation → output） |
| 阶段/状态机 | 会话状态 + 转人工任务状态机（`modules/service/handoff`、`modules/service/pool`） | 六阶段迁移图（`modules/sales/phase`：ACQUISITION → TRUST_BUILDING → INITIAL_CONVERSION → VALUE_EXPANSION → HIGH_STAKES → RETENTION，合法边校验 + 管理员 force 跳转） |
| 知识注入 | 外部 RAG 检索（`shared/rag`，连续失败自动转人工） | RAG + 商品卡片 + 记忆系统（预算/人数/意向事实抽取） |
| 人工协同 | 排队/加权分配（`modules/service/assignment`：load/idle/decline + jitter）、接管/拒接/转接/交还 AI、CSAT | 候选审核（自动通过 + 人工认领/改稿/驳回/投递/撤回/抽样复核），上游故障**不投递伪内容** |
| 合规 | 规则 + LLM 双层审查（`platform/compliance`），违规流式内容整体替换 | 同上 + 人设契约校验（`platform/agent/role_contract`）失败自动重写一次 |
| 指标 | CSAT 页、SLA 违约清单、客服漏斗 | 销售漏斗、阶段分布、候选审核统计 |
| 多模态 | 图片上传 → `analyze_image` 工具提取购物场景字段 | 同左 |
| 触达动作 | 工单（`platform/operations`）、帮助中心文章、公告 | 报价单/跟进任务/预约（`modules/sales/actions`） |

### 3.3 SaleBot 相对业界的短板（双域各自看）

**客服域**：
- 机器人**看不到商城数据**：`service_tools` 只按关键词命中返回「在售商品前 4 个」快照卡，没有订单/物流/退款进度查询工具——售后场景（占客服会话大头）完全答不了。
- 客服商品卡**无相关性排序**：关键词触发 + 固定取前 4，既不按用户 query 匹配，也不按类目/销量排序。
- 无 AI 质检/会话摘要：会话结束后的总结、情绪记录、工单自动填单都还没有。

**销售域**：
- 商品推荐**无检索能力**：`sales_retrieve` 对 price/product/renewal 意图同样取「在售前 4 个」，推荐话术与用户需求脱节；`cards` 结构与客服域不一致（字段为 `sku/description`，无 `id` 可跳转）。
- **对话式购物闭环缺失**：销售会话里产生了强购买意向（INITIAL_CONVERSION 及以后阶段），但卡片不能一键加购/下单，转化路径断在「用户自己再打开商城找商品」。
- 线索评分缺失：阶段机推进靠单轮意图，没有跨会话的线索分值（可基于记忆系统已有的事实 + 阶段停留时长推导）。

---

## 四、功能增补与优化总清单

优先级定义：**P0 = 差异化能力，利用已有 AI 资产，改动面小**；**P1 = 开源标配营销功能，补齐广度**；**P2 = 售后深化**；**P3 = 工程加固与真实化**。

| # | 事项 | 优先级 | 对标来源 | 一句话说明 |
| --- | --- | --- | --- | --- |
| F1 | 客服域商城工具（订单/物流/退款查询） | **P0** | 智齿/探迹均把业务系统查询作为机器人标配工具 | 售后意图注入订单上下文，机器人能答「我的订单到哪了」 |
| F2 | 销售域商品检索式推荐 | **P0** | Shopify AI Chats、有赞智能导购 | 意图 + 关键词 + 类目相关度取商品卡，卡片带跳转/加购 |
| F3 | 对话式下单（销售会话 → 确认卡 → 一键下单） | **P0** | 业界对话式商务（conversational commerce） | 转化路径从会话直达结算，复用 `checkout.preview_checkout` 与幂等下单 |
| F4 | 商品评价系统 | **P0** | 全部开源商城标配 | 确认收货后评价、评分聚合、评价展示与审核 |
| F5 | 秒杀场次（独立活动库存） | P1 | mall/CRMEB/lilishop | 限时场次 + 活动库存，与日常库存隔离 |
| F6 | 收藏与浏览足迹 | P1 | newbee/mall | `mall_favorite` 表 + 详情页收藏按钮 + 我的收藏页 |
| F7 | 积分与会员等级 | P1 | CRMEB/lilishop | 下单返积分、积分抵现、等级折扣 |
| F8 | 部分退款与退货申请 | P2 | 全部开源商城 | `mall_refund_request` 售后单，含退货物流 |
| F9 | 库存预占分离 | P3 | lilishop 大促隔离思路 | Redis 预占 + 确认扣减，替代「下单即扣 + 超时回补」 |
| F10 | 真实支付网关适配层 | P3 | 全部真实商城 | `PaymentChannel` 协议已就绪，接微信/支付宝沙箱 + 异步回调 + 对账 job |
| F11 | 物流轨迹 | P3 | 全部真实商城 | 物流公司字典 + 轨迹查询（先 mock 后对接快递 100） |
| F12 | 管理端经营看板增强 | P1 | mall 统计模块 | GMV 趋势、转化漏斗、复购率、商品动销、退款原因分布 |
| F13 | 营销自动化（加购未付款提醒、复购唤醒） | P1 | 有赞/微盟私域运营 | 复用 `mall/jobs` + `mall/notify` 扇出，人群圈选定向推送 |
| F14 | 会话 AI 质检与摘要 | P2 | 智齿 AI 质检 | 会话结束后 LLM 生成摘要 + 情绪标签 + 工单预填 |
| F15 | 双域检索增强（商品向量/ES 检索） | P2 | 业界搜索标配 | 当前商品列表检索为 SQL like，量大后需 ES/向量 |

**明确不做**（沿用上期决策并 reaffirm）：多商户/B2B2C 与分账、拼团/砍价/分销裂变、直播带货、首页可视化拖拽装修、企微/外呼对接（SaaS 重资产）、SSR/SEO 改造。

---

## 五、详细代码修改计划

> 每期独立交付、独立验收；期与期之间表结构与接口保持向后兼容。所有表结构变更新增 Alembic revision；权限码沿用 `mall:` 前缀复用既有角色；新增 WS 事件接入既有 `/ws` 管理器；金额一律走 `modules/mall/money`；时间一律 UTC 基准。

### 5.1 P0-1：客服域商城工具（F1）

**目标**：售后类会话（intent ∈ {shipping, refund, complaint, order}）中，机器人能基于**当前用户自己的**订单数据回答物流/退款/订单状态问题。

**现状问题**：`modules/service/graph` 的 `service_tools` 仅以关键词命中返回在售商品卡；`modules/service/llm_tasks.generate_service_answer` 的提示词无订单上下文通道。

**改动点**：

1. **新增模块 `modules/service/mall_tools`**（客服域读商城只读快照，沿用 18-商城域 §2 的跨域依赖边界规则，在布局门禁中追加一条放行条目）：
   - `order_status_card(account_id, order_no)`：按 `order_no` 或最近一单查 `modules/mall/service.get_order_detail`（admin_view=False），产出 `{kind: "order", order_no, status, status_label, pay_amount, shipped_at, logistics_no, items: [...]}` 卡片；返回前走 `json_value` 兜底（防 Decimal 序列化回归，教训见 18-商城域 §5.4）。
   - `refund_progress_card(account_id, order_no)`：查 `payment.status == "refunded"` 与订单状态，产出退款进度卡。
   - 只读、只查归属当前 `account_id` 的数据；查不到返回空卡（机器人走通用兜底话术），**不抛错**。
2. **改造 `modules/service/graph.service_tools`**：意图为 shipping/refund/complaint 时优先调用 `mall_tools`；命中订单卡则跳过商品卡；卡片写库前统一转 float。
3. **改造 `modules/service/llm_tasks.generate_service_answer`**：提示词新增 `order_cards` 段落与使用约束（只陈述事实，不承诺未发生的退款/物流时效）。
4. **前端**：用户端 `ServiceConversation`（`frontend/apps/user-web` 共享会话组件）支持渲染 `kind=order` 卡片（订单号、状态徽标、金额、物流单号），样式参照既有商品卡。
5. **管理端**：客服会话详情 `ServiceSessionDetail`（`frontend/apps/admin-web` service 域）同步支持该卡片渲染。

**契约**：无新端点（卡片经既有 `POST /api/v1/user/service/sessions/{session_id}/messages` 下发）；WS 事件沿用既有 `message.final` 类型扩展 `cards` 载荷。

**验收**：pytest 单测（订单卡归属校验、查不到兜底、Decimal 序列化）+ 扩展 `tests/mall_e2e_smoke.py` 或新增 `tests/test_service_mall_tools.py` 走「下单 → 支付 → 发货 → 客服会话问物流 → 断言订单卡」全链路 + Playwright 客服域用例 1 条。

### 5.2 P0-2：销售域检索式推荐 + 对话式下单（F2 + F3）

**目标**：销售机器人推荐的商品与用户需求相关；用户在销售会话内可完成「确认商品 → 一键下单/加购」。

**改动点**：

1. **新增 `modules/mall/search.py`**（商城域内能力，双域复用）：
   - `search_products(query, *, category_id="", limit=4)`：标题/副标题/详情关键词匹配（SQL like + 按 `sales/views` 排序），返回统一商品卡结构 `{kind: "product", id, title, subtitle, price, stock, image_url, product_url}`。
   - 后续 P2 可平滑替换为 ES/向量实现，调用方契约不变。
2. **改造 `modules/sales/graph.sales_retrieve`**：price/product/renewal/sales 意图改调 `search_products(text)`；卡片结构切换为上述统一结构（带 `id` 与 `product_url`，前端可跳转）。
3. **改造 `modules/service/graph.service_tools`**：商品卡同样改走 `search_products`，替换「前 4 个」逻辑。
4. **对话式下单**：
   - 新增端点 `POST /api/v1/user/sales/threads/{thread_id}/quick-order`（权限 `mall:order.create`）：载荷 `{sku_id, quantity, address_id?}`；内部复用 `modules/mall/checkout.preview_checkout` 试算 → 用户确认后（前端确认弹窗）调 `modules/mall/checkout.create_order`（生成 `request_id`，幂等）→ 返回订单快照卡写入销售消息流（Mongo `sales_messages`，`type=ai_sent`，`attachments` 带订单卡）。
   - 关键约束：**不经 AI 直接下单**——AI 只产出「建议商品卡」，下单动作必须用户显式点击确认（防 AI 幻觉下单，复用候选审核「不投递伪内容」的治理思路）。
   - 前端 `SalesConversation`（user-web 共享组件）：商品卡渲染「去购买」按钮 → 规格/数量确认弹窗（复用 `MallSpecModal` 交互）→ 确认后调 quick-order → 展示订单卡（状态 + 去支付链接跳 `/mall/orders/:id`）。
5. **记忆联动**：成交后向 `platform/memory` 写入事实（`purchased: {product_id, amount}`），销售阶段机 `VALUE_EXPANSION → RETENTION` 的判定可引用（`modules/sales/phase` 的 `RETENTION_WORDS` 机制旁路）。

**验收**：单测（search 排序与分页、quick-order 幂等重复点击、越权地址 403）+ 冒烟（销售会话消息 → quick-order → 订单创建 → 支付 → 订单卡回显）+ Playwright（销售会话发商品卡 → 点击购买 → 确认 → 订单出现在订单列表）。

### 5.3 P0-3：商品评价系统（F4）

**目标**：确认收货/完成的订单可评价，详情页展示评分与评价列表，管理端可审核/置顶/隐藏。

**改动点**：

1. **新增表 `mall_review`**：`id / order_id / order_item_id / product_id / sku_id / account_id / rating(1-5) / content / images(JSON) / status(pending/visible/hidden) / reply(商家回复) / created_at`；唯一约束 `(order_item_id, account_id)` 防重复评价；新增 Alembic revision。
2. **`modules/mall/review.py`**：创建评价（仅 `completed` 订单的明细，按快照 `order_item` 归属）、列表（按商品分页，仅 visible）、有用数累加、商家回复、管理端审核/隐藏。
3. **SPU 聚合**：`modules/mall/catalog.sync_product_aggregate` 扩展 `avg_rating / review_count` 汇总（沿用 SKU→SPU 单一来源原则）。
4. **端点**：用户端 `POST /api/v1/mall/orders/{order_id}/reviews`、`GET /api/v1/mall/products/{product_id}/reviews`；管理端 `GET /api/v1/admin/mall/reviews`、`POST /api/v1/admin/mall/reviews/{id}/moderate`。权限码 `mall:review.write` / `mall:review.moderate` 挂既有角色。
5. **前端**：订单详情页已完成的明细行加「评价」入口；商品详情页新增评价页签（评分分布 + 列表）；管理端「订单履约」页或「运营与营销」页加评价审核区。
6. **合规**：评价内容过 `platform/compliance` 规则层，命中敏感词进 `pending` 待审（复用商品上架合规复核模式）。

**验收**：单测（重复评价 409、未完成订单评价 422、审核状态流转）+ 冒烟扩展 + Playwright 1 条。

### 5.4 P1-1：秒杀场次（F5）

**目标**：管理端创建限时秒杀场次，用户端首页/详情页展示秒杀入口，秒杀下单扣**活动库存**而非日常库存。

**改动点**：

1. **新增表**：`mall_seckill_session`（`title / starts_at / ends_at / status`）与 `mall_seckill_item`（`session_id / sku_id / seckill_price / activity_stock / sold`，`(session_id, sku_id)` 唯一）。
2. **新增 `modules/mall/seckill.py`**：场次 CRUD（管理端）、场次内商品列表（用户端）、秒杀下单入口 `create_seckill_order`——**复制 `modules/mall/checkout.create_order` 的并发正确性纪律**：活动库存用条件 UPDATE（`WHERE activity_stock >= n`），日常 SKU 库存不动；支付超时复用 `mall/jobs.mall_order_expire`（回补活动库存）。优惠券与秒杀互斥（`pricing.quote_order` 加互斥断言）。
3. **端点**：用户端 `GET /api/v1/mall/seckill/sessions`、`POST /api/v1/mall/seckill/orders`；管理端场次与场次商品 CRUD。权限码 `mall:seckill.manage` / `mall:seckill.participate`。
4. **前端**：用户端首页加秒杀专区（倒计时组件）+ 秒杀结算页（SKU 锁价 `seckill_price`，复用 `MallCheckoutPage` 变体）；管理端「运营与营销」页加场次管理页签。
5. **消息**：开场前 1 小时向收藏该商品的用户定向推送（复用 `modules/mall/notify.fanout_message` + `mall_favorite`，依赖 F6 可先落地收藏再补推送）。

**验收**：并发单测（活动库存 1、并发 10 单恰 1 成功，对齐 18-商城域 §七的验证口径）+ 冒烟 + Playwright 1 条。

### 5.5 P1-2：收藏与浏览足迹（F6）

**目标**：商品详情页可收藏；「我的」页有收藏列表与最近浏览。

**改动点**：

1. **新增表 `mall_favorite`**：`account_id / product_id / created_at`，`(account_id, product_id)` 唯一；足迹直接复用 Redis（`view_token` 机制已有浏览去重，追加 zset 记录商品 ID，TTL 30 天，不入库）。
2. **`modules/mall/favorite.py`**：收藏/取消、列表（关联商品快照）、收藏数回写 SPU（`sync_product_aggregate` 扩展）。
3. **端点**：`POST/DELETE /api/v1/mall/products/{product_id}/favorite`、`GET /api/v1/mall/favorites`、`GET /api/v1/mall/browse-history`。
4. **前端**：详情页收藏按钮（心形态）、用户端「我的收藏」页、足迹横滑条（商品卡复用 `MallProductCard`）。

**验收**：单测（幂等收藏、唯一约束冲突降级为已收藏）+ Playwright 1 条。

### 5.6 P1-3：积分与会员等级（F7）

**改动点**：

1. 新增表 `mall_point_account`（余额、累计）与 `mall_point_flow`（流水，幂等键防重）；等级由累计消费阈值派生（配置进 `mall_coupon` 同款的运营配置，不建表）。
2. `modules/mall/points.py`：支付成功回调内同步发积分（`order.paid` 事件已有 notify 钩子，`modules/mall/notify.notify_order_event` 扩展积分发放）；结算试算支持积分抵现（100 积分 = ¥1，单笔抵现上限 20%，`pricing.quote_order` 扩展）。
3. 端点：`GET /api/v1/mall/points`、`GET /api/v1/mall/points/flows`；管理端积分比例配置并入「运营与营销」。
4. 前端：结算页积分抵扣开关；用户端个人中心积分卡片。

**验收**：单测（发放幂等、抵现上限、退款回收积分）+ 冒烟扩展。

### 5.7 P1-4：经营看板增强（F12）

**改动点**：`modules/mall/service.mall_stats` 扩展返回 GMV 近 30 天趋势、下单→支付→履约漏斗、复购率（二次成交用户数/成交用户数）、商品动销 TOP/滞销、退款原因分布（依赖 F8 后退款原因结构化）；管理端 `MallDashboardPage` 增加趋势图与漏斗图（共享 UI 包补充图表原语，不引重型图表库）。

### 5.8 P1-5：营销自动化（F13）

**改动点**：`modules/mall/jobs` 新增 `mall_cart_remind`（购物车有选中商品且 30 分钟未下单 → `notify.fanout_message` 定向提醒，`dedup_key=cart:{account_id}:{date}` 幂等）与 `mall_repurchase_remind`（完成订单满 30 天的同类目定向券发放）。管理端提供开关与频率配置。

### 5.9 P2：部分退款与退货（F8）

**改动点**：

1. 新增表 `mall_refund_request`：`order_id / order_item_id? / type(refund_only/return_refund) / amount / reason / status(applied/approved/rejected/received/refunded) / logistics_no / created_at`；**部分退款时订单状态不回退**，订单挂聚合退款标记。
2. `modules/mall/refund.py`：申请（用户端，按明细行）、审核（管理端）、退货收货确认、退款执行（余额原路退回，复用 `modules/mall/checkout` 的余额退款纪律；mock/cod 通道原路标记流水 `refunded`）。
3. 状态机扩展：`modules/mall/states` 增加售后子状态机（与订单主状态机分离，避免 18-商城域 §3.3 的终态语义被破坏）。
4. 端点：用户端 `POST /api/v1/mall/orders/{order_id}/refund-requests`、`GET` 列表；管理端审核/收货/退款执行。
5. 前端：订单详情页明细行「申请退款/退货」；管理端「订单履约」页售后页签。

### 5.10 P3：工程加固（F9 / F10 / F11）

- **F9 库存预占**：Redis `SET stock:hold:{sku_id} NX` 预占 15 分钟，结算确认转正式扣减；Redis 降级回退现有 DB 条件 UPDATE 路径（不许诺强一致，沿用现有降级哲学）。
- **F10 支付网关适配层**：`modules/mall/payments.PaymentChannel` 协议已定义，新增 `WechatChannel` / `AlipayChannel` 沙箱实现 + 异步回调端点（验签 + 幂等键 `order_id:method` 既有约束兜底）+ 日终对账 job（payment 流水 vs 网关账单）。配置键新增 `MALL_PAYMENT_GATEWAY`，默认仍走演示三通道。
- **F11 物流轨迹**：`logistics_no` 旁加 `logistics_company` 字典；新增 `modules/mall/logistics.py` 轨迹查询接口（先 mock 轨迹，配置 `EXPRESS100_KEY` 后对接快递 100）；客服域 F1 的订单卡扩展轨迹字段。

### 5.11 P2/P3 附加：会话 AI 质检与摘要（F14）与检索增强（F15）

- F14：客服会话关闭后异步生成摘要 + 情绪 + 待办（复用 `shared/llm` 网关与 `platform/evaluation` 裁判模式），写入 `service_sessions.summary`；管理端会话详情展示，工单创建预填。
- F15：`modules/mall/search.py` 的 SQL like 实现预留 ES/向量切换开关（`MALL_SEARCH_BACKEND=sql|es`），P2 接入外部检索时调用方零改动。

---

## 六、实施顺序与依赖图

```text
P0-1 客服商城工具 ──┐
P0-2 检索推荐+对话下单 ──┼─→ P1-1 秒杀（复用收藏/推荐位）
P0-3 评价系统 ───────┘        ↑
                              P1-2 收藏 ──→ P1-3 积分 ──→ P1-5 营销自动化
P1-4 看板增强（可与任意期并行）      │
P2 部分退款（依赖看板退款原因）←──────┘
P3 工程加固（独立，随时可插）
```

**建议节奏**：P0 三期合并为一个迭代（2 周量级）→ P1 分两个迭代 → P2/P3 按运营需要排期。

---

## 七、风险与边界

1. **跨域依赖纪律**：P0-1/P0-2 是商城域被双域读取，只允许**只读快照**与「下单编排」复用，禁止销售/客服域写商城表；布局门禁 `frontend/scripts/check_boundaries.mjs` 与后端 `scripts/check_module_imports.py` 需同步追加白名单条目。
2. **AI 幻觉下单防线**：F3 的下单动作必须用户显式确认；AI 输出不允许携带可执行下单指令（提示词约束 + 前端只渲染服务端签发的商品卡）。
3. **金额与时间纪律**：所有新增金额列 `DECIMAL(12,2)` 经 `modules/mall/money` 量化；时间一律 UTC（引擎固定 `+00:00`，序列化带后缀），禁止本地时区混写（教训见 18-商城域 §5.3）。
4. **状态机单一真相源**：新增售后子状态机不改订单主状态机字面量（`paid` 漏斗计数依赖字面量）。
5. **容量口径**：热销榜不可直接取 `product.sales`（下单即累加会虚高），沿用 `mall/hot` 的 `paid_at` 窗口口径；评价聚合同口径回写。
6. **每期末验收纪律**：pytest 单测 + `tests/mall_e2e_smoke.py` 扩展 + Playwright 用例 + 七道静态门禁（监控引用/文档死链/路径漂移/分层规范/状态块/评测集防篡改/模块可导入性）全绿，方可宣告完成。

---

## 八、验证口径模板（每期交付时填写）

| 层 | 用例 | 结果 |
| --- | --- | --- |
| 单元测试 | （新增 pytest 用例数与覆盖点） | 待跑 |
| HTTP 冒烟 | （mall_e2e_smoke 新增断言数） | 待跑 |
| 并发验证 | （如适用：活动库存 1 并发 10 单） | 待跑 |
| 前端构建与单测 | 四端 `tsc --noEmit` + `vite build` + Vitest | 待跑 |
| Playwright | （新增用例数） | 待跑 |
| 静态门禁 | 七道门禁 | 待跑 |
