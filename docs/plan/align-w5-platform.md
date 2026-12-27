# 对齐工作流 W5：平台支撑域

> 版本：**2026-12-26** ｜ 分支：`align/w5-platform` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.5 / §4.5](comparison-analysis.md)

## 一、目标

把平台能力从「安全与合规完备」补到「资产可治理」：prompt 成为带版本的注册资产、评测从离线集扩展到线上采样回流、审计获得推送通道、记忆冲突策略显式化。本工作流同时是 `app/schemas` 与迁移的守门人。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `backend/app/platform/**`、`backend/app/prompts/platform/**`、`backend/app/schemas/**` |
| `backend/app/api/admin/platform.py`、`backend/app/api/auth.py`、`backend/tests/evals/**` |

守门职责：`app/schemas` 的跨域契约评审；迁移文件 `down_revision` 正确性初审（终接由 W7 在集成窗口完成）。

## 三、对外契约（消费/被消费）

**被 W1 消费（须先于 W1-7 定稿）**：Prompt 版本注册表——`PromptRef(domain, name, version)`；`shared.prompts` 加载后写入注册表；评测 case 可绑定 `prompt_ref` 做回归切片。

**被 W1/W4 消费（须先定稿）**：线上采样 eval case schema：`{id, source:"online_sample", domain, scenario, input, expected_ref, prompt_ref, collected_at, anonymized:true}`；脱敏规则 = 移除手机号/身份证/地址正则 + 用户 ID 哈希化。

**被 W7 消费**：审计推送事件的 outbox 载荷格式 `{event:"audit.forward", audit_id, sink, payload}`。

**依赖他人**：W7 outbox 原语（审计推送、采样事件的传输层）。

## 四、任务拆解

### P0（一期必做）

| # | 任务 | 说明 |
| --- | --- | --- |
| W5-1 | Prompt 版本契约 | `PromptRef` 模型 + 注册表；`shared.prompts` 加载时校验并登记（W7 配合在加载面开钩子，契约 PR 先行）；管理端 `GET /platform/prompts` 列出全量版本 |
| W5-2 | 记忆冲突合并策略 | 把 `unified_facts` 版本链的「同键冲突」解决规则写成知识点文档（新事实覆盖 + 保留旧版本链 + 摘要失效时机）；补 pytest 固定语义 |
| W5-3 | 审计 SIEM/Webhook 推送 | `platform.audit` 写入点旁路发 outbox 事件（§三载荷）；sink 配置 `AUDIT_FORWARD_SINKS`（webhook URL 列表），失败仅告警不影响主链路 |

### P1（二期）

| # | 任务 | 说明 |
| --- | --- | --- |
| W5-4 | ~~线上采样导入~~ ✅ | 已实施：`platform/evaluation/sampling.py`——从 service（MySQL）/ sales（Mongo）会话抽样 → PII 脱敏（手机/证件/卡号/邮箱，长数字优先防截断）→ 输入哈希去重 → `eval_cases` 落库为 pending_review（带 `anonymized`/`prompt_ref` 销售域回填候选版本）；管理端「线上采样」卡片导入/复核（approve 可改场景/rubric/关键词、discard）；浏览器 e2e（19-eval-sampling.spec）通过。**设计落位**：静态 JSONL 保持防篡改基线，采样进可编辑 Mongo 层（偏离原计划写 JSONL，更贴合既有架构） |
| W5-5 | ~~评测回归切片~~ ✅ | 已实施：`platform/evaluation/regression.py`——批量评测结果绑定生成时 prompt_ref（W1-1 接线），同版本同用例取最近成绩、无效结果剔除；两版本交集配对 t 检验（手写 Simpson 积分求 t 分布 CDF，无 scipy 依赖），报告 n/均值差/t/p/Cohens d/显著性与优胜方；`GET /admin/eval/regression?a=&b=`；评测页「回归对比」卡片；浏览器 e2e（21-eval-regression.spec）通过 |
| W5-6 | ~~在线采样评估闭环~~ ✅（机制贯通） | 采样 → 复核入集 → 批量评测 → 结果聚合链路已通（W5-4/W5-5）；「结论回写文档状态块」为人工评审动作（`doc_status_sync` 机制保障一致性） |

### P2（明确不做）

多租户/工作空间体系、LaunchDarkly 级功能开关平台——演示形态已知边界；现有「配置接口 + 在线调权」已覆盖演示需求。

## 五、契约变更声明

| 变更 | 影响面 | 需要谁评审 |
| --- | --- | --- |
| `PromptRef` 进 `app/schemas` | schemas 纯契约层 | 本工作流即守门人，CI 门禁把关 |
| 配置键 `AUDIT_FORWARD_SINKS` | `shared/config.py` | W7 |
| 迁移 `w5_prompt_registry.py`（prompt 版本注册表） | 单头线性接线 | W7（集成窗口） |
| `shared.prompts` 加载钩子 | 共享层 | 契约 PR 先行，W7 评审 |

## 六、验收命令

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_security_boundaries.py tests/test_decoupling.py -q
.venv/bin/python scripts/check_eval_set.py
.venv/bin/python scripts/check_module_imports.py
.venv/bin/python scripts/check_layout_spec.py
.venv/bin/python -m scripts.api_smoke
```

## 七、验收清单

- [x] Prompt 版本注册表落地（`schemas/common/prompt_ref.py` + `platform/agent/prompt_registry.py` + `shared/prompts` 加载钩子，依赖反转），管理端 `GET /admin/platform/prompts` 实机验证列出全量 21 篇（未版本化，W1 补齐）
- [x] 非法版本格式加载即报错（`test_prompt_load_fails_on_invalid_version`）
- [x] 记忆冲突策略文档化（`docs/knowledge/17-memory-conflict-merging.md`）且有 pytest 固定五条语义（R1~R5）
- [x] 审计推送走 outbox（W7-6 原语），sink 失败抛错交退避重试、不阻塞主链路（handler 级单测 + 无 sink 空成功消费验证）
- [x] 新端点进 api_smoke 全路由覆盖（实测 prompts 路由不在 missing 列表）
- [x] （W5-4/W5-5 完成后消除）采样用例带 prompt_ref 归因键，回归切片按版本对比已实现
- [x] 门禁、ruff、pytest 全绿（225 passed）
