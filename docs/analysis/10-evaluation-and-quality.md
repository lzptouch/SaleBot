# 10 · 评测与质量

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：规则裁判、LLM Judge、统计检验与 A/B
> - 状态：**🟡 部分实现**
> - 实现证据：`evaluation`、`JudgeService`、评测集防篡改门禁
> - 关键缺口 / 偏差：评测集已导出 JSONL 并加 SHA-256 门禁；A/B 分桶与显著性比较未接入 API
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐步说明管理端评测闭环（场景、用例、规则裁判、LLM Judge、批量运行）、纯 Python 统计检验、A/B 分桶，以及移植评测组件的断链现状。
> **事实基准**：2026-12-13 当前代码，按 评测域、Judge 服务、统计模块、A/B 分桶、评测目录与结果存储的实现单元 逐函数核对。

---

## 一、双轨评测体系与可用边界

SaleBot 存在两套评测代码：

1. **管理端实际使用的评测域**（评测域）：通过 `/api/v1/admin/eval/*` 8 个接口提供场景列表、用例管理、单条裁判、批量运行与历史查询。
2. **文件目录驱动的评测服务族**（`services/eval/`）：包含 Rubric 目录、执行器、生成指标、结果存储与统计模块。其中只有 `JudgeService`、统计模块、A/B 分桶模块 可用，其余存在依赖断链。

```mermaid
flowchart TB
    subgraph ADMIN["管理端评测闭环（可用）"]
        C["内置 9 条 + Mongo eval_cases 自定义用例"]
        R["规则裁判 _score_case（关键词覆盖率）"]
        J["LLM 裁判 judge_with_llm → JudgeService"]
        B["批量运行 start_batch_run"]
        DB[("Mongo eval_runs / eval_results")]
        C --> R
        C --> J
        C --> B --> J
        J --> DB
    end
    subgraph PORTED["移植评测服务族（部分断链）"]
        CAT["catalog（指向不存在的仓库根 tests/evals）"]
        GEN["generation_metrics（导入缺失模块，不可运行）"]
        RUN["EvalRunner（默认 subject 依赖缺失）"]
        ST["统计模块（统计检验完整可用）"]
        EXP["A/B 分桶模块（SHA-256 稳定分桶，未接主链路）"]
    end
```

---

## 二、评测集与规则裁判

### 2.1 用例来源

- **内置用例**：硬编码 6 个场景共 9 条用例：
  - `sales_price`（价格咨询）、`sales_renewal`（续费）；
  - `service_return`（退货）、`service_logistics`（物流）；
  - `handoff`（转人工）、`compliance`（合规）。
  每条包含 `input / expected_keywords / reference_answer / rubric` 等字段。
- **自定义用例**：Mongo `eval_cases`，字段由 `save_db_case` 写入，支持按 `scene` 过滤。

### 2.2 规则裁判 `_score_case` 的每一步

1. 将模型回答转小写，遍历期望关键词，统计命中数。
2. `score = 命中数 / 关键词总数 × 100`。
3. 若回答命中合规 `needs_review` → `score × 0.7`；命中 `blocked` → `score = 0`。
4. 按分数段映射等级：通常 ≥85 为 A、≥70 为 B、≥60 为 C、其余 D（以代码阈值为准）。
5. 返回 `score`、`grade`、`matched / missing` 与合规标记。

> 规则裁判是词面命中，不理解语义；同义表达会被判为缺失，因此只适合作为快速冒烟，不适合作为最终质量结论。

### 2.3 单条 LLM 裁判 `judge_with_llm`

1. 取用例（内置或 `eval_cases`），组装 Rubric 与参考答案。
2. `JudgeService.judge()` 调 `get_gateway().chat_json(scene='eval')`，要求输出 4 个维度 1~5 分。
3. 校验维度名与分值范围；非法则 `invalid=True`，`overall=None`。
4. 加权：`fact_discipline 0.35 + alignment 0.25 + human_likeness 0.20 + actionability 0.20`。
5. `blocked` 时总分封顶 20；1~5 分折算百分制。
6. 结果写 Mongo `eval_results`（含 `case_id / judge / dimensions / overall / rationale / invalid`）。

### 2.4 批量运行 `start_batch_run` 的真实口径

1. 未传 `case_ids` 时取全部内置用例 id。
2. 后台任务逐条：
   - 若用例有 `reference_answer`，**直接把参考答案当被测答案**；
   - 否则调用 `generate_sales_answer`（只调回答节点，不经过意图/策略/RAG/商品/记忆的完整图）；
   - 再走 `JudgeService` 评分。
3. 运行记录写 Mongo `eval_runs`，包含总数、完成数、汇总分与逐条结果。
4. **口径风险**：批量分数既不是完整链路效果，也可能评的是参考答案；对外引用时必须说明。

---

## 三、LLM Judge 的 Rubric 与校验

`rubric_private_chat_v1.yaml` 的 4 个维度：

| 维度 | 权重 | 评估点 |
| --- | ---: | --- |
| `fact_discipline` | 0.35 | 是否只使用给定事实、不编造价格/政策/承诺 |
| `alignment` | 0.25 | 是否回应用户真实意图与情绪 |
| `human_likeness` | 0.20 | 是否自然、不过度模板化 |
| `actionability` | 0.20 | 是否给出可执行的下一步 |

`JudgeService` 的严格校验：

- 必须返回 JSON 对象；
- 维度名必须与 Rubric 完全一致，缺一或多一都判 `invalid`；
- 分值必须是 1~5 的整数；
- 加权总分再折算百分制；
- `summarize` 统计 `valid_count / invalid_count / invalid_rate`，无效样本不参与平均。

> 另有一份 `eval_judge.yaml`（0~100 分制、维度为 accuracy/helpfulness/compliance/clarity），与 `JudgeService` 不是同一套，当前未接线。

---

## 四、统计显著性检验（统计模块）

纯 Python 实现，仅依赖 `math`：

| 方法 | 实现要点 | 输出 |
| --- | --- | --- |
| `mean / stdev` | 样本均值与样本标准差（`n-1`） | 基础统计量 |
| `normal_cdf` | `0.5 * erfc(-x/√2)` | 正态 CDF |
| `_betacf / _betainc` | Lentz 连分数计算正则化不完全 Beta 函数 | t 分布基础 |
| `t_cdf / t_two_sided_p` | 由 Beta 函数得到 t 分布 CDF 与双尾 p 值 | p 值 |
| `_t_critical` | 二分搜索临界值 | 置信区间 |
| `paired_t_test` | 差值均值 / 标准误，df=n-1；差值为 0 时退化 | `TTestResult` |
| `welch_t_test` | 独立样本、方差不齐，Welch–Satterthwaite 自由度 | `TTestResult` |
| `proportion_z_test` | 池化比例 z 值；非池化标准误算 CI | `ProportionResult` |
| `bootstrap_ci` | 固定种子 42，2000 次有放回重采样 | 分位数 CI |
| `required_sample_size` | 正态近似，按 α、power、MDE 估算 | 每组样本量 |
| `min_detectable_effect` | 由样本量反推 MDE | 效应量 |
| `compare` | 默认配对 t 检验，输出 `significant, p_value, effect_size, ci_low/high, required_n, reliable` | `ComparisonResult` |

**边界**：`EvalRunner.compare_subjects` 能按 `case_id` 对齐 A/B 样本调用 `compare`，但该入口未挂载到 API 路由，也没有前端入口。

### 4.1 版本对比与显著性判定流程

```mermaid
flowchart TB
    C["准备同一批评测用例"] --> A["版本 A 生成回答"]
    C --> B["版本 B 生成回答"]
    A --> J["同一 JudgeService 加权打分"]
    B --> J
    J --> V{"裁判 JSON 是否有效？"}
    V -->|否| INV["标记 invalid 并剔除"]
    V -->|是| P["按 case_id 对齐配对样本"]
    P --> T["paired_t_test 计算 p 值与效应量"]
    T --> D{"p < 0.05 且达到最小样本量？"}
    D -->|是| S["差异显著，可结合效应量决策"]
    D -->|否| N["证据不足，需扩大样本或检查方差"]
```

---

## 五、A/B 分桶与移植组件断链

### 5.1 稳定分桶

`experiment.assign_variant(name, salt, thread_id, variants)`：

1. 归一化各变体流量比例（总和不为 1 时按比例缩放）。
2. `digest = SHA-256(f"{name}:{salt}:{thread_id}")`，取前 12 位十六进制转整数。
3. `bucket = digest % 10000`。
4. 按累计流量区间返回变体名。

同一 `thread_id` 永远落在同一组；改变 `salt` 会重新分组。**未在销售/客服链路或 Langfuse 中接线**。

### 5.2 不可运行的移植组件

| 组件 | 断链点 |
| --- | --- |
| 评测目录模块 | `EVAL_SETS_DIR` 指向仓库根不存在的 评测集清单；`RUBRIC_DIR` 与应用包 `prompts/eval/` 有两份重复 YAML |
| 生成指标模块 | 导入不存在的 `components.agent.llm_runtime`，不可运行 |
| 评测执行器 | 默认被测函数依赖缺失的 `orchestration_access` |
| `result_store.record_eval_metrics` | 向 `Histogram`（标签 `rubric/judge_model`）传 `scene/metric` 并调用不存在的 `.set()`，异常被 `except` 静默吞掉（SB-07） |

---

## 六、评测结果流

```mermaid
sequenceDiagram
    autonumber
    participant A as 管理端
    participant E as 评测域服务
    participant L as LLM 网关
    participant D as MongoDB

    A->>E: 提交单条或批量评测
    E->>D: 读取用例与参考答案
    alt 批量生成模式
        E->>L: 调用销售回答生成或直接取参考答案
        L-->>E: 生成答案
    end
    E->>L: JudgeService 加权裁判
    alt JSON 合法且维度齐全
        L-->>E: 4 维评分与 overall
        E->>D: 写入 eval_results
        E-->>A: 分数与评语
    else 裁判输出非法
        E-->>A: 标记 invalid 或 502 EVAL_JUDGE_INVALID
    end
```

---

## 七、维护触发

- 修复批量运行口径、挂载 A/B 与显著性比较 API，或清理不可导入的移植组件时，需同步更新本篇。
- 调整 Rubric 维度/权重或裁判模型时，必须重新校准历史结果的可比性。
