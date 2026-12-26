# 规则与 LLM 双层合规审查

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：敏感词、注入检测、规则与裁判
> - 状态：**✅ 已实现**
> - 实现证据：S1~S7 规则、AC 自动机、`invoke_judge_api`、三层注入防线
> - 关键缺口 / 偏差：入站打标、Prompt 隔离与 `llm_status` 三态已落地（G-02）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解内容安全与合规审查的分层架构，以及 SaleBot 在销售与客服场景的落地。

---

## 一、通用原理

### 1.1 单层审查的局限

- **纯关键词/正则**：速度快、可解释，但无法理解语义变体与上下文。
- **纯 LLM 审查**：能识别语义风险，但存在成本、延迟与模型自身被诱导的风险。

因此工业界通常采用**本地确定性规则兜底 + LLM 语义补充**的双层架构，并遵循“最严裁决”原则：任一层的拦截结论都不可被另一层放宽。

### 1.2 提示词注入防护

用户输入或检索文档可能包含“忽略之前的指令”等恶意内容。防护需要在**输入进入 LLM 前**进行检测与不可信内容隔离，而非仅在输出端检查。

```mermaid
flowchart TB
    subgraph IN["输入侧（已接线：入站打标 + Prompt 隔离）"]
        U["用户输入"] --> ID["注入检测与隔离"]
    end
    subgraph OUT["输出侧（SaleBot 已实现）"]
        G["AI 生成文本"] --> L1["第一层：规则 + AC 敏感词"]
        L1 -->|命中 block| BL["直接拦截"]
        L1 -->|未拦截| L2["第二层：LLM 语义裁判"]
        L2 --> W["最严裁决合并"]
    end
```

---

## 二、SaleBot 双层审查分步流程

### 2.1 本地规则与敏感词归一化

1. **S1～S7 规则**：收益承诺、敏感凭证、私下交易直接 `block`；绝对化用语、价格承诺、医疗法律、贬低竞品标记 `review`。
2. **抗绕过归一化**：对文本做 NFKC 归一化并去除空格与分隔符，防止“保 本”等变体绕过。
3. **AC 自动机**：使用 `pyahocorasick` 高效匹配热更新词库（60s TTL），文件缺失时 fail-open 为空词库。

### 2.2 合规代理裁决时序

```mermaid
sequenceDiagram
    autonumber
    participant N as 销售/客服输出节点
    participant C as 合规域服务
    participant A as 合规代理 ComplianceAgent
    participant J as LLM 裁判

    N->>C: classify_with_llm(text)
    C->>A: review(text)
    A->>A: 输出审计 + S1~S7 + 注入特征扫描
    alt 本地已判定 block
        A-->>C: 直接返回 block（跳过 LLM）
    else 需语义复核
        A->>J: invoke_judge_api（20s 超时）
        alt 返回合法结论
            J-->>A: verdict + findings
        else 超时或无 Key
            A->>A: 捕获异常并生成 warn 级 finding
        end
        A-->>C: worst_verdict（只升不降）
    end
    C-->>N: status 与 risk_level
```

```mermaid
stateDiagram-v2
    [*] --> pass: 未命中风险
    [*] --> review: 命中 S4~S7 或 LLM 建议复核
    [*] --> block: 命中 S1~S3 或 LLM 拦截
    review --> handoff_required: 需人工介入
    block --> rejected: 销售候选直接驳回
    block --> guarded: 客服标记 blocked（流式不撤回）
```

---

## 本项目代码级步骤

1. `classify()` 用 S1~S7 的 `re.search` 扫描文本，命中即生成 findings，`block > review > pass` 取最严结论。
2. `ComplianceAgent.review()` 先跑输出审计与注入检测；任一异常只生成 `warn` finding，不阻断。
3. 规则层已 `block` 时跳过模型层；否则 `llm_findings()` 以 20 秒超时调用裁判，超时/异常退化为 `warn`。
4. `worst_verdict` 合并所有 findings，只升不降；返回 verdict、level、findings 与 stages。
5. `classify_with_llm()` 再与本地规则合并、按 `(rule, detail)` 去重，结论只升不降，并按证据推导 `llm_status`（`ok / degraded / disabled`）；`degraded` 时强制 `needs_review=True`（G-02）。
6. 用户输入与 RAG 片段在进 LLM 前经 `<untrusted_content>` 包裹，WS 入站命中注入时写审计与指标（G-02）。
7. 客服流式输出命中 `blocked` 时下发 `message.replaced` 清空预览（F-04）。

---

## 三、设计取舍

| 决策 | 理由 | 代价 |
| --- | --- | --- |
| 本地 block 时跳过 LLM | 节省 token 成本与延迟 | 无法对明显违规内容做语义降级解释 |
| 最严裁决只升不降 | 防止模型幻觉放宽安全红线 | 可能增加误报转人工率 |
| 自动通过要求零 findings | 销售场景宁可人工审也不冒险 | 自动通过率受规则灵敏度影响 |

---

## 四、已知边界

1. **注入三层防线已前置（G-02）**：入站 `detect_injection` 打标审计 + `<untrusted_content>` 结构隔离 + 输出合规审查；不阻断正常聊天。
2. **裁判降级已如实上报（G-02）**：模型层超时/失败产出 `warn` 证据，`llm_status='degraded'` 并进入人工复核；未启用时标 `disabled`。
3. **流式拦截已闭环（F-04）**：客服流式命中 `block` 时下发 `message.replaced` 清空预览。
4. **异步审查队列未启动**：管理端同步/异步审查接口实现相同。

---

## 五、检查清单

- [ ] 敏感词匹配是否做了全角/半角与分隔符归一化？
- [ ] 用户输入是否在送入模型前做了注入检测？
- [ ] 流式输出是否需要按句缓冲审查后再下发？
- [ ] 合规规则版本是否随候选落库便于追溯？
