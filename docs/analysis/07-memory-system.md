# 07 · 记忆系统

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：事件、向量、事实、摘要与注入
> - 状态：**✅ 已实现**
> - 实现证据：`EventStore`、`FactStore`、`EventVectorStore`
> - 关键缺口 / 偏差：已统一读活跃事实、撤回与擦除三层同步、客服图注入；滚动摘要仍未进上下文
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：逐步说明记忆门面的写入路径（事件、向量、事实、摘要）、读取路径（时间线、召回、上下文）、管理端查询，以及新旧双写造成的口径分叉。
> **事实基准**：2026-12-19 当前代码，按 记忆门面、旧实现、事件存储、事实存储与事件向量存储的实现单元 逐函数核对。核心缺陷 **SB-11**（已修复）。

---

## 一、双轨架构：移植组件与旧实现并存

记忆系统以 `domains/memory` 包为统一门面，内部同时写入两套存储：**从 SaleHelper 移植的新组件**（Redis Stream + Mongo `events` + Milvus + Mongo `unified_facts`）和 **SaleBot 原有实现**（旧实现模块 的 `memory_events / memory_facts / memory_summaries`）。MySQL 不存记忆数据。

```mermaid
flowchart TB
    subgraph WRITE["写入路径"]
        EV["record_event（消息/投递/转人工/阶段）"]
        FT["apply_llm_facts（LLM 事实回写）"]
        RS["refresh_summary（确定性摘要）"]
    end
    subgraph NEW["移植新组件"]
        ES["EventStore<br/>Redis Stream + Mongo events"]
        EVS["EventVectorStore<br/>Milvus salebot_events"]
        FS["FactStore<br/>Mongo unified_facts（版本链）"]
    end
    subgraph OLD["legacy 旧实现"]
        LE["Mongo memory_events"]
        LF["Mongo memory_facts（同键覆盖）"]
        LS["Mongo memory_summaries"]
    end
    EV --> ES
    EV --> EVS
    EV --> LE
    FT --> FS
    FT --> LF
    RS --> LS
    RS --> LE
```

| 数据 | 新组件写入 | `legacy` 写入 | 实际读取方 |
| --- | --- | --- | --- |
| 事件流 | Redis Stream `events:stream:{thread_id}`（TTL 30d，maxlen 2000）+ Mongo `events` | Mongo `memory_events` | 管理端 `timeline` 只读新 `EventStore`；摘要只读旧表 |
| 向量索引 | Milvus `salebot_events`（写事件时同步索引，失败仅记日志） | 无 | `context_for` 与 `recall` 语义召回 |
| 客户事实 | Mongo `unified_facts`（`status / version / superseded_by / decay_score`） | Mongo `memory_facts`（按 `(account_id, key)` 覆盖写） | `context_for` 与 `facts` **只读旧表** |
| 确定性摘要 | 无 | Mongo `memory_summaries`（覆盖写） | 管理端 `query` 展示；**不进入上下文** |

---

## 二、写入路径：事件、事实、摘要

### 2.1 事件记录 `record_event` 的每一步

1. 门面构造 `Event`：
   - `thread_id = ref_id`；
   - `role` 由 `actor_role` 映射（`user/customer→CUSTOMER`、`agent/advisor→ADVISOR`、`bot→AGENT`、其他→`SYSTEM`）；
   - `kind` 由事件类型映射（消息类→`MESSAGE`、`phase_changed→PHASE_CHANGE`、候选/转人工类→`DECISION`）；
   - `content` 截断到 4000 字符；
   - `metadata` 写入 `domain / account_id / event_type` 与业务 payload；
   - `timestamp = now(UTC)`，`seq` 默认 0。
2. `EventStore.append`：
   - 先抢 Redis 去重键 `events:stream:dedup:{thread_id}:{event_id}`（`SET NX EX 30d`），抢不到直接返回 `False`；
   - `XADD events:stream:{thread_id}`，`maxlen=2000 approximate=True`，再刷新 Stream 与去重键 TTL；
   - `update_one({event_id, thread_id}, {$set: event.model_dump()}, upsert=True)` 写 Mongo `events`；
   - 任一层失败都只记 warning，不阻断业务；
   - 写入成功后 `index_event`：SaleBot 的门面使用 `EventStore(index_inline=True)`，因此**同步**调用 `EventVectorStore.index_event`，失败也只记日志。
3. 门面继续调用 `legacy.record_event`，向 `memory_events` 插入 `{event_id, domain, ref_id, account_id, event_type, content[:1000], payload, actor_role, created_at}`，`event_id` 用微秒时间戳生成。

> **注意**：新 `EventStore` 的 `seq` 恒为 0（门面未设置），所以时间线实际按 `timestamp` 排序；`events` 集合的 `(thread_id, timestamp)` 索引是为归档读取准备的。

### 2.2 事实写入 `apply_llm_facts` 的每一步

LLM 意图节点在 `analyze_intent` 中已做白名单与操作校验，输出 `facts` 列表；门面 `apply_llm_facts` 对每项执行：

1. 读取 `fact_key`、`fact_value`；空 key 直接跳过。
2. 操作归一化：`DELETE → FactOperation.DELETE`，`UPDATE → UPDATE`，其他 → `ADD`。
3. 调 `FactStore.apply(op, persona_id="per_advocate", fans_id=account_id, fact_key, fact_value, confidence, source)`：
   - 按 `(persona_id, fans_id, fact_key)` 取 `asyncio.Lock`，串行化同键写入；
   - 查当前 `status=active` 的版本；
   - `DELETE`：若存在活跃版本，置 `status=retracted`、`updated_at`，并调用 `_delete_graph_fact`（图记忆接口，当前为空实现），返回旧版本；
   - `ADD/UPDATE`：若存在活跃版本，版本号 +1、置信度取 `max(旧, 新)`，同值 ADD 时 `mention_count +1`，旧版本置 `superseded` 并写 `superseded_by=新 fact_id`；随后插入新 `FactEntity`，`decay_score` 由 `memory_decay_score(confidence, now)` 计算。
4. 若操作不是 `DELETE`，再调用 `legacy.upsert_fact`：
   - `memory_facts.update_one({account_id, key}, {$set: {value, source, confidence, updated_at}, $setOnInsert: {created_at}}, upsert=True)`。
5. **`DELETE` 不会调用 `legacy` 的删除逻辑**：`legacy.apply_llm_facts` 虽有删除分支，但门面没有调用它，因此旧表记录保留（SB-11）。

> `persona_id` 硬编码为 `per_advocate`，与实际人设无关；新事实表因此无法按人设隔离。

### 2.3 确定性摘要 `refresh_summary` 的每一步

触发点共 4 类：销售候选生成（含自动投递）、转人工任务创建、客服会话结束、人工任务结束（`resolve`）。

1. `legacy.refresh_summary` 调 `timeline(ref_id, domain, limit=40)`，从 `memory_events` 取最近 40 条并按时间正序。
2. 统计 `event_type` 计数；收集 `user_message` 内容前 60 字。
3. 读取 `facts(account_id, limit=10)`，拼成 `key=value；...`。
4. 组装文本：`事件 N 条，类型计数。客户近期诉求：最近 4 条用户消息。客户事实：Top 10 事实。`
5. `memory_summaries.update_one({ref_id, domain}, {$set: summary, $setOnInsert: {created_at}}, upsert=True)`。
6. **摘要不会被 `context_for` 读取**；新组件的 `MemoryDigestBuilder`、`RollingSummaryManager` 均未接线。

```mermaid
sequenceDiagram
    autonumber
    participant L as 销售意图节点
    participant M as 记忆门面
    participant U as Mongo unified_facts
    participant O as Mongo memory_facts
    participant S as memory_summaries
    participant C as 下一轮销售上下文

    L-->>M: extracted_facts（ADD/UPDATE/DELETE）
    M->>U: ADD/UPDATE 生成新版本并取代旧版本
    M->>O: ADD/UPDATE 覆盖写
    Note over M,O: DELETE 只撤回新表，旧表保留（SB-11）
    M->>S: refresh_summary 统计最近 40 条事件
    C->>O: context_for 读取前 6 条事实
    C->>U: 不读取新表版本链
    C->>S: 不读取摘要
```

---

## 三、读取路径：时间线、召回、上下文

### 3.1 `timeline` 的热层与归档合并

1. `EventStore.timeline(thread_id, limit)` 先 `XREVRANGE` 取最近 `limit` 条热层事件，再翻转成旧→新；老客户端不支持 `XREVRANGE` 时退化为 `XRANGE(count=None)` 取尾部。
2. 若取到的条数 `< limit`，调用 `_is_truncated`：
   - `XINFO STREAM` 的 `entries-added > length` → 已裁剪；
   - key 不存在 / 客户端不支持 / 字段缺失 → `None`，保守当作已裁剪。
3. 判定为已裁剪或无法判定时，`_read_mongo` 按 `(seq, timestamp)` 倒序取最近 `limit` 条，翻转后与热层按 `event_id` 合并（热层优先），再按 `(seq, timestamp, event_id)` 排序并截取最近 `limit` 条。
4. 门面把事件转成 `{event_id, thread_id, role, kind, content, metadata, created_at}`，按 `domain` 过滤后返回最后 `limit` 条。

> `seq` 恒为 0 时，排序等价于按 `timestamp`；Redis 与 Mongo 都不可用时返回已有部分，不抛异常。

### 3.2 `recall` 的语义与词法两条路径

- **默认 `mode='semantic'`**：调 `EventVectorStore.recall(query, thread_id=ref_id, limit)`：
  - 需要 `MEMORY_EMBEDDING_*` 与 `MEMORY_MILVUS_URI` 配置；未配置时抛异常；
  - 若只给 `account_id` 未给 `ref_id`，在返回结果中按 `metadata.account_id` 过滤。
- **`mode='lexical'`**：调 `legacy.recall`：
  - `tokenize` 把英文按词、中文按二元组切分；
  - 取该 `ref_id` 或 `account_id` 最近 `MAX_EVENTS=2000` 条事件；
  - 计算命中 token 比例 + `0.15 × (1 - index/total)` 时间衰减分，排序取前 `limit`。

### 3.3 `context_for` 的真实组装（G-03 已收敛）

门面 `context_for(account_id, ref_id, domain='sales', query_text)`：

1. `facts(account_id, limit=6)` 统一读取 `FactStore.get_active("per_advocate", account_id)`（`unified_facts` 活跃事实），映射回 `{key, value, confidence, ...}` 视图，已撤回/已取代/已过期事实不再返回。
2. 若有查询文本，`recall(query_text, ref_id, domain, limit=2)` 语义召回并按 `domain` 过滤事件元数据；单路 `asyncio.wait_for` 超时取 `MEMORY_CONTEXT_TIMEOUT_SEC`（默认 3s），超时只保留事实部分。
3. 拼接：
   - `客户事实：key=value；...`
   - `相关历史：内容前 80 字 / ...`
4. 销售图在 `send_sales_message` 注入；客服图在 `service_inbound` 注入，供 `service_intent` 与 `generate_service_answer` 共同消费。

> `unified_facts` 本身无 `domain` 维度，域过滤只作用于事件时间线与召回，避免跨域历史串扰。

---

## 四、管理端查询与能力边界

| 接口 | 读取源 | 关键限制 |
| --- | --- | --- |
| `GET /api/v1/admin/memory/timeline` | 新 `EventStore` | `seq` 恒 0，按时间排序 |
| `GET /api/v1/admin/memory/recall` | 默认语义召回 | 未暴露 `mode` 参数；向量/Embedding 未配置时抛 500 |
| `GET /api/v1/admin/memory/query` | `timeline(customer:{account_id})` + 统一事实 + 旧摘要 | 只查销售线程，**遗漏客服会话事件** |
| `GET /api/v1/admin/memory/facts` | 统一 `unified_facts`（G-03） | 仅返回活跃事实，不展示历史版本链 |
| `POST /api/v1/admin/memory/facts` | 旧表 `upsert_fact` | 只写旧表，不写新表，需人工关注一致性 |

### 4.1 事实生命周期在新旧存储中的收敛（SB-11 / G-03）

```mermaid
stateDiagram-v2
    [*] --> active: LLM 抽取 ADD / UPDATE 写 unified_facts
    active --> updated: UPDATE 生成新版本
    updated --> active: 旧版本标记 superseded_by
    active --> retracted_new: DELETE 标记 retracted
    retracted_new --> cleanup: 同步删除 memory_facts 残留<br/>并清空该账号 memory_summaries
    cleanup --> [*]
```

- 写入默认只进 `unified_facts`；`MEMORY_LEGACY_WRITE=true` 时才双写旧表 `memory_facts`。
- `DELETE` 无论开关状态都会物理清理旧表残留并失效摘要缓存，防止已撤回事实继续出现在旧读取路径。
- 切换前可用 `scripts/migrate_memory_facts.py`（默认 dry-run，`--apply` 写入）把旧表独有事实幂等补入版本链。
- `privacy_erase` 通过 `erase_account_memory` 一并清理 `unified_facts`、`events`、事件向量索引与旧表。

---

## 五、设计取舍与未接线组件

- **为什么曾双写**：从 SaleHelper 迁移记忆模型时保留旧读取路径；二期（G-03）已切到「统一读 `unified_facts`、默认单写、撤回与擦除双清」，`legacy.refresh_summary` 也通过 `_fact_reader` 钩子读取统一事实。
- **确定性摘要 vs LLM 摘要**：当前线上用确定性统计拼接，优点是零额外 token 成本、无幻觉；缺点是无法提炼语义要点，且未被上下文消费。
- **不可导入组件**：记忆服务 顶层引用不存在的 `memory_extractor`、`orchestration_access`、`infrastructure.queue.profile_persist_queue` 等，导入即 `ModuleNotFoundError`；`MemoryDigestBuilder`、`WorkingMemoryStore`、`RollingSummaryManager`、五路聚合器均未接入主链路。
- **向量存储命名混淆**：Milvus 适配器 实际是 Milvus 适配器，不是 HTTP RAG 客户端；`EventVectorStore` 才是记忆语义召回的实际实现。

---

## 六、维护触发

- 新旧存储合并或完成读取切换；`DELETE` 事实同步清理旧表。
- 客服图接入 `memory_context`，或让摘要真正进入提示词。
- 启用 `MemoryDigestBuilder`、工作记忆或滚动摘要前，先补齐依赖并验证与旧表的一致性。
