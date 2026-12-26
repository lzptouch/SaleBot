# 对标分析与差距总览

> 版本：**2026-12-26**
> **定位**：盘点 SaleBot 现有功能，与同类项目做「功能差距」与「实现方法差距」两层对比，并作为对齐计划（`alignment-overview.md` + 7 篇 `align-w*.md`）的依据。
> **信息来源**：本仓事实基线见 [00-overview-and-baseline](../analysis/00-overview-and-baseline.md)；Kquery 结论来自其 README 与架构文档（本工作区可读）；Dify / Coze / Chatwoot / Intercom Fin / Zendesk / Gong / Agentforce 结论来自公开资料的架构级事实（功能清单级别的对比，不涉及版本细节，不易过时）；KAiSupport / SaleHelper 为同源兄弟项目，本机不可读源码，仅作定位参照、不作具体断言。
> **表达纪律**：本篇按 [00-overview-and-baseline](../analysis/00-overview-and-baseline.md) 的口径，使用模块名、路由、表名、配置键与指标名，不写源码文件路径或行号。

---

## 一、本项目能力全景（按域速览）

| 域 | 核心能力 | 事实基线 |
| --- | --- | --- |
| 销售 | LangGraph 7 节点候选生成；六阶段状态机与守卫；意图/策略/人设结构化输出；11 项门槛自动通过；人工审核（认领/改稿/驳回/投递/撤回/抽样复核）；记忆注入（预算/人数/意向）；对话式下单 | [05-sales-phase-machine](../analysis/05-sales-phase-machine.md)、[08-agents-and-tools](../analysis/08-agents-and-tools.md) |
| 客服 | LangGraph 8 节点流式问答；外部 RAG 引用与商品卡；转人工、排队、加权分配、接管/拒接/转接/交还 AI；CSAT；SLA 与工单；帮助中心；AI 质检摘要（异步） | [04-conversation-orchestration](../analysis/04-conversation-orchestration.md)、[09-human-ai-collaboration](../analysis/09-human-ai-collaboration.md) |
| 商城 | SPU/SKU、库存条件 UPDATE + Redis 预占；优惠券/积分/会员等级；秒杀、收藏足迹；售后退款独立子状态机；沙箱支付与网关回调；物流轨迹；营销自动化（加购提醒/复购唤醒）；经营看板 | [18-mall-domain](../analysis/18-mall-domain.md) |
| 图像识别 | `analyze_image` 工具（3 节点流水线）；购物场景结构化字段提取；内容键 MD5/批次指纹幂等；单飞与 115s 截断 | [17-vision-domain](../analysis/17-vision-domain.md) |
| 平台支撑 | RBAC + CSRF + MFA；审计与重放；隐私导出/擦除；规则 + LLM 双层合规；评测裁判与显著性检验；LLM 健康/用量；知识库代理（外部 RAG）；配置/工具/运行态 | [10-evaluation-and-quality](../analysis/10-evaluation-and-quality.md)、[11-security-and-compliance](../analysis/11-security-and-compliance.md) |
| 前端 | 四端 SPA（用户/客服/审核员/管理员）；共享包（ui/api-client/auth/ws-client/types）；WS 指数退避重连；多端 Cookie 隔离；可嵌入 Web Widget 与邮件 Webhook | [14-concurrency-and-capacity](../analysis/14-concurrency-and-capacity.md) 姊妹篇 |
| 基础设施 | 单进程 FastAPI；12 任务进程内调度器；LLM 网关（声明式多 provider、熔断、主备、限流）；双轨 Prometheus 指标；DR 演练脚本；七道静态门禁 + CI | [01-system-architecture-and-runtime](../analysis/01-system-architecture-and-runtime.md)、[13-observability-and-cost](../analysis/13-observability-and-cost.md)、[16-deployment-and-operations](../analysis/16-deployment-and-operations.md) |

---

## 二、对标对象与选型理由

| 对标 | 类型 | 选取理由 | 主要对比域 |
| --- | --- | --- | --- |
| **Dify** | 开源 LLM 应用平台 | 国内应用最广的自托管 LLM 平台，workflow / RAG / prompt IDE / 插件市场 / 观测体系完整 | 平台支撑、销售与客服的编排方式、prompt 工程 |
| **Coze（扣子）** | Bot 构建平台 | 插件生态、多渠道发布、长期记忆、卡片交互的代表 | 销售渠道触达、插件/工具生态、记忆产品化 |
| **Chatwoot** | 开源客服套件 | 开源客服的事实标杆：全渠道收件箱、自动化规则、帮助中心、报表 | 客服域功能全景、前端工作台 |
| **Intercom Fin / Zendesk AI** | 商业 AI 客服 | 自主解决（Autonomous Resolution）、坐席 Copilot、QA 质检、WFM 的行业定义者 | 客服 AI 深度、质检、运营报表 |
| **Gong / Salesforce Agentforce** | 销售智能 | 会话智能（转写/tracker/预测）、CRM 原生销售 Agent 的代表 | 销售域功能上限、管道管理 |
| **Kquery** | 本工作区 RAG 服务 | 唯一可读的同源项目，分布式生产级 RAG 的真实参照 | 基础设施、知识检索、事件驱动架构 |
| **KAiSupport / SaleHelper** | 同源兄弟项目 | 与 SaleBot 共用 LLM 上游的姊妹系统 | 仅定位参照，不作具体断言 |

---

## 三、功能差距矩阵

差距级别：**✕ 缺口**（完全没有）、**△ 部分**（有雏形或相邻能力）、**◻ 对齐**（与标杆同水位）。

### 3.1 销售域（对标：Coze 发布渠道、Dify 编排、Gong 会话智能、Agentforce 管道）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| 会话式销售话术编排 | 7 节点图 + 六阶段状态机，结构化输出 | Dify 可视化 workflow、Agentforce 销售 playbook | ◻（编排深度已对齐，可视化编辑是产品层差异） |
| 候选人机协同投递 | 11 项门槛 + 人工审核全生命周期 | 业界普遍弱于本项目（多数为全自动或全人工） | ◻ |
| 多渠道触达 | 仅站内会话 | Coze 一键发布微信/飞书/钉钉/网页；Agentforce 邮件/电话 | ✕ |
| 话术版本管理与 A/B | prompt 为 YAML 静态文件，无版本/灰度/效果归因 | Dify prompt IDE 版本回滚 + 发布流；Coze  Bot 版本 | ✕ |
| 销售管道（Pipeline）视图 | 阶段机有状态，但无 deal 看板、无阶段停留时长统计 | Agentforce/Gong pipeline board | ✕ |
| 会话智能分析 | 记忆系统抽取预算/人数/意向事实 | Gong：转写、关键词 tracker、成交预测、辅导评分 | ✕ |
| 成交预测与漏斗归因 | 有销售漏斗报表（运营域），无按话术版本/渠道归因 | Gong forecasting、Dify 应用级 analytics | △ |
| 外呼/邮件等主动触达 | 营销自动化仅站内消息（加购提醒/复购唤醒） | 智能外呼 + 邮件序列（销氪/探迹） | ✕ |
| 阶段机可配置化 | 迁移表与守卫为代码内常量 | Dify 编排画布可热改 | △（可配置化是产品形态差异，非正确性差距） |

### 3.2 客服域（对标：Chatwoot、Intercom Fin、Zendesk AI）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| AI 流式问答 + 转人工 | 8 节点图、RAG 引用、真流式、完整转人工状态流 | Fin 自主解决 + handoff | ◻ |
| 排队与智能分配 | Redis Lua 容量预占 + load/idle/decline 加权 | Zendesk omnichannel routing | ◻ |
| 坐席实时 Copilot | 无（AI 质检摘要为异步、面向管理端） | Fin Copilot：实时建议回复、自动摘要填单 | ✕ |
| 全渠道接入 | 可嵌入 Web Widget + 邮件 Webhook（硬编码两渠道） | Chatwoot 渠道适配器体系（WhatsApp/微信/邮件/网页十余种） | △ |
| 客服质检体系 | AI 摘要 + 合规审查在销售域；客服会话无全量质检分 | Zendesk QA：全量会话规则质检、评分卡 | ✕ |
| 运营报表深度 | 有监控页与漏斗 | 首次响应时长、解决时长、FCR（一次解决率）、问题聚类 Top-N | △（指标有部分，聚类与 FCR 缺） |
| Pre-chat 表单与线索收集 | 无会话前信息收集 | Chatwoot pre-chat form、Intercom 自定义字段 | ✕ |
| 排班与工时（WFM） | 无 | Zendesk WFM | ✕（演示形态可不做） |
| 帮助中心 | 有（知识库对外查询） | Chatwoot 公开门户 + 文章搜索 | ◻ |

### 3.3 商城域（对标：有赞/微盟/Shopify 的能力面）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| 商品/订单/库存核心 | SPU/SKU、条件 UPDATE 防超卖、独立售后状态机 | 有赞/Shopify 核心交易 | ◻（演示深度已足够） |
| 支付 | 余额/模拟/货到付款 + 微信支付宝沙箱网关回调 | 真实通道 + 对账清结算 | △ |
| 营销玩法 | 优惠券/秒杀/积分/会员等级/营销自动化 | 拼团、分销、直播、砍价 | △（按演示定位选取） |
| 搜索与推荐 | SQL/ES 检索式推荐、后端开关 | 学习排序 + 召回/排序两阶段推荐 | △ |
| 多店铺/多租户 | 单店 | 有赞多店铺体系 | ✕（演示形态可不做） |
| 履约 | 单仓发货、物流轨迹（mock/快递100） | 拆合单、多仓、运费模板 | △ |

### 3.4 图像识别域（对标：通用多模态解析服务）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| 单图购物场景解析 | 内容寻址幂等 + 结构化字段 + 订单联动 | 通用品类 | ◻（场景聚焦，边界清晰） |
| 多文件/文档解析 | 仅图片 | PDF/Excel/多图批次 | ✕ |
| 解析置信度与自检 | 无置信度输出，直接信任模型 | 自检节点 + 置信度拒答 | △ |
| 人工纠错回流 | 无标注回流闭环 | 标注平台 → prompt/模型迭代 | ✕ |
| 独立视觉网关 | 走 LLM 网关统一出口 | 专用多模态网关（独立配额/路由） | △（网关已统一，视觉配额维度缺） |

### 3.5 平台支撑域（对标：Dify 平台能力）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| RBAC + 安全基线 | RBAC/CSRF/MFA/字段加密/登录锁定 | Dify 工作空间成员角色 | ◻ |
| 合规审查 | 规则 + LLM 双层、流式拦截边界 | Dify 内容审核插件 | ◻ |
| 评测 | 裁判服务 + 显著性检验 + 防篡改门禁 | Dify 应用内评测 + 标注 | ◻（离线评测对齐，在线采样评估缺） |
| Prompt 版本/发布流 | YAML 文件 + git 管理 | Dify 版本化 + 一键回滚 + 发布 | ✕ |
| 链路追踪（Tracing） | Langfuse 客户端仅存残留引用，未接线 | Dify 全链路 trace UI | ✕ |
| 租户体系 | 单组织 | Dify 工作空间多租户 | ✕（演示形态可不做） |
| 审计导出 | 审计 + 重放 | SIEM 导出/Webhook 推送 | △ |
| Feature Flag/灰度 | 配置接口 + 在线调权（分配策略） | LaunchDarkly 式开关体系 | △ |
| 记忆产品化 | 事件流 + 事实 + 确定性摘要 | Coze 长期记忆/变量表 | ◻（工程实现完整，缺冲突合并策略文档化） |

### 3.6 前端四端（对标：Chatwoot 管理台、Intercom 工作台）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| 分角色工作台 | 四端 SPA + 共享包 + 懒加载路由 | Chatwoot 统一收件箱 | ◻（分端是本项目定位差异） |
| 坐席工作台形态 | 分页面（队列/会话/工单） | 统一收件箱流式处理 | △ |
| 移动端 | 无 H5/PWA | Chatwoot 移动 SDK | ✕（演示形态可不做） |
| i18n | 纯中文 | Chatwoot 20+ 语言 | ✕（演示形态可不做） |
| 管理端自定义报表 | 固定看板 | 拖拽仪表盘 | ✕ |
| 消息富呈现 | 文本 + 卡片 + 图片 | 富文本/Markdown/表情/文件 | △ |
| 测试覆盖 | vitest 12 用例 | — | △ |

### 3.7 基础设施与工程（对标：Kquery 生产化、Dify 部署形态）

| 能力项 | SaleBot 现状 | 标杆参照 | 差距 |
| --- | --- | --- | --- |
| LLM 网关 | 声明式多 provider、熔断、主备、并发/RPM 限流、用量落库 | Dify 多模型供应 | ◻ |
| 部署形态 | 单进程单事件循环 | Kquery api/worker 角色分离 + 队列削峰；Dify 多进程 | ✕ |
| 任务体系 | 12 任务进程内调度器（30s 轮询） | Kquery Redis Stream + 事务性 outbox | △ |
| 健康探针 | 基础存活检查 | Kquery livez/readyz/healthz 分层探针 | △ |
| 优雅停机与无状态化 | 未系统化处理 | 生产基线 | ✕ |
| 数据库 | MySQL 单实例 | Kquery PG 主备 | ✕（演示形态可不做） |
| 全局限流与配额 | 网关级 RPM；API 层无全局限流 | Kquery Redis 全局并发闸门 | △ |
| 观测 | 双轨 21 指标族 + 日志 | 指标 + trace + 告警 | △（trace 缺，见 3.5） |
| 工程门禁 | 七道门禁 + CI 全绿 | — | ◻（强于多数同类项目） |

---

## 四、已有功能的实现方法差距

「实现方法差距」指**功能已有、路线不同**的部分——这类差距不改功能清单，但影响可维护性、可靠性与演进速度。按域归纳，均给出对齐建议与归属工作流。

### 4.1 销售域

1. **阶段机推进为「单意图单步」**：`phase_predicates` 每轮只判定一次意图并推进一条边。Agentforce playbook 支持并行试探多分支。对齐建议：保持单步（可解释、防震荡），但把迁移表外置为配置 + 增加回归用例 → W1。
2. **话术 prompt 为静态 YAML**：无版本号、无效果归因。Dify 把 prompt 当资产治理。对齐建议：prompt 增加 `version` 字段与加载时校验，评测集绑定 prompt 版本 → W1 主导、W5 评测配合（契约）。
3. **候选投递幂等基于库内状态机**：正确但同步阻塞路径较长；高并发下可引入 outbox 投递（见 4.7）。本期保持 → W1 仅补充文档。

### 4.2 客服域

1. **质检为异步摘要而非全量评分**：Gong/Zendesk QA 式全量规则质检缺失。对齐建议：在 `service.quality` 基础上加规则评分卡（响应时长、转接次数、敏感词、CSAT 关联），复用平台合规敏感词自动机 → W2。
2. **渠道为硬编码（Widget JS + 邮件 Webhook）**：Chatwoot 的渠道适配器（每渠道一个 normalizer）更利于扩展。对齐建议：抽象渠道接入点，新增渠道只加适配器 → W2。
3. **RAG 故障语义分层已正确**（未配置 vs 上游故障），优于多数同类直接 500；差距在**引用质量呈现**（无引用置信度/相关度向用户端透出）→ W2。

### 4.3 商城域

1. **营销自动化为常驻轮询 job**：Kquery 用事务性 outbox 保证「业务写入与事件发布同生共死」。对齐建议：引入轻量 outbox 表（`mall_outbox`），job 改消费 outbox，保留轮询兜底 → W3（表结构经 W5 迁移接线）。
2. **检索式推荐为 SQL/ES 开关**：对齐两阶段（召回→排序）留接口即可，不引入学习排序 → W3 记为已知边界。

### 4.4 图像识别域

1. **幂等设计（内容键 + 批次指纹）已是标杆级**，强于多数同类；差距在**结果置信度**与**人工纠错回流**。对齐建议：解析结果增加 `confidence` 透传与低置信人工标注端点 → W4。
2. **视觉调用与文本共用 LLM 网关**：配额/成本无法按模态拆分。对齐建议：网关 metrics 增加模态维度标签（`modality=vision`），不接独立网关 → W7 指标 + W4 传参（契约）。

### 4.5 平台支撑域

1. **评测为离线一次性**：Dify 支持在线采样回流。对齐建议：评测集增加「线上采样导入」脚本（从 Mongo 事件流抽样脱敏入 eval set）→ W5。
2. **审计缺推送通道**：对齐建议：审计写入点已统一（`platform.audit`），增加 Webhook/SIEM 导出配置即可 → W5。
3. **记忆事实无冲突合并策略文档**：`unified_facts` 版本链已有，需补「冲突解决」知识点文档 → W5。

### 4.6 前端

1. **组件测试密度低**（12 vitest）：对齐建议：共享包（ui/ws-client/api-client）先补契约级测试 → W6。
2. **管理端看板固定**：不做拖拽仪表盘（演示定位），但补充「客服效率指标卡」（FCR、首次响应）展示位 → W6（数据来自 W2 指标契约）。

### 4.7 基础设施

1. **进程内调度器是最大单点**：12 任务全在 app 进程。Kquery 的 api/worker 分离 + Redis Stream 是清晰参照。对齐建议：分两步——(a) 任务执行器抽象（Executor 接口 + 进程内实现）；(b) 独立 worker 进程消费 Redis Stream。本期做到 (a) + 保留 (b) 的部署开关 → W7。
2. **无优雅停机**：lifespan 关闭顺序、WS 连接 drains、调度器 in-flight 任务处理需补齐 → W7。
3. **API 层无全局限流**：网关限流只保护 LLM 出口。对齐建议：中间件级全局限流（Redis 令牌桶，仿 Kquery 全局闸门）→ W7。
4. **无 outbox 基础设施**：4.3 商城事件、候选投递、审计推送都想要 outbox。由 W7 提供 outbox 原语（表 + 发布 job），各域消费 → W7 原语 + W3/W5 使用（契约）。

---

## 五、差距收敛策略与优先级

- **P0（对齐计划一期）**：投入小、收益直接、可并行落地的差距——客服质检评分卡、渠道适配器抽象、prompt 版本字段、营销 outbox、网关模态指标、全局限流中间件、优雅停机、任务执行器抽象、前端共享包测试。
- **P1（二期）**：需要跨工作流契约协调的——坐席 Copilot（W2+W6）、管道看板（W1+W6）、评测线上采样（W5+W7 outbox）、图像置信度（W4+W6）、SIEM 导出（W5+W7）。
- **P2（明确不做或缓做）**：多渠道销售触达真实接入（微信/电话）、学习排序推荐、多租户、WFM、移动端、i18n、拖拽仪表盘、真实支付通道——记录为「演示形态已知边界」，避免范围蔓延。

每条 P0/P1 任务已拆入对应工作流文档，见 [alignment-overview](alignment-overview.md)。

---

## 六、对齐计划导航

| 文档 | 内容 | 拥有边界 |
| --- | --- | --- |
| [alignment-overview](alignment-overview.md) | 并行编排总则：分工矩阵、契约冻结区、分支与集成顺序、迁移接线规则、完成定义 | — |
| [align-w1-sales](align-w1-sales.md) | 销售域对齐：prompt 版本化、阶段机配置化、管道看板后端 | 销售模块与路由 |
| [align-w2-service](align-w2-service.md) | 客服域对齐：质检评分卡、渠道适配器、Copilot、效率指标 | 客服模块与路由 |
| [align-w3-mall](align-w3-mall.md) | 商城域对齐：营销 outbox、搜索排序接口、支付对账增强 | 商城模块与路由 |
| [align-w4-vision](align-w4-vision.md) | 图像域对齐：置信度透传、标注回流、多文件批次 | 图像模块与路由 |
| [align-w5-platform](align-w5-platform.md) | 平台域对齐：评测线上采样、审计推送、记忆冲突策略、prompt 契约 | 平台模块与 schemas |
| [align-w6-frontend](align-w6-frontend.md) | 前端对齐：共享包测试、效率指标卡、富文本消息、看板展示位 | frontend/ 全部 |
| [align-w7-infra](align-w7-infra.md) | 基础设施对齐：执行器抽象、优雅停机、全局限流、outbox 原语、模态指标 | shared/bootstrap/deploy/CI |
