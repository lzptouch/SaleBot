# 记忆系统双写架构与事实生命周期

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：单写单读、版本链、摘要与召回
> - 状态：**✅ 已实现**
> - 实现证据：`EventStore`、`FactStore`、`refresh_summary`
> - 关键缺口 / 偏差：统一读 `unified_facts`（G-03）；移植版聚合器与摘要构建器未接线
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解分层记忆架构与事实生命周期管理，以及 SaleBot 从 SaleHelper 迁移记忆组件时的双写取舍。

---

## 一、通用原理

### 1.1 为什么需要分层记忆

长对话如果每次都把全量历史塞进提示词，会面临上下文窗口溢出、成本高昂和“大海捞针”注意力衰减。工程上通常拆分为：
- **工作记忆**：当前会话最近几轮原文。
- **情节/事件记忆**：带时间戳的历史事件流，支持时间线回放与语义检索。
- **语义事实记忆**：结构化客户画像（预算、人数、意向），支持更新与撤回。
- **摘要记忆**：对长历史的压缩表示。

```mermaid
flowchart TB
    IN["对话输入"] --> WM["工作记忆：最近 N 条消息"]
    IN --> EV["事件记忆：追加事件流"]
    IN --> EX["LLM 事实抽取"]
    EX --> FT["语义事实：版本链更新"]
    EV --> VS["向量索引：语义召回"]
    WM --> CTX["上下文组装"]
    FT --> CTX
    VS --> CTX
```

### 1.2 事实的版本链与软删除

事实不是静态标签，而是会变化的（如预算从 5 万调整为 10 万）。采用 `version + superseded_by + retracted` 的版本链模型，可以保留审计历史，并支持 `ADD / UPDATE / DELETE` 三种操作。

---

## 二、SaleBot 双写架构与分步流程

### 2.1 写入路径

记忆门面在收到 `record_event` 或 `apply_llm_facts` 时同时写两套存储：
1. **新组件**：Redis Stream（30d TTL）+ Mongo `events` + Milvus `salebot_events` + Mongo `unified_facts`。
2. **旧实现**：Mongo `memory_events` + `memory_facts` + `memory_summaries`。

```mermaid
sequenceDiagram
    autonumber
    participant G as 销售意图节点
    participant M as 记忆门面
    participant N as 新组件（Stream/Milvus/unified_facts）
    participant L as 旧实现（memory_* 集合）

    G->>M: record_event（用户消息与 AI 回复）
    M->>N: 写 Redis Stream、Mongo events 与向量索引
    M->>L: 写 Mongo memory_events
    G->>M: apply_llm_facts（预算/人数/意向）
    M->>N: 更新 unified_facts 版本链
    opt MEMORY_LEGACY_WRITE=true
        M->>L: upsert memory_facts
    end
    Note over M,L: DELETE 同步软删新版本并清理旧表与摘要缓存（G-03）
```

### 2.2 上下文组装流程

```mermaid
flowchart LR
    Q["新一轮销售/客服提问"] --> F["读取 unified_facts 活跃事实前 6 条"]
    Q --> V["Milvus 语义召回前 2 条"]
    V -->|异常| IG["静默忽略向量结果"]
    F --> J["拼接 memory_context 文本"]
    IG --> J
    J --> P["注入销售意图与策略节点"]
    Q -->|客服链路| NC["客服图已接入记忆上下文"]
```

---

## 三、确定性摘要与触发时机

在候选生成、转人工创建、客服会话结束、人工任务结束时，`legacy.refresh_summary` 读取最近 40 条事件，统计事件类型、提取最近 4 条诉求与 Top 10 事实，覆盖写入 `memory_summaries`。该摘要目前仅供管理端查询，未进入对话上下文。

---

## 本项目代码级步骤

1. `record_event()` 构造 `Event`（role/kind 映射、content 截断 4000），先写 `EventStore`，再写旧 `memory_events`。
2. `EventStore.append()` 先抢 Redis 去重键，再 `XADD` 热层、`update_one` 归档，成功后同步索引 Milvus；任一层失败只记日志。
3. `timeline()` 先取热层最近 N 条，不足且判定被裁剪时与 Mongo 归档按 `event_id` 合并去重，再按 `(seq, timestamp)` 取最近 N 条。
4. `apply_llm_facts()` 对每个事实调用 `FactStore.apply()`：ADD/UPDATE 取代旧版本并写 `superseded_by`；DELETE 置 `retracted`。
5. 默认只写 `unified_facts`（`MEMORY_LEGACY_WRITE=true` 时才双写旧表）；DELETE 无论开关都会清理旧表残留并失效摘要缓存（G-03）。
6. `context_for()` 读统一活跃事实前 6 条 + 带域过滤的语义召回前 2 条（3s 超时），拼成 `客户事实 / 相关历史`，同时注入销售图与客服图。
7. `refresh_summary()` 读最近 40 条事件、最近 4 条用户诉求与 Top 10 统一事实，覆盖写 `memory_summaries`；摘要不进入上下文。

---

## 四、设计取舍

| 方案 | 优点 | 缺点 |
| --- | --- | --- |
| 确定性摘要（当前线上） | 零 LLM 成本、无幻觉、可解释 | 无法提炼深层语义，且未接入提示词 |
| LLM 滚动摘要（移植组件未接线） | 语义压缩能力强 | 增加延迟与 token 成本 |
| 新旧双写过渡 | 迁移期间不丢旧数据 | 读取口径分裂，DELETE 一致性受损 |

---

## 五、已知边界（SB-11 已修复 / G-03）

1. 事实读取已统一到 `unified_facts`，DELETE 同步清理旧表与摘要缓存；存量旧事实可用 `migrate_memory_facts.py` 幂等补数。
2. 写新事实表时 `persona_id` 硬编码为 `per_advocate`。
3. 客服域已在 `service_inbound` 注入记忆；管理端 `memory/query` 仍只查销售线程，遗漏客服事件。
4. 移植版五路聚合器、工作记忆与摘要构建器未接入主链路，部分模块导入即缺依赖。

---

## 六、检查清单

- [ ] 事实更新与删除是否在所有存储副本中同步生效？
- [ ] 语义向量服务不可用时，主对话是否仍能正常进行？
- [ ] 不同人设的事实是否按 `persona_id` 隔离？
- [ ] 摘要是否真正被下游提示词消费？
