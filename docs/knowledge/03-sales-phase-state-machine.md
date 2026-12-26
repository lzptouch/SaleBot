# 销售六阶段状态机与守卫设计

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：阶段迁移、单步推进与进入条件
> - 状态：**✅ 已实现**
> - 实现证据：`ALLOWED`、`VALID_TRANSITIONS`、`evaluate_transition`
> - 关键缺口 / 偏差：`ALLOWED` 已由 `VALID_TRANSITIONS` 派生；进入条件依赖里程碑识别准确度
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解业务状态机的通用设计模式，以及 SaleBot 销售阶段机的实现与当前偏差。

---

## 一、通用原理

### 1.1 为什么销售对话需要阶段机

无状态多轮对话容易在信任未建立时过早推销，或在客户投诉时继续背产品参数。显式阶段机将销售过程拆分为有序阶段，使 AI 的语气和策略与客户生命周期匹配。

```mermaid
stateDiagram-v2
    [*] --> S1: 建立连接
    S1 --> S2: 需求探索完成
    S2 --> S3: 信任建立
    S3 --> S4: 首次转化
    S4 --> S5: 价值扩展或高风险异议
    S5 --> S6: 问题收口与留存
```

### 1.2 图建议与确定性守卫分离

让 LLM 直接输出“下一阶段”容易产生跳跃或倒退，常见工程做法是：
1. LLM 只输出策略建议或目标意图。
2. 确定性代码在合法迁移图上做 BFS，只推进一步。
3. 进入守卫（Guard）检查前置条件（如已完成需求确认、无未解决投诉），不满足则回退。

---

## 二、SaleBot 六阶段模型

| 阶段 | 枚举值 | 核心任务 |
| --- | --- | --- |
| 1 获客 | `ACQUISITION` | 市场定位、了解背景与投资经验 |
| 2 信任建立 | `TRUST_BUILDING` | 讲解方案、回应产品疑问 |
| 3 初步转化 | `INITIAL_CONVERSION` | 推动开户、下单或明确购买意向 |
| 4 价值扩展 | `VALUE_EXPANSION` | 增购、升级套餐 |
| 5 高风险 | `HIGH_STAKES` | 投诉、退款、价格承诺等敏感处理 |
| 6 留存 | `RETENTION` | 续费、复盘与长期维护 |

---

## 三、分步执行流程

1. **意图映射**：续费 → 留存；投诉/退款/转人工/法律 → 高风险；价格 → 初步转化；问候/通用 → 信任建立。
2. **单步推进**：`next_phase` 在派生的 `ALLOWED` 图上搜索最短路径，只取第一个后继节点。
3. **守卫评估**：策略节点调用 `evaluate_transition` 校验目标阶段。
4. **持久化与广播**：更新 Mongo `conversations.phase`，追加 `phase_history`，推送 WS `phase.changed`。

```mermaid
flowchart TB
    I["当前用户消息与意图"] --> M["映射期望目标阶段"]
    M --> B["在 ALLOWED 图上 BFS 取第一步"]
    B --> G["evaluate_transition 守卫链"]
    G -->|通过| U["更新 phase 并写 phase_history"]
    G -->|拦截| K["保持原阶段 phase_guarded=true"]
    U --> P["WS phase.changed + 阶段 YAML 模式注入"]
```

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户
    participant G as 销售策略节点
    participant E as 阶段引擎
    participant M as MongoDB

    U->>G: 表达价格或投诉诉求
    G->>E: 计算目标阶段并评估守卫
    alt 进入高风险阶段（明确投诉）
        E-->>G: 允许进入 HIGH_STAKES
    else 进入转化/扩展（缺少完成动作）
        E-->>G: 拦截并回退原阶段
    end
    G->>M: 写入阶段历史与系统消息
```

---

## 四、单一迁移表与守卫上下文（SB-02 已修复）

早期代码存在两处相互独立的迁移定义，导致「单步推进认为合法、守卫一律拒绝」的冲突：

- 销售域 `ALLOWED` 允许 `HIGH_STAKES → INITIAL_CONVERSION / VALUE_EXPANSION` 等回退边。
- 守卫组件 `VALID_TRANSITIONS` 禁止从高风险回退到 3/4 阶段，却允许 `ACQUISITION → INITIAL_CONVERSION` 跳级。

**当前实现**：`VALID_TRANSITIONS`（10 条边）是唯一事实源；销售域 `ALLOWED` 由它派生，并跳过目标是 `HIGH_STAKES` 的边（这类边由高风险意图触发）与 `ACQUISITION → RETENTION`（首次接触不直达留存），随后为 `TRUST_BUILDING / INITIAL_CONVERSION / VALUE_EXPANSION` 补上高风险入口。两表不再冲突。

守卫上下文也已真实接入：策略节点把消息历史里程碑检测得到的 `completed_actions` 与从 `CustomerProfile` 读取的 `user_profile` 一并传入 `evaluate_transition`。进入初步转化（需 `ready_to_activate / purchase` 意图或 `execution_readiness`）、价值扩展（需 `first_trade_confirmed`）与高风险（需 `major_commitment`）的条件因此可以正常满足，防停滞计数器也随之生效。

---

## 本项目代码级步骤

1. `normalize()` 把未知阶段统一回 `ACQUISITION`；`allowed_next()` 返回派生 `ALLOWED` 的后继列表。
2. `target_for_intent()` 按顺序判断：续费词/`renewal` → 留存；投诉/退款/转人工/法律 → 高风险；价格 → 前两阶段目标初步转化；问候/通用/物流 → 获客期目标信任建立。
3. `next_phase()` 在 `ALLOWED` 上 BFS，只返回最短路径的第一步；不可达时保持当前阶段。
4. `sales_strategy()` 先取 LLM 目标，若 `need_human` 且高风险在合法后继中则强置，若目标不在 `allowed` 则用 `next_phase()[0]` 校准。
5. `evaluate_transition()` 接收 `completed_actions / user_profile / consecutive_phase_count`，守卫进入条件按真实上下文判定；策略节点已传入前两项。
6. 获客退出门槛只对 `PRIMARY_ADVISOR` 生效；若 LLM 返回 `per_advocate`（默认兜底）或 `per_associate`，该门槛直接放行。
7. 管理员 `jump(force=true)` 用 `manual_override` 绕过边集与进入条件；非强制模式在对应里程碑未达成时仍会被拒。

---

## 五、设计取舍

| 方案 | 优点 | 缺点 |
| --- | --- | --- |
| 纯 LLM 判断阶段 | 语义灵活 | 易漂移、不可审计 |
| 纯规则状态机 | 确定性强 | 无法处理模糊表达 |
| 意图映射 + 单步推进 + 守卫（本项目） | 兼顾语义与边界 | 需持续保证边表唯一、守卫上下文真实接入 |

---

## 六、检查清单

- [x] 全系统是否只有一份合法的迁移边定义？（`VALID_TRANSITIONS` 是唯一事实源，`ALLOWED` 由其派生）
- [x] 守卫检查的事实是否来自真实记忆存储而非空字典？（`completed_actions` 与 `user_profile` 已接入）
- [x] 管理员强制跳转是否记录了原因、操作人与系统消息？（`jump` 写入 `phase_history` 与系统消息）
- [x] 阶段 YAML 是否按当前人设加载？（按 `role_type` 加载对应目录）
