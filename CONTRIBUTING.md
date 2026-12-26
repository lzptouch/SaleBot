# Contributing to SaleBot

销售与客服一体化系统：统一 FastAPI 后端 + 四个 React 前端（用户 / 客服 / 审核员 / 管理员）。

## 目录结构

```text
backend/app/modules/     业务域：service（客服）/ sales（销售）/ vision（图像分析）/ mall（商城）
backend/app/platform/    平台支撑：identity / knowledge / memory / compliance / evaluation / operations / audit
backend/app/shared/      共享内核：LLM 网关 / RAG / WS / DB / Redis / 安全与韧性
backend/app/bootstrap/   组合根：lifespan / routers / jobs / purge / models 注册表
backend/app/schemas/     纯契约层（禁止依赖 api / modules / platform / bootstrap）
backend/scripts/         工程门禁与运维脚本
backend/tests/           单元测试与故障注入
frontend/apps/           四端应用（user / agent / reviewer / admin）
frontend/packages/       共享包（ui / api-client / auth / ws-client / types）
deploy/docker/           MySQL / Redis / MongoDB / 全栈 Compose
docs/analysis/           现状分析（事实基线与状态矩阵）
docs/knowledge/          知识点（原理 + 项目落位）
docs/interview/          面试题库
docs/plan/               实施计划
```

分层依赖由 `backend/scripts/check_layout_spec.py` 强制：`schemas` 与 `shared` 不得依赖上层，
跨域调用仅允许脚本中列出的公共契约。

## 本地开发

```bash
# 后端（Python 3.14 + uv）
cd backend
uv sync
cp .env.example .env
.venv/bin/python -m scripts.seed        # 种子数据
.venv/bin/python -m app.main            # 启动 :8100

# 前端（Node + npm workspaces）
cd frontend
npm install
cd apps/user-web && npm run dev         # 5273；其余三端 5274~5276

# 依赖数据库（MySQL 13307 / Redis 16380 / MongoDB 17018）
docker compose -f deploy/docker/docker-compose.yml up -d
```

## 提交前检查（必过门禁）

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest -q
.venv/bin/python scripts/check_monitoring_refs.py   # 指标标签引用
.venv/bin/python scripts/check_doc_links.py         # 文档死链
.venv/bin/python scripts/doc_code_scan.py           # 文档↔代码路径漂移
.venv/bin/python scripts/check_layout_spec.py       # 分层与依赖门禁
.venv/bin/python scripts/doc_status_sync.py         # 状态块同步
.venv/bin/python scripts/check_eval_set.py          # 评测集防篡改
.venv/bin/python scripts/check_module_imports.py    # 模块可导入性
```

> 注意：测试直连开发库（MySQL/Mongo/Redis）。运行 pytest 期间请勿同时启动 `app.main`
> （后台调度器的 outbox 消费者会竞争消费测试事件）；CI 中两者始终分离运行，无此问题。

前端：

```bash
cd frontend
npm run build                 # 四端生产构建
node scripts/check_boundaries.mjs   # 架构边界门禁
```

## 约定

- 代码与文档文件名一律 ASCII；正文与文档内容使用中文不受影响。
- 文档内相对链接以实际文件路径为准，`check_doc_links.py` 会校验死链。
- 变更 Alembic 表结构后提交单头线性 revision，并保持 `alembic upgrade head` 幂等。
- 种子密码与 `.env` 中的开发密钥不得用于生产。

详细现状与架构决策见 `docs/analysis/00-overview-and-baseline.md` 与 `docs/README.md`。
