# SaleBot

销售与客服一体化系统：统一 FastAPI 后端，四个独立 React 前端，四类角色（用户 / 客服 / 审核员 / 管理员）。

## 已实现

- 统一 `accounts` 账号与 RBAC：多角色、主角色落地端、登录锁定、Cookie 会话、CSRF、会话吊销、MFA（默认关闭，`MFA_ENFORCED=true` 开启）。
- LLM 网关：声明式多 provider（OpenAI / Anthropic / Gemini）、场景与成本路由、主备切换、熔断、并发与 RPM 限流、SSE 真流式、用量落库与 Prometheus 指标。
- 销售域：LangGraph 7 节点，意图/策略/人设回答全部走结构化 LLM 输出；候选自动通过与人工认领、改稿、驳回、投递、撤回、抽样复核；上游不可用时进入人工审核，不投递伪内容。
- 销售阶段机：六阶段合法迁移图、按意图单步推进、阶段历史、管理员强制跳转（非相邻阶段需 `force`）。
- 客服域：LangGraph 节点化问答，外部 RAG 引用、商品卡片、WS 上游 token 真流式、转人工、排队、自动分配、接管、拒接、转接、结束、交还 AI、CSAT。
- 多模态输入：用户销售与客服会话支持图片上传（PNG/JPEG/WebP/GIF ≤10MB），经真实 `qwen3-vl-plus` 完成 OCR 与场景理解，注入对话上下文并支持附件展示。
- 图像识别域（自 imageIdentify 迁移，2026-12-19 购物场景工具化）：封装为 `analyze_image` 工具并嵌入销售与客服会话，用户上传图片自动提取购物场景结构化字段（商品/订单/支付/物流/售后、订单号、金额、快递单号、建议回复要点）并关联订单状态驱动回复；保留内容键 MD5/批次指纹幂等、单飞与 115s 截断，已移除图像分类与人工审核功能。详见 `docs/analysis/17-vision-domain.md`。
- 分配策略：`load / idle / decline` 加权 + jitter 打分，记录候选分项与策略版本，支持在线调权与管理员改派。
- 记忆系统：事件流、客户事实抽取（预算/人数/意向）、确定性摘要，`timeline / recall / query` 查询与回答上下文注入。
- 补偿任务：常驻定时器处理排队超时、候选过期与认领租约回收；离线消息落库、WS 重连补投与用户确认。
- 运营域：工单状态机与 SLA 违约清单、公告、商品/订单/购物车、共享笔记、销售/客服漏斗、报表、监控。
- 商城×AI 双域联动（2026-12-24 P0）：客服域商城工具（订单/退款/物流状态卡，只读快照）、双域检索式商品推荐（`modules/mall/search` 统一商品卡）、销售会话对话式下单（用户显式确认 + 订单卡回写，AI 不可直接下单）、商品评价（`mall_review` + 审核三态 + 聚合回写 SPU）。
- 商城营销与运营（2026-12-24 P1）：秒杀场次（独立活动库存 + 条件 UPDATE，与日常 SKU 库存隔离）、收藏与浏览足迹（`mall_favorite` + Redis zset）、积分与会员等级（支付返积分/结算抵现/取消回补/管理端配置）、经营看板增强（GMV 趋势/漏斗/复购率/动销/退款原因）、营销自动化（加购提醒 + 复购唤醒，`dedup_key` 幂等）。
- 商城售后与工程加固（2026-12-24 P2/P3）：部分退款与退货（`mall_refund_request` 独立子状态机，订单主状态不回退）、会话 AI 质检摘要（异步生成、故障静默降级）、商品检索后端开关（`MALL_SEARCH_BACKEND=sql|es`，失败降级 SQL）、库存预占（Redis 15 分钟，体验层，DB 条件 UPDATE 仍为权威）、微信/支付宝沙箱支付通道（HMAC 验签回调 + pending 对账 job）、物流轨迹（快递单号识别 + 确定性 mock，配 `EXPRESS100_KEY` 走实时）。
- 管理域：人员管理（含客户拉黑）、角色权限、双域会话、候选审核、外部知识库代理（文本/文件上传、检索、删除）、LLM 健康/用量/连通性、LLM 评测裁判、规则+LLM 合规复核、审计与重放、隐私导出/擦除、配置、工具、运行态。
- 统一 WebSocket：`/ws`，支持 `message.send`、`message.delta`、`message.final`、`handoff.updated`、`agent.assigned`、`review.new`、`phase.changed` 等事件。

## 目录

```text
backend/app/modules/     四大核心业务域：service（客服）/ sales（销售）/ vision（图像分析）/ mall（独立商城，23 模块）
backend/app/platform/    平台支撑：identity / knowledge / memory / compliance / evaluation / operations / audit
backend/app/shared/      共享内核：LLM 网关（含视觉）/ RAG / WS / DB / Redis / 安全与韧性
backend/app/bootstrap/   组合根：lifespan / routers / jobs / purge / models 注册表
frontend/apps/*/src/features/  四端按业务域归档的页面、组件、api.ts 与懒加载路由
frontend/packages/       共享 UI（分组侧栏/图标/数据组件）、API、鉴权、WS、类型包
deploy/docker/           MySQL/Redis/MongoDB Compose
docs/analysis/           现状分析（22 篇，事实基线与状态矩阵，2026-12-24 按最新代码全面刷新）
docs/knowledge/              16 篇知识点（流程说明 + 原理讲解）
docs/interview/           9 篇面试题库（各 50 题）
```

## 部署数据库

```bash
docker compose -f deploy/docker/docker-compose.yml up -d
docker compose -f deploy/docker/docker-compose.yml ps
```

端口：MySQL `13307`、Redis `16380`、MongoDB `17018`。

## 启动后端

```bash
cd backend
uv sync
cp .env.example .env
.venv/bin/python -m app.main
```

初始化种子数据：

```bash
cd backend
.venv/bin/python -m scripts.seed
```

配置真实外部 RAG 与 LLM（RAG 不内置语料，未配置 `RAG_BASE_URL` 时知识库接口返回 503）：

```dotenv
# 真实 Kquery 实例（本机 18090，避开 SaleBot 8100）
RAG_PROVIDER=kquery
RAG_BASE_URL=http://127.0.0.1:18090
RAG_SEARCH_PATH=/ask
RAG_UPLOAD_PATH=/knowledge/upload
RAG_FILES_PATH=/knowledge/files

# 真实 LLM 主备链（与 SaleHelper / KAiSupport 相同上游）
LLM_PROVIDERS=[{"name":"deepseek-flash","kind":"openai","base_url":"https://api.deepseek.com/v1","model":"deepseek-flash","api_key_env":"DEEPSEEK_API_KEY","priority":0}]
```

后端地址：`http://localhost:8100`，文档：`http://localhost:8100/docs`。

## 启动四个前端

先安装共享依赖：

```bash
cd frontend
npm install
```

分别在四个终端启动：

```bash
cd frontend/apps/user-web && npm run dev
cd frontend/apps/agent-web && npm run dev
cd frontend/apps/reviewer-web && npm run dev
cd frontend/apps/admin-web && npm run dev
```

| 端 | 地址 |
| --- | --- |
| 用户端 | http://localhost:5273 |
| 客服端 | http://localhost:5274 |
| 审核员端 | http://localhost:5275 |
| 管理员端 | http://localhost:5276 |

四端均通过 Vite 将 `/api` 与 `/ws` 代理到 `8100`。Cookie 按端隔离（`salebot_sid_user / agent / reviewer / admin`），同一浏览器可同时登录四个端，互不覆盖。

## 演示账号

| 角色 | 账号 | 密码 |
| --- | --- | --- |
| 用户 | `user01` / `user02` | `User@123456` |
| 客服 | `agent01` / `agent02` | `Agent@123456` |
| 审核员 | `reviewer01` | `Review@123456` |
| 管理员 | `admin` | `Admin@123456` |

审核员与管理员默认**不需要**动态验证码，直接账号密码登录；如确需强制 TOTP，设置 `MFA_ENFORCED=true`，绑定接口与四端 MFA 页面仍然保留。

## 验收命令

后端单元测试与静态检查：

```bash
cd backend
.venv/bin/ruff check app scripts
.venv/bin/python -m pytest -q
```

全量后端接口验收（读取 OpenAPI 并检查所有路由均被调用）：

```bash
cd backend
# 外部 RAG 契约桩（管理端知识库端点依赖它，需先启动）
.venv/bin/python -m scripts.external_rag_stub --port 18090 &
.venv/bin/python -m scripts.api_smoke
```

商城专项端到端验收（真实 HTTP 走完下单 → 支付 → 履约闭环）：

```bash
cd backend
.venv/bin/python tests/mall_e2e_smoke.py
```

WebSocket 主链路：

```bash
cd backend
.venv/bin/python -m scripts.ws_smoke
```

图像识别域专项验收（内容键幂等、多图换顺序、越权 403、乐观锁 409、7 探针、dry-run）：

```bash
cd backend
.venv/bin/python -m scripts.image_smoke
# 视觉模型并发阶梯标定（配置视觉 provider 后执行）
.venv/bin/python -m scripts.image_probe --ramp 1,2,4,8
# MySQL/Redis 两端对账与过期审计日志清理（默认 dry-run，--apply 执行）
.venv/bin/python -m scripts.image_maintenance --days 30

# 工程门禁（指标标签 / 文档死链 / 文档漂移 / 分层规范 / 状态块 / 评测集防篡改 / 模块可导入性）
.venv/bin/python scripts/check_monitoring_refs.py
.venv/bin/python scripts/check_doc_links.py
.venv/bin/python scripts/doc_code_scan.py
.venv/bin/python scripts/check_layout_spec.py
.venv/bin/python scripts/doc_status_sync.py
.venv/bin/python scripts/check_eval_set.py
.venv/bin/python scripts/check_module_imports.py

# 二期数据资产与故障 Stub
.venv/bin/python scripts/export_eval_set.py     # 导出评测集 JSONL + SHA-256 manifest
.venv/bin/python -m scripts.external_rag_stub --self-test   # 外部 RAG 故障契约 Stub 自检
.venv/bin/python -m scripts.migrate_memory_facts            # 旧事实补数（默认 dry-run，--apply 写入）
.venv/bin/python -m alembic upgrade head        # 执行增量迁移（10 个 revision，单头线性）

# 三库灾备演练（备份→校验→恢复到 salebot_dr_restore 隔离库比对）
./scripts/dr_drill.sh

# 故障注入（断流中继 / 客户端中断 / WS 重连与取消）
.venv/bin/python tests/fault/test_dependency_down.py
.venv/bin/python tests/fault/test_ws_reconnect.py
.venv/bin/python tests/fault/test_client_abort.py
```

全栈 Docker 一键部署（自动构建后端非 root 镜像与四端 Nginx 镜像，端口 18080~18083）：

```bash
docker compose -f deploy/docker/docker-compose.app.yml up -d --build
```

四端浏览器验收（使用本机 Chrome；若开启 `MFA_ENFORCED` 会自动处理 MFA）：

```bash
cd frontend
npm run test:e2e
```

前端生产构建：

```bash
cd frontend
npm run build
```

## 本次实测结果（2026-12-24，P0~P3 商城增强后）

- 后端单元测试 **211 passed**（含商城×AI 联动、秒杀并发、积分幂等、售后状态机、网关验签等 28 个新增用例）；前端 vitest **12 passed**；Ruff 全通过（扫描 `app scripts tests`）。
- 商城专项端到端冒烟 **161 项断言全过**（真实 HTTP 走完 登录 → 浏览 → 下单 → 支付 → 积分 → 售后 → 网关回调 → 物流 全链路）；WebSocket 销售投递、客服 typing/delta/final 主链路通过。
- 四端 Playwright 浏览器测试 **27 条通过**（16 个 spec；5 条用例因上游 LLM 供应商欠费在完整套件中失败，单独复跑通过，与本仓代码无关）；四端 TypeScript 与 Vite 生产构建全部通过；前端架构边界门禁 0 违规。
- 七道后端与文档静态门禁全部 0 违规（指标引用 / 文档死链 / 代码路径漂移 / 分层规范 / 状态块同步 / 评测集防篡改 / 模块可导入性）。
- 全量 HTTP 端点 **352 个**（商城双端 94 个）；MySQL 业务表 **54 张**；Alembic 单头线性 **13 个 revision**（`alembic upgrade head` 幂等可重复执行）。
- 缺陷总账 SB-01～SB-23 全部关闭，详见 `docs/analysis/00-overview-and-baseline.md` §六。

## 运行边界

- 当前为单实例开发/演示形态；旧记忆事实可用 `migrate_memory_facts.py` 幂等补数，MySQL 表结构变更需执行 `alembic upgrade head`。
- 外部 RAG 未配置或上游故障时不再返回 500：检索降级为空证据生成，连续失败达 `RAG_FAILURE_HANDOFF_THRESHOLD` 自动转人工，可用 `external_rag_stub.py` 注入 500/超时/非法 JSON 验证。
- 种子密码与 `.env` 中的开发密钥不得用于生产。
