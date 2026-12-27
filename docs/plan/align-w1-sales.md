# 对齐工作流 W1：销售域

> 版本：**2026-12-26** ｜ 分支：`align/w1-sales` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.1 / §4.1](comparison-analysis.md)

## 一、目标

把销售域从「功能完整、工程静态」推进到「资产可治理、效果可归因」：话术 prompt 成为带版本的资产，阶段机可热配置，管道数据可支撑看板与漏斗归因。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `backend/app/modules/sales/**`、`backend/app/prompts/sales/**` |
| `backend/app/api/admin/sales.py`、`backend/app/api/reviewer.py`、`backend/app/api/ws/sales_handlers.py` |

共享文件规则：`backend/app/api/user.py` 销售会话端点区块（只追加不改他人区块）；`app/schemas` 只读（W5 拥有），销售私有 schema 放 `modules/sales/schemas.py`；新配置键声明到 §五契约，由 W7 评审。

## 三、对外契约（消费/被消费）

**被 W6 消费（第 1 批合入前必须定稿字段）**：
- `GET /admin/sales/pipeline`：按阶段聚合销售线程。响应 `{stages:[{phase, count, avg_dwell_seconds, median_dwell_seconds, converted_count}]}`；时间口径 UTC；空阶段返回 0 不计 null。
- `GET /admin/sales/funnel?prompt_version=`：漏斗各层计数 + 转化率，可按 `prompt_version` 过滤。

**被 W5 消费**：每个销售 prompt 增加 `version: "<domain>/<name>@vN"` 声明，加载时校验格式；W5 评测集以此绑定回归。

**依赖他人**：无 P0 依赖；P1 在线采样评估依赖 W5 的采样导入契约。

## 四、任务拆解

### P0（一期必做）

| # | 任务 | 说明 |
| --- | --- | --- |
| W1-1 | prompt 版本化 | 12 个销售 YAML（`prompts/sales/**`）加 `version` 字段；`shared.prompts` 加载时校验 `^[\w-]+/[\w-]+@v\d+$`；版本进 LLM 调用日志与用量落库 |
| W1-2 | 阶段机迁移表外置 | `VALID_TRANSITIONS` 与高风险直达边移到配置（管理端配置接口读写 + YAML 默认值）；`phase_registry` 启动时加载并校验「外置表 ⊇ 内置默认」；守卫逻辑不变 |
| W1-3 | 迁移表热更新回归 | 管理端改配置后无需重启生效；补 pytest：非法配置被拒、热更新后新迁移立即生效、守卫仍拦截非法跳转 |
| W1-4 | 阶段停留时长统计 | 阶段历史已有，落聚合字段（当前阶段进入时间、累计停留）；为 §三管道契约提供数据 |

### P1（二期）

| # | 任务 | 说明 |
| --- | --- | --- |
| W1-5 | ~~管道看板 API~~ ✅ | 已实施：`modules/sales/pipeline.py::build_pipeline` + `GET /admin/sales/pipeline`（六阶段计数/平均/中位停留/转化数，口径见模块 docstring） |
| W1-6 | ~~漏斗按 prompt 版本归因~~ ✅ | 已实施：候选表加 `prompt_version` 列（迁移 w1_sales_prompt_version），生成时经 `prompt_ref_var` 绑定；`GET /admin/sales/funnel?prompt_version=` 四层漏斗 + auto/human 拆解 |
| W1-7 | ~~在线采样评估对接~~ ✅（W5-4 承接） | 销售域采样已支持 prompt_version 回填（`sample_online("sales")`），线上会话→待复核用例→批量评测链路贯通 |

### P2（明确不做）

多渠道销售触达（微信/电话/邮件序列）、Gong 式会话智能（转写/tracker）、成交预测模型——记录为演示形态已知边界。

## 五、契约变更声明

| 变更 | 影响面 | 需要谁评审 |
| --- | --- | --- |
| 配置键 `SALES_PHASE_GRAPH`（外置迁移表） | `shared/config.py` | W7 |
| 指标 `salebot_sales_phase_dwell_seconds`（标签：phase） | `check_monitoring_refs.py` 注册 | W7 |
| 迁移文件 `w1_sales_phase_dwell.py`（线程表加停留时长列） | 单头线性接线 | W7（集成窗口） |

## 六、验收命令

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_phase_commerce.py tests/test_phase2.py tests/test_core.py -q
.venv/bin/python scripts/check_layout_spec.py
.venv/bin/python scripts/check_module_imports.py
.venv/bin/python -m scripts.api_smoke   # 全路由冒烟覆盖新端点
```

## 七、验收清单

- [x] 15 个销售 prompt 全部带版本（`version: "sales/<path>@v1"`）且加载校验生效（非法版本启动报错，W5 钩子校验）
- [x] 版本进 LLM 用量落库：`prompt_scope` 上下文经 `prompt_ref_var` 写入 `llm_usage.prompt_version`（strategy/answer/intent 三处调用已绑定）
- [x] 迁移表外置（`SystemConfig.sales.phase_graph`）+ 热更新（15s TTL + PUT 强制刷新，无需重启）+ 「外置 ⊇ 内置默认」校验
- [x] 热更新回归：新增边立即生效、缺内置边 422、坏配置回退内置并记录错误、非法跳转仍被守卫拦截（4 条 pytest）
- [x] 阶段停留时长统计落地（`compute_dwell`/`dwell_for_thread` 从 phase_history 计算，无 MySQL 变更；原计划的 w1 迁移取消）
- [x] 管理端 `GET/PUT /admin/sales/phase-graph`（实机验证 GET builtin → 幂等 PUT → source=config）
- [x] 新端点进 api_smoke（covered 255→257）；门禁、ruff、pytest 全绿（233 passed）
