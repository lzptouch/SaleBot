# 对齐工作流 W7：基础设施

> 版本：**2026-12-26** ｜ 分支：`align/w7-infra` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.7 / §4.7](comparison-analysis.md)
> 特殊职责：本工作流负责人同时是**集成负责人**——契约 PR 评审、迁移单头接线、合入窗口验收（见 [alignment-overview](alignment-overview.md) §四/§五）。

## 一、目标

以 Kquery 的分布式实践为参照，把基础设施从「单进程演示形态」推进到「可水平演进的地基」：任务执行与 API 解耦、优雅停机、全局限流、outbox 原语、模态维度成本观测。本期做到「抽象到位、部署可切换」，不强制切多副本。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `backend/app/shared/**`、`backend/app/bootstrap/**` |
| `backend/app/api/system.py`、`backend/app/api/ws/common.py`、`backend/app/api/ws/router.py` |
| `backend/scripts/`（既有门禁）、`deploy/`、`.github/workflows/`、根目录配置文件、`backend/Dockerfile` |

守门职责：`shared/config.py` 全部新配置键评审；`check_layout_spec.py` 白名单变更评审；迁移 `down_revision` 终接。

## 三、对外契约（被全仓消费，冻结面前必须先行）

1. **Executor 抽象**：`Executor.submit(name, fn, *, delay)` / 周期任务注册接口；默认 `InProcessExecutor` 行为与现有 12 任务调度器一致（周期、错开抖动、异常隔离）。
2. **Outbox 原语**：域侧只依赖两个接口——`outbox.publish(event_type, payload, dedup_key=None)` 与 `outbox.consume(batch_size) -> list[Event]`；事务性由「业务表与 outbox 表同事务」保证（提供 SQLAlchemy 辅助函数）。
3. **全局限流中间件**：`X-RateLimit-*` 响应头 + 429 统一错误信封；按客户端（会话/Widget vid）令牌桶，Redis 后端，失败降级为放行 + 指标告警。
4. **模态指标**：LLM 网关全部调用指标加 `modality` 标签（`text|vision`），调用方传参即可，缺省 `text`。
5. **分层探针**：`GET /livez`（进程活）、`GET /readyz`（DB/Redis/Mongo 连通）、`GET /healthz`（含依赖深度检查），JSON 统一信封。

**依赖他人**：仅契约消费者（W3/W5 用 outbox；W1/W2/W4 传 modality）——本工作流是供给方，须最先合入。

## 四、任务拆解

### P0（一期必做）

| # | 任务 | 说明 |
| --- | --- | --- |
| W7-1 | 任务执行器抽象 | 12 个调度任务迁到 Executor 接口；单测覆盖「任务异常不影响其他任务」「in-flight 任务可等待完成」 |
| W7-2 | 优雅停机 | lifespan 关闭顺序固定：停止接流 → WS 广播关闭帧并 drain → 调度器停止派发 → in-flight 等待或按 deadline 取消 → 连接池关闭；`APP_SHUTDOWN_GRACE_SECONDS` 配置键 |
| W7-3 | 全局限流中间件 | §三契约；Widget/登录端点收紧默认配额；429 计数进指标 |
| W7-4 | 模态指标 | 网关注入 `modality` 标签；`check_monitoring_refs.py` 注册新标签维度 |
| W7-5 | 分层探针 | §三契约；`/readyz` 失败时 orchestrator（compose）不路由流量 |

### P1（二期）

| # | 任务 | 说明 |
| --- | --- | --- |
| W7-6 | Outbox 原语落地 | outbox 表（迁移 `w7_outbox.py`）+ 发布 helper + 消费 job（复用 Executor）；含死信与重试退避 |
| W7-7 | Worker 进程部署开关 | Dockerfile/compose 支持 `SALEBOT_ROLE=api|worker`（同镜像不同启动命令）；worker 角色不注册 HTTP 路由、只跑消费 job；默认 `all` 保持现状 |
| W7-8 | Redis Stream 队列 | Executor 增加 `StreamExecutor` 实现（仿 Kquery Redis Stream + 租约）；与 InProcess 可切换 |
| W7-9 | 集成窗口工具 | 迁移接线脚本：自动把各工作流 `<PARENT_HEAD>` 占位按合入顺序链成单头并跑幂等验证 |

### P2（明确不做）

MySQL 主备、多副本编排（K8s Helm）、Sentinel——演示形态已知边界；compose 已能表达 api/worker 两角色。

## 五、契约变更声明

| 变更 | 影响面 | 备注 |
| --- | --- | --- |
| 配置键 `APP_SHUTDOWN_GRACE_SECONDS`、`RATE_LIMIT_*`、`SALEBOT_ROLE` | `shared/config.py` | 本工作流自持 |
| 指标 `salebot_http_rate_limited_total`、`salebot_outbox_lag_seconds` | 指标注册门禁 | 本工作团自持并注册 |
| WS 关闭帧语义 | 既有信封扩展 | 仅新增 type，不改旧语义 |
| 迁移 `w7_outbox.py` | 单头线性 | 集成窗口自接 |

## 六、验收命令

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_reliability.py tests/test_core.py tests/fault/ -q
.venv/bin/python scripts/check_monitoring_refs.py
.venv/bin/python scripts/check_module_imports.py
.venv/bin/python -m scripts.ws_smoke
.venv/bin/python -m scripts.api_smoke
docker compose -f deploy/docker/docker-compose.app.yml config  # 编排语法校验
```

## 七、验收清单

- [ ] 12 任务全部走 Executor 接口，行为与基线一致（pytest 基线 211 全过）
- [ ] 优雅停机顺序有故障注入验证（`tests/fault/` 新增用例）
- [ ] 全局限流 429 语义与响应头有单测；Redis 故障降级验证
- [ ] `modality` 标签出现在导出指标中
- [ ] 三探针端点按契约实现且 readyz 失败可被 compose 健康检查感知
- [ ] 门禁、ruff、pytest、WS/HTTP 冒烟全绿
