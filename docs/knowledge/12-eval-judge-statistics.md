# 评测裁判与统计显著性检验

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：Rubric、配对检验与 A/B 分桶
> - 状态：**✅ 已实现**
> - 实现证据：`JudgeService`、`paired_t_test`、`assign_variant`
> - 关键缺口 / 偏差：数学实现完整，但 A/B 与显著性比较未接入 API
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解如何科学评估 LLM 回答质量：从多维加权裁判到统计显著性检验。

---

## 一、通用原理

### 1.1 为什么不能只看平均分

两个提示词版本的平均分相差 0.1 分，可能只是随机波动。科学评测需要：
1. **多维 Rubric**：将“好回答”拆解为事实纪律、意图对齐、自然度、可执行性等可打分维度。
2. **配对样本**：让新旧版本回答同一批问题，消除问题难度差异。
3. **显著性检验**：计算 p 值与置信区间，判断提升是否统计显著。

### 1.2 常用统计方法

- **配对 t 检验**：比较同一组问题在两个版本下的分数差值均值是否显著不为 0。
- **比例 z 检验**：比较自动通过率、合规拦截率等二项比例的差异。
- **Bootstrap**：通过有放回重采样估计非正态分布指标的置信区间。

```mermaid
flowchart LR
    DS["同一评测集"] --> A["版本 A 生成回答"]
    DS --> B["版本 B 生成回答"]
    A --> J["同一 LLM Judge 打分"]
    B --> J
    J --> P["按 case_id 配对"]
    P --> T["配对 t 检验 + 效应量 + 置信区间"]
    T --> C{"p < 0.05？"}
    C -->|是| SIG["差异统计显著"]
    C -->|否| INS["样本不足或差异不显著"]
```

---

## 二、SaleBot 落位与分步流程

### 2.1 加权裁判 Rubric

`rubric_private_chat_v1.yaml` 定义 4 个 1~5 分维度：`fact_discipline`（0.35）、`alignment`（0.25）、`human_likeness`（0.20）、`actionability`（0.20）。`JudgeService` 严格校验维度名与整数范围，计算加权总分；解析失败标记 `invalid`，不混入平均分。

### 2.2 纯 Python 统计实现

统计模块 不依赖 SciPy/Numpy：
- 通过 Lentz 连分数计算正则化不完全 Beta 函数，得到 t 分布 CDF 与双尾 p 值。
- 固定种子 42 做 2000 次 Bootstrap。
- `compare()` 输出 `significant, p_value, effect_size, ci_low/high, required_n, reliable`。

```mermaid
sequenceDiagram
    autonumber
    participant E as 评测服务
    participant L as LLM 网关
    participant S as stats 统计模块

    E->>L: chat_json（scene=eval + Rubric）
    L-->>E: 4 维评分 JSON
    E->>E: 校验维度与范围并计算 overall
    E->>S: compare(A 组分数, B 组分数)
    S->>S: 计算差值、标准误、t 统计量与 p 值
    S-->>E: 显著性、效应量与置信区间
```

```mermaid
flowchart TB
    T["线程 ID + 实验名 + 盐"] --> H["SHA-256 哈希"]
    H --> M["取模 10000"]
    M --> R{"落入流量区间"}
    R -->|0~4999| V0["对照组 A"]
    R -->|5000~9999| V1["实验组 B"]
```

---

## 本项目代码级步骤

1. 管理端 `/admin/eval/*` 提供 6 场景 9 条内置用例、Mongo 自定义用例、单条裁判、批量运行与历史。
2. 规则裁判按期望关键词命中率算 0~100，`needs_review ×0.7`，`blocked` 记 0，并映射 A/B/C/D。
3. `JudgeService` 用 4 维 Rubric（0.35/0.25/0.20/0.20）调用 `chat_json(scene='eval')`，维度名或分值非法即 `invalid`。
4. `start_batch_run()` 直接调回答生成或参考答案，不经过完整图；这是评测口径必须注明的偏差。
5. `paired_t_test()` 用差值均值与标准误算 p 值，`_betainc` 由 Lentz 连分数实现；`proportion_z_test()` 用池化比例。
6. `bootstrap_ci()` 固定种子 42、2000 次重采样；`compare()` 默认配对检验并输出效应量与置信区间。
7. `assign_variant()` 用 `SHA-256(name:salt:thread_id)` 前 12 位对 10000 取模做稳定分桶，未接主链路。

---

## 三、设计取舍

| 方案 | 优点 | 缺点 |
| --- | --- | --- |
| LLM-as-a-Judge | 能评估语义质量，成本低 | 存在裁判偏差，需严格 JSON 校验与 invalid 剔除 |
| 配对 t 检验 | 样本利用率高，消除题目难度干扰 | 要求同一 case 在两组都有有效结果 |
| SHA-256 稳定分桶 | 同一用户始终命中同一组，体验一致 | 分桶盐值变更会导致用户重新分组 |

---

## 四、已知边界

1. 管理端批量运行若配置了 `reference_answer`，会直接评参考答案而非模型生成答案。
2. 生成指标模块 与 评测执行器 引用缺失模块，当前不可运行。
3. A/B 分桶与显著性比较尚未接入 API 路由；评测结果指标的标签问题已修复并纳入指标门禁双向校验。

---

## 五、检查清单

- [ ] 裁判模型是否与被测模型解耦，且评分标准固定？
- [ ] 无效裁判结果是否单独统计而非按 0 分计入？
- [ ] A/B 实验样本量是否达到最小可检测效应要求？
- [ ] 配对检验是否按 `case_id` 严格对齐？
