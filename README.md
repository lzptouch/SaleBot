# SaleBot

销售与客服一体化系统：统一 FastAPI 后端，四个独立 React 前端，四类角色（用户 / 客服 / 审核员 / 管理员）。

## 功能说明

- **销售域**：LangGraph 话术编排 + 六阶段状态机（合法迁移守卫、热更新迁移表）；候选话术经规则 + LLM 双层合规审查后自动通过或进入人工审核（认领 / 改稿 / 驳回 / 投递 / 撤回全生命周期）；对话式下单；管道看板与按 prompt 版本切片的漏斗归因。
- **客服域**：8 节点流式问答（外部 RAG 引用、商品 / 订单卡片、真流式推送）；转人工排队与加权分配（Redis 容量预占）；坐席 Copilot 智能建议（可插入编辑）；质检评分卡与效率指标（FCR / 首响 / CSAT）；Web Widget 与邮件渠道接入（pre-chat 表单收集访客资料）；问题聚类 Top-N。
- **商城域**：SPU/SKU、库存防超卖、优惠券 / 积分 / 秒杀 / 收藏；订单状态机与售后退款子状态机（小额自动审批规则）；沙箱支付网关回调与三方对账差异单；营销事件驱动（加购提醒 / 复购唤醒，事务性 outbox）；经营看板与类目切片。
- **图像识别**：购物场景图片解析（OCR + 结构化字段提取），内容键幂等与单飞；解析置信度透传与低置信「待确认」提示；人工标注回流评测采样；解析质量看板。
- **平台支撑**：RBAC + CSRF + MFA；规则 + LLM 双层合规；评测裁判与批量评测（线上采样 → 复核入集 → 按 prompt 版本回归对比）；记忆系统（事件流 + 事实版本链）；审计与 SIEM 推送；隐私导出 / 擦除。
- **基础设施**：LLM 网关（声明式多 provider、熔断、主备、限流、按模态成本归集）；事务性 outbox + Redis Stream 任务队列（api / worker 进程分离部署）；全局限流与优雅停机；分层健康探针；Prometheus 双轨指标。

## 目录结构

```text
backend/app/modules/     业务域：service（客服）/ sales（销售）/ vision（图像）/ mall（商城）
backend/app/platform/    平台支撑：identity / knowledge / memory / compliance / evaluation / operations / audit
backend/app/shared/      共享内核：LLM 网关 / RAG / WS / DB / Redis / 限流 / outbox / 执行器
backend/app/bootstrap/   组合根：lifespan / routers / jobs / purge 注册表
frontend/apps/           四端 SPA：user（5273）/ agent（5274）/ reviewer（5275）/ admin（5276）
frontend/packages/       共享包：ui / api-client / auth / ws-client / types
deploy/docker/           数据库与全栈 Compose（含 worker 服务）
docs/                    现状分析 / 知识点 / 面试题库 / 对齐计划
```

## 使用说明

### 1. 部署数据库（MySQL / Redis / MongoDB）

```bash
docker compose -f deploy/docker/docker-compose.yml up -d
```

端口：MySQL `13307`、Redis `16380`、MongoDB `17018`。

### 2. 启动后端

```bash
cd backend
uv sync
cp .env.example .env
.venv/bin/python -m scripts.seed        # 种子数据（演示账号 / 商品 / 知识库文章）
.venv/bin/python -m app.main            # 启动 :8100，文档 /docs
```

配置真实 LLM 与外部 RAG：在 `.env` 中设置 `LLM_PROVIDERS`（声明式多 provider）与 `RAG_BASE_URL` 等，模板见 `.env.example`。未配置 RAG 时知识库接口返回 503，对话侧自动降级。

### 3. 启动四个前端

```bash
cd frontend
npm install
cd apps/user-web && npm run dev       # 用户端   http://localhost:5273
cd apps/agent-web && npm run dev      # 客服端   http://localhost:5274
cd apps/reviewer-web && npm run dev   # 审核员端 http://localhost:5275
cd apps/admin-web && npm run dev      # 管理员端 http://localhost:5276
```

四端经 Vite 将 `/api` 与 `/ws` 代理到 `8100`（可用 `SALEBOT_API_TARGET` 环境变量指向其他后端地址）；Cookie 按端隔离，同一浏览器可同时登录四端。

### 4. 演示账号

| 角色 | 账号 | 密码 |
| --- | --- | --- |
| 用户 | `user01` / `user02` | `User@123456` |
| 客服 | `agent01` / `agent02` | `Agent@123456` |
| 审核员 | `reviewer01` | `Review@123456` |
| 管理员 | `admin` | `Admin@123456` |

### 5. 全栈 Docker 一键部署（可选）

```bash
docker compose -f deploy/docker/docker-compose.app.yml up -d --build
```

四端 Nginx 镜像 + 后端 api/worker 分离进程，端口 18080~18083。

## 开发

提交前门禁与测试命令见 [CONTRIBUTING.md](CONTRIBUTING.md)；架构现状与对齐演进计划见 [docs/](docs/README.md)。
