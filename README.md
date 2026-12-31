# 🛒 SaleBot

销售与客服一体化系统 —— 统一 FastAPI 后端、四个 React 前端，覆盖
用户 / 客服 / 审核员 / 管理员四类角色。

## ✨ 功能说明

| 模块 | 能力 |
| --- | --- |
| 📞 **客服域** | 流式问答（外部 RAG 引用、商品 / 订单卡片）、转人工排队与加权分配、坐席 Copilot 智能建议（可插入编辑、引用来源、幂等生成）、Web Widget 与邮件渠道（pre-chat 访客资料收集）、质检评分卡与效率指标（FCR / 首响 / CSAT / 按坐席）、问题聚类 Top-N、自动摘要填单 |
| 💼 **销售域** | LangGraph 话术编排、六阶段状态机（外置迁移表热更新）、prompt 版本化与用量落库（16 个版本化 prompt）、规则 + LLM 双层合规审查、人工审核全流程（认领 / 改稿 / 驳回 / 投递）、对话式下单、管道看板与按 prompt 版本切片的转化漏斗 |
| 🛍️ **商城域** | SPU / SKU 与库存防超卖、优惠券（范围/来源/并发限领）/ 积分 / 秒杀（限购/批量上下架）/ 拼团 / 砍价 / 签到 / 积分抽奖、营销奖励配置（注册/下单/邀请）、分销资格/等级/关系链/佣金结算失效与月账单、提现（加密账户/多渠道/失败重试/导出）、订单与售后退款状态机（小额自动审批规则）、沙箱支付与三方对账差异单、营销事件驱动（加购提醒 / 复购唤醒，事务性 outbox + 延迟投递）、经营看板与类目切片 |
| 🖼️ **图像识别** | 购物图片解析（OCR + 结构化字段提取）、解析置信度透传与低置信「待确认」提示、人工标注回流评测采样、解析质量看板（低置信率 / 字段缺失率 / 按场景切片） |
| 🏗️ **平台支撑** | RBAC + CSRF + MFA、评测裁判与批量评测、线上采样 → 复核入集 → 按 prompt 版本回归对比（配对 t 检验）、记忆系统（事件流 + 事实版本链 + 冲突五语义）、审计与 SIEM 推送、隐私导出 / 擦除 |
| ⚙️ **基础设施** | LLM 网关（多 provider 熔断 / 主备 / 限流 / 按模态成本归集）、事务性 outbox + Redis Stream 任务队列、api / worker 进程分离部署、全局限流与优雅停机、分层健康探针、Prometheus 双轨指标 |

## 🚀 使用说明

### ① 启动数据库（MySQL / Redis / MongoDB）

```bash
docker compose -f deploy/docker/docker-compose.yml up -d
```

端口：MySQL `13307` · Redis `16380` · MongoDB `17018`

### ② 启动后端

```bash
cd backend
uv sync
cp .env.example .env
.venv/bin/python -m scripts.seed     # 种子数据（演示账号 / 商品 / 知识库文章）
.venv/bin/python -m app.main         # 启动于 :8100，接口文档 /docs
```

> 💡 在 `.env` 中配置 `LLM_PROVIDERS` 与 `RAG_BASE_URL` 可接入真实大模型与外部知识库
> （模板见 `.env.example`）；未配置 RAG 时对话自动降级，不影响其他功能。

### ③ 启动四个前端

```bash
cd frontend
npm install
npm run dev -w @salebot/user-web      # 用户端    http://localhost:5273
npm run dev -w @salebot/agent-web     # 客服端    http://localhost:5274
npm run dev -w @salebot/reviewer-web  # 审核员端  http://localhost:5275
npm run dev -w @salebot/admin-web     # 管理员端  http://localhost:5276
```

> 💡 四端经 Vite 将 `/api` 与 `/ws` 代理到 `8100`
> （可用环境变量 `SALEBOT_API_TARGET` 指向其他后端地址）；
> Cookie 按端隔离，同一浏览器可同时登录四端。

### ④ 登录演示

| 端 | 账号 | 密码 |
| --- | --- | --- |
| 用户端 | `user01` / `user02` | `User@123456` |
| 客服端 | `agent01` / `agent02` | `Agent@123456` |
| 审核员端 | `reviewer01` | `Review@123456` |
| 管理员端 | `admin` | `Admin@123456` |

### ⑤ 全栈 Docker 一键部署（可选）

```bash
docker compose -f deploy/docker/docker-compose.app.yml up -d --build
```

四端 Nginx + 后端 api / worker 分离进程（`SALEBOT_ROLE=api|worker`、
`SALEBOT_EXECUTOR=inprocess|stream`），端口 `18080`~`18083`。
