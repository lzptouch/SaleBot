# 05 · 销售阶段机

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：六阶段、单迁移表与守卫链
> - 状态：**✅ 已实现**
> - 实现证据：`PHASES`、`VALID_TRANSITIONS`、`evaluate_transition`、`phase.jump`
> - 关键缺口 / 偏差：`ALLOWED` 已由 `VALID_TRANSITIONS` 派生；守卫仍依赖意图与里程碑识别准确度
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐步说明六阶段定义、单一迁移表与派生关系、意图映射优先级、单步推进算法、守卫链每个条件、管理员强制跳转与未接线能力。
> **事实基准**：2026-12-19 当前代码，按 阶段域、阶段守卫与阶段流引擎的实现单元 逐函数核对。核心缺陷 **SB-02**（已修复）。

---

## 一、六阶段与存储位置

销售阶段枚举 `SalesPhase` 共 6 个值，存储在 MongoDB `conversations.phase` 字段，历史记录追加到同文档的 `phase_history` 数组：

| 阶段值 | 顺序 | 业务含义 | 阶段 YAML 模式文件 |
| --- | --- | --- | --- |
| `ACQUISITION` | 1 | 获客与需求探索 | `phase_1_acquisition.yaml` |
| `TRUST_BUILDING` | 2 | 信任建立与方案讲解 | `phase_2_trust_building.yaml` |
| `INITIAL_CONVERSION` | 3 | 初步转化 | `phase_3_initial_conversion.yaml` |
| `VALUE_EXPANSION` | 4 | 价值扩展与增购 | `phase_4_value_expansion.yaml` |
| `HIGH_STAKES` | 5 | 高风险异议与关键承诺 | `phase_5_high_stakes.yaml` |
| `RETENTION` | 6 | 留存、续费与口碑维护 | `phase_6_retention.yaml` |

- **归一化**：`normalize(value)` 对未知值一律回退 `ACQUISITION`，保证库中阶段始终是合法枚举。
- **人设模式偏差**：`stage_patterns(phase, role_type="PRIMARY_ADVISOR")` 的默认参数固定，调用方 `sales_answer` 未传实际人设，因此回答模式始终读取主顾问目录；`PEER_ADVOCATE` 对应目录在磁盘上不存在。

---

## 二、单一迁移表（SB-02 已修复）

合法边集合只有一个事实源：`phase_transition_guard.VALID_TRANSITIONS`（10 条边）。阶段域的 `ALLOWED` 由它派生，再叠加「高风险意图直达 `HIGH_STAKES`」的入口，因此两表不再冲突。

| 源阶段 | `VALID_TRANSITIONS`（守卫校验用，唯一事实源） | `ALLOWED`（单步推进用，派生结果） |
| --- | --- | --- |
| `ACQUISITION` | `TRUST_BUILDING`、`INITIAL_CONVERSION`（允许跳级）、`RETENTION` | `INITIAL_CONVERSION`、`TRUST_BUILDING` |
| `TRUST_BUILDING` | `INITIAL_CONVERSION`、`RETENTION` | `INITIAL_CONVERSION`、`RETENTION`、`HIGH_STAKES` |
| `INITIAL_CONVERSION` | `VALUE_EXPANSION`、`RETENTION` | `RETENTION`、`VALUE_EXPANSION`、`HIGH_STAKES` |
| `VALUE_EXPANSION` | `HIGH_STAKES`、`RETENTION` | `RETENTION`、`HIGH_STAKES` |
| `HIGH_STAKES` | `RETENTION` | `RETENTION` |
| `RETENTION` | 无（终态） | 无（终态） |

**派生规则**：以 `VALID_TRANSITIONS` 为源，跳过目标是 `HIGH_STAKES` 的边（这类边由高风险意图触发，不参与常规推进）；跳过 `ACQUISITION → RETENTION`（首次接触不直达留存）；随后为 `TRUST_BUILDING / INITIAL_CONVERSION / VALUE_EXPANSION` 三个阶段补上 `HIGH_STAKES` 入口，`HIGH_STAKES` 只允许去 `RETENTION`，`RETENTION` 为终态。

**当前语义**：
- 从 `HIGH_STAKES` 回到 `INITIAL_CONVERSION` 或 `VALUE_EXPANSION`：**两表都不允许**（此前 `ALLOWED` 允许而守卫拒绝的冲突已消除）。
- 从 `TRUST_BUILDING` / `INITIAL_CONVERSION` 进入 `HIGH_STAKES`：**两表都允许**（高风险意图直达入口）。
- 从 `ACQUISITION` 进入 `INITIAL_CONVERSION`：守卫允许跳级，但单步推进的 `ALLOWED` 中该边排在 `TRUST_BUILDING` 之后，`_shortest_next` 仍优先走 `TRUST_BUILDING`；跳级需由守卫的 `manual_override` 或管理员强制跳转触发。

```mermaid
flowchart LR
    P1["1 ACQUISITION"] -->|"ALLOWED 首选"| P2["2 TRUST_BUILDING"]
    P1 -.->|"守卫允许跳级<br/>需手动覆盖"| P3["3 INITIAL_CONVERSION"]
    P2 --> P3
    P2 -->|"高风险意图直达"| P5["5 HIGH_STAKES"]
    P3 --> P4["4 VALUE_EXPANSION"]
    P3 -->|"高风险意图直达"| P5
    P4 --> P5
    P4 --> P6["6 RETENTION"]
    P5 --> P6
    P6 -.->|"终态<br/>仅守卫保留直达"| P4
```

---

## 三、意图映射与 BFS 单步推进

### 3.1 `target_for_intent` 的优先级

函数按顺序判断，先命中先返回：

1. 文本包含续费词（`续费 / 复购 / 再次购买 / 升级套餐 / 长期合作`）或意图 `renewal` → `RETENTION`。
2. 意图属于 `{complaint, refund, human, legal}` → `HIGH_STAKES`。
3. 意图 `price` → 当前处于 `ACQUISITION / TRUST_BUILDING` 时目标 `INITIAL_CONVERSION`，否则保持当前。
4. 意图 `sales` → 前 3 阶段目标 `VALUE_EXPANSION`，否则保持当前。注意 `llm_tasks.INTENTS` 并不产生 `sales`，这是 SaleHelper 遗留分支。
5. 意图 `{greeting, general, shipping}` 且当前 `ACQUISITION` → `TRUST_BUILDING`。
6. 其他情况保持当前阶段。

### 3.2 `next_phase` 的 BFS 算法

1. `current = normalize(current)`，`target = target_for_intent(...)`。
2. 若 `current == target`，直接返回当前阶段。
3. 以 `(current, [current])` 入队，`seen={current}`；每次从队首取节点，遍历 `ALLOWED[node]`：
   - 若后继就是目标，返回路径的第二个节点（即第一步）；若路径只有起点，返回后继本身；
   - 否则加入 `seen` 并追加到队列。
4. 不可达时返回 `None`，`next_phase` 回退到当前阶段，避免把会话推到没有语义依据的状态。

### 3.3 策略节点如何组合 LLM 目标与规则校准

`sales_strategy` 的顺序是：

1. LLM `plan_strategy` 返回 `target_phase`（非法时 `plan_strategy` 内部已回退为 `current_phase`）。
2. 若 `need_human=True` 且 `HIGH_STAKES` 在当前 `ALLOWED` 后继中，强制目标 `HIGH_STAKES`。
3. 若目标不在 `allowed` 中，调用 `next_phase(current, intent, text)[0]` 校准。
4. 用 `persona_id → role_type` 映射（`per_advisor→PRIMARY_ADVISOR`、`per_associate→SERVICE_ASSOCIATE`、`per_advocate→PEER_ADVOCATE`）调用 `evaluate_transition`。
5. 写出 `phase`（守卫后的阶段）、`phase_target`（校准后的原始目标）、`phase_guarded`。

---

## 四、守卫链的每个条件

`evaluate_transition` → `apply_phase_transition_guards` → `transition_phase`，按以下顺序判定：

1. **手动放行**：`manual_override=True` 直接返回目标或当前阶段，`allowed=True`。
2. **目标非法**：无法解析为 `SalesPhase` → 保持当前阶段，`invalid_target`。
3. **同阶段**：目标等于当前 → `allowed=True`，`same_phase`。
4. **边集校验**：`(source, target) not in VALID_TRANSITIONS` → 保持当前，`illegal_transition`。
5. **获客退出守卫**（仅 `source == ACQUISITION`）：
   - 若 `role_type != PRIMARY_ADVISOR`，**直接放行**；
   - 若当前不是 `ACQUISITION` 或目标不是 `ACQUISITION`，继续；
   - 要求 `us_market_positioned=True` **且**（`investment_experience_asked=True` 或画像中已有投资经验），否则回退 `ACQUISITION`，`acquisition_exit`。
6. **目标进入条件**：
   - `INITIAL_CONVERSION`：意图 ∈ `{ready_to_activate, purchase}` 或 `completed_actions.execution_readiness=True`；
   - `VALUE_EXPANSION`：`completed_actions.first_trade_confirmed=True`；
   - `HIGH_STAKES`：`completed_actions.major_commitment=True`；
   - `RETENTION`：意图 `complaint` 或来源是 `HIGH_STAKES`；
   - 其他目标默认满足。
7. **防停滞**：`consecutive_phase_count` 连续 3 轮且阶段未变时，尝试推进到 `PHASE_ORDER` 的下一个阶段；但只有在目标进入条件也满足时才推进。当前调用方从未传入该计数，`raw_count` 恒为 0，`next_consecutive_phase_count` 恒返回 1，因此 **防停滞从未触发**。

```mermaid
sequenceDiagram
    autonumber
    participant S as 策略节点
    participant B as BFS 单步推进
    participant G as 守卫链
    participant D as MongoDB 线程

    S->>S: 根据意图与文本计算期望目标
    S->>B: 在 ALLOWED 上求最短路径第一步
    B-->>S: 候选下一阶段
    S->>G: evaluate_transition（携带 completed_actions 与 user_profile）
    alt 目标边不在 VALID_TRANSITIONS
        G-->>S: 回退原阶段（illegal_transition）
    else 获客退出条件缺失且人设为主顾问
        G-->>S: 回退 ACQUISITION（acquisition_exit）
    else 目标进入条件缺失
        G-->>S: 回退原阶段（stage_entry）
    else 全部满足
        G-->>S: 放行目标阶段
    end
    S->>D: 记录 phase_history 并更新当前阶段
```

### 4.1 为什么实际推进非常保守

- `sales_strategy` 调用 `evaluate_transition` 时会传入 `completed_actions`（由消息历史里程碑检测得到）与 `user_profile`（从 `CustomerProfile` 读取后过滤下划线私有字段），因此进入条件与客户画像相关的守卫已可生效。
- 因此进入 `INITIAL_CONVERSION`、`VALUE_EXPANSION`、`HIGH_STAKES` 所需信号全部为假；只有目标是 `TRUST_BUILDING`（默认放行）、`RETENTION`（投诉意图或来源高风险）时可能通过。
- 获客退出门槛只对 `PRIMARY_ADVISOR` 生效；而 `plan_strategy` 的非法人设兜底是 `per_advocate`，若 LLM 返回该值或非法值，获客门槛会被绕过，形成“同样对话因人设不同而推进结果不同”的行为差异。

> 阶段推进的守卫链已有专项单测（`test_phase_commerce` 覆盖问候与价格推进、高风险与留存、咨询画像美市门槛、商城里程碑与默认允许边；`test_reliability` 断言迁移边集单一来源），此前「守卫上下文恒空」的问题已被单测锁住（SB-02）。

---

## 五、管理员强制跳转（`phase.jump`）

- **入口**：`POST /api/v1/admin/sales/threads/{thread_id}/phase`，参数 `{target_phase, reason, force}`。
- **校验顺序**：
  1. 目标必须是 `PHASES` 之一，否则 422 `PHASE_INVALID`；
  2. `reason` 不能为空，否则 422；
  3. 目标等于当前，直接返回 `changed=False`；
  4. 调用 `transition_phase(current, target, TransitionContext(completed_actions={}, primary_intent='general', role_type='PRIMARY_ADVISOR', manual_override=force))`。
- **非强制（`force=false`）**：`manual_override=False`，走边集与进入条件校验；进入 3/4/5 阶段需要对应里程碑（如 `execution_readiness`、`first_trade_confirmed`、`major_commitment`）成立，否则被 409 `PHASE_TRANSITION_INVALID` 拒绝。
- **强制（`force=true`）**：`manual_override=True` 直接放行，返回目标阶段。
- **副作用**：
  1. `record_transition` 更新 `conversations.phase` 并 `$push` 一条 `{from, to, target, reason, source, actor_id, at}`；
  2. 向 `sales_messages` 插入 `type='system', subtype='phase.jump'` 系统消息；
  3. 向用户端推送 WS `phase.changed`；
  4. 记录 `phase_changed` 记忆事件；
  5. 调用方写审计日志 `sales.phase_jump`。
- **返回值**：`forced = force and not can_transition(current, target)`，用于区分“强制跨越了不合法的边”与“强制但边本身合法”。

### 5.1 六阶段生命周期与强制跳转

```mermaid
stateDiagram-v2
    [*] --> ACQUISITION: 创建销售线程
    ACQUISITION --> TRUST_BUILDING: 基础问询（主顾问还需获客门槛）
    TRUST_BUILDING --> INITIAL_CONVERSION: 需执行准备信号（当前缺失）
    INITIAL_CONVERSION --> VALUE_EXPANSION: 需首次成交信号（当前缺失）
    VALUE_EXPANSION --> HIGH_STAKES: 需重大承诺信号（当前缺失）
    HIGH_STAKES --> RETENTION: 投诉收口或来源为高风险
    ACQUISITION --> HIGH_STAKES: 管理员 force=true
    HIGH_STAKES --> INITIAL_CONVERSION: 管理员 force=true（BFS 允许但守卫拒绝）
```

---

## 六、未接线能力与设计取舍

- **未接线**：`phase_extractor`（阶段抽取器）期望节点返回 `Command` 且 `intent_analysis` 是 `{"result": {"primary_intent": ...}}` 嵌套结构，与当前扁平 State 不匹配，且全仓无调用方。里程碑检测、阶段推导、画像门槛、阶段计划模型与信号检测均已接线。
- **设计取舍**：把「LLM 建议目标」与「确定性守卫放行」分离，可以防止模型随意跳阶段；但当前两套边表未统一、守卫依赖的动作事实未接入记忆系统，保守策略退化为“几乎不推进”，且人设选择会影响获客门槛是否生效。

---

## 七、维护触发

- 修改 `VALID_TRANSITIONS` 边集或派生规则时，同步本篇 §二 的表与单测断言。
- 新增进入条件（`completed_actions` 键、画像字段）时，同步 `PhaseProfile` 与守卫链实现。
- 按 `persona_id` 加载对应阶段 YAML，或明确只支持主顾问模式并删除其他角色残留。
