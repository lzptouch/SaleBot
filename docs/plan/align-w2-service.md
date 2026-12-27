# 对齐工作流 W2：客服域

> 版本：**2026-12-26** ｜ 分支：`align/w2-service` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.2 / §4.2](comparison-analysis.md)

## 一、目标

补齐客服域的运营纵深：从「AI 应答 + 人工接管」升级为「全量质检评分、可扩展渠道、坐席 Copilot、效率指标闭环」。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `backend/app/modules/service/**`、`backend/app/prompts/service/**` |
| `backend/app/api/admin/service.py`、`backend/app/api/agent.py`、`backend/app/api/widget.py`、`backend/app/api/ws/service_handlers.py` |

共享文件规则：`backend/app/api/user.py` 客服会话端点区块；`widget.py` 的渠道 JS 重构时保持对外嵌入契约（`data-key` 属性、vid localStorage 键）不变。

## 三、对外契约（消费/被消费）

**被 W6 消费（合入前定稿）**：
- `GET /admin/service/efficiency`：`{fcr, first_response_seconds, avg_resolution_seconds, csat_avg, by_agent:[{agent_id, fcr, csat_avg}]}`；周期参数 `days` 默认 7；FCR = 无转接且无 reopen 的已解决会话占比。
- Copilot 建议（P1）：`POST /agent/sessions/{id}/suggest` → 异步生成，`GET` 轮询或 WS `service.suggestion` 事件投递 `{suggestion_id, text, citations}`。
- 质检分：`GET /admin/service/quality/{session_id}` → `{score, items:[{rule, passed, detail}]}`。

**被 W5 消费**：质检敏感词复用 `platform.compliance` 词库（只读调用，不复制）。

**依赖他人**：W7 全局限流中间件对 widget 公开端点的保护策略；W7 outbox 原语（P1 审计/质检事件，可选）。

## 四、任务拆解

### P0（一期必做）

| # | 任务 | 说明 |
| --- | --- | --- |
| W2-1 | 质检评分卡 | `service.quality` 扩展规则评分：首次响应超时、转接次数、敏感词命中（复用合规自动机）、CSAT 低分关联；产出 `quality_score` 落会话；管理端列表可按分排序 |
| W2-2 | 渠道适配器抽象 | `ChannelAdapter` 接口（`normalize_inbound / render_outbound / identity_map`）；widget 与邮件两个适配器迁移到该接口；行为不变 + 单测 |
| W2-3 | 效率指标计算 | FCR / 首次响应 / 平均解决时长 / CSAT 均值（按坐席与全局），落 `operations` 报表口径，供 §三契约 |
| W2-4 | RAG 引用质量透出 | 检索节点带回相关度分数，用户端消息卡显示引用条目与分数（字段进 WS `message.final` 扩展位，不改编码语义） |

### P1（二期）

| # | 任务 | 说明 |
| --- | --- | --- |
| W2-5 | ~~坐席 Copilot 建议~~ ✅ | 已实施：`modules/service/copilot.py`——POST 触发（新鲜建议 2 分钟内幂等复用）、GET 轮询 generating/ok/error、Redis TTL 5 分钟、LLM 不可用落 error 状态不阻塞主链路、归属坐席权限校验；prompt `service/copilot@v1`；端点 `/agent/sessions/{id}/suggest`；浏览器 e2e（17-copilot.spec）全链路通过 |
| W2-6 | ~~自动摘要填单~~ ✅ | 已实施：`quality.generate_ticket_draft`——摘要（复用幂等 generate_summary）组装工单草稿（标题+摘要+情绪+待办）落 `session.meta.ticket_draft`；坐席端「生成工单草稿」→ 可编辑 → POST /agent/tickets 创建（agent 角色补 ticket:create 权限）；浏览器 e2e（17 号 spec W2-6 用例，含截图）通过 |
| W2-7 | ~~Pre-chat 表单~~ ✅ | 已实施：widget.js 首次打开渲染选填表单（称呼/联系方式/咨询主题，`data-prechat="off"` 可关），会话建立后 localStorage 记忆不重复填；资料落 `service_sessions.session_meta`（迁移 w2_session_meta，合并语义），坐席端收件箱展示「访客资料」条；浏览器 e2e（18-prechat-widget.spec）通过 |
| W2-8 | ~~问题聚类 Top-N~~ ✅ | 已实施：`modules/service/clusters.py`——意图字段优先、为空回退确定性关键词规则分桶（退款退货/发货物流/商品咨询/支付问题/投诉建议/账号问题/其他，不依赖 LLM 可用性）；窗口内 closed 会话聚合计数/占比/平均解决时长/CSAT；`GET /admin/service/problem-clusters`；监控页聚类条形卡片（含意图/规则口径标注）；浏览器 e2e（22-problem-clusters.spec）通过 |

### P2（明确不做）

WFM 排班、WhatsApp/微信真实渠道接入（适配器接口已预留）、多语言机器人——演示形态已知边界。

## 五、契约变更声明

| 变更 | 影响面 | 需要谁评审 |
| --- | --- | --- |
| 配置键 `SERVICE_QUALITY_RULES`（评分卡权重） | `shared/config.py` | W7 |
| 指标 `salebot_service_fcr` 等 4 个 | 指标注册门禁 | W7 |
| WS 新增事件 `service.suggestion`（P1） | WS 事件命名空间 | W7（仅命名备案） |
| 迁移 `w2_service_quality.py`（会话表加质检分列） | 单头线性接线 | W7（集成窗口） |
| `shared/llm_tasks._enrich_citations` 按 score 降序排序（W2-4） | 共享呈现 helper（销售/客服共用），无签名变化 | 已实施：排序行为对两域一致生效 |

## 六、验收命令

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_help_sla_sales_widget.py tests/test_service_quality.py -q
.venv/bin/python scripts/check_layout_spec.py
.venv/bin/python -m scripts.ws_smoke   # WS 主链路含新事件
.venv/bin/python -m scripts.api_smoke
```

## 七、验收清单

- [x] 评分卡 4 类规则生效，会话质检分可查询可排序（`GET /service/quality/{session_id}` + `GET /service/quality-board`，实机验证）
- [x] 渠道适配器接口落地（`channels.py` ChannelAdapter + widget/email 两适配器），widget/邮件行为回归通过（邮件 webhook 实机走通适配器 pipeline）
- [x] 效率指标口径与 `/admin/service/efficiency` 实现一致并有 pytest（实机返回真实数据：FCR/首响/CSAT/按坐席切片）
- [x] RAG 引用分数透出到消息扩展位（score 全链路已有，`_enrich_citations` 改为按相关度降序并补测试）
- [x] 新端点进 api_smoke（实测 3 个新端点全部覆盖，covered 252→255）
- [x] 门禁、ruff、pytest 全绿（229 passed：基线 225 + 新增 4）
