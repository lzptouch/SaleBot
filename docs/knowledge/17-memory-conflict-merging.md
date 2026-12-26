# 17 · 记忆冲突合并与事实版本链

> 版本：**2026-12-26（W5-2）**
> 前置：[07-memory-dual-write](../analysis/07-memory-system.md)、[07_memory_dual_write](./07-memory-dual-write.md)

## 通用原理：事实为什么需要版本链

LLM 从对话中抽取的客户事实（预算、人数、意向）天然**不可靠且会变化**：用户今天说预算 5000，
下周改口 8000。如果新事实直接覆盖旧值（update-in-place），会带来三个问题：

1. **不可审计**：事后无法回答「这条话术生成时，系统以为预算是多少」；
2. **不可回滚**：误抽取（把「我同事预算」记成用户预算）没有撤销通道；
3. **并发竞争**：两次抽取并发写同一 key，后写覆盖前写，中间状态丢失。

数据库理论的对应方案是 **MVCC 式追加写（append-only with supersede）**：
写新版本、旧版本标记被取代并指向新版，读取永远取「活跃版本」。
这与事件溯源的「事实不修改只追加」同构，是审计型存储的通用模式。

## 本项目落位：`unified_facts` 的冲突解决规则

SaleBot 统一事实存储（`FactStore`）对同一 `(persona_id, fans_id, fact_key)` 三元组的并发/冲突写，
语义由以下五条规则完全决定（代码层固定，本文登记口径）：

| 规则 | 语义 |
| --- | --- |
| R1 追加写 | ADD/UPDATE 一律插入新版本（version = 旧活跃版 + 1），旧活跃版置 `SUPERSEDED` 并挂 `superseded_by → 新版 fact_id` |
| R2 置信度合并 | 新版 confidence = `max(旧活跃版, 本次)`——降权抽取不能拉低历史置信 |
| R3 同值累积 | ADD 且值与旧活跃版相同：mention_count 累加 +1（重复提及增强），但仍产生新版本（保留提及时点） |
| R3b 异值取代 | ADD/UPDATE 且值不同：mention_count 归 1，语义为「改口」 |
| R4 显式撤回 | DELETE 把活跃版置 `RETRACTED`（不产生新版本），活跃读立即不可见；同步清旧表残留与摘要缓存 |
| R5 活跃读 | `get_active` 只返回 `status=ACTIVE`；历史审计走 `history`（全版本链含 superseded/retracted/expired） |

写路径以 `(persona_id, fans_id, fact_key)` 为粒度的**进程内 asyncio.Lock** 串行化
（`_subject_lock`），单进程内无写竞争；锁外只做读。

## 完整流程

```mermaid
sequenceDiagram
    participant G as 对话节点(LLM抽取)
    participant S as FactStore
    participant DB as Mongo unified_facts
    G->>S: apply(ADD/UPDATE/DELETE, key, value, conf)
    S->>S: _subject_lock(persona, fans, key)
    S->>DB: _find_active(key)
    alt 存在活跃版
        DB-->>S: 旧版本实体
        S->>DB: 旧版置 SUPERSEDED + superseded_by=new_id
    else 无活跃版
        DB-->>S: null（version=1）
    end
    alt DELETE
        S->>DB: 活跃版置 RETRACTED
        S->>S: 清图索引/旧表/摘要缓存
    else ADD/UPDATE
        S->>S: confidence=max(旧,新)；同值 mention+1 / 异值 mention=1
        S->>DB: insert 新版本(ACTIVE)
    end
    S-->>G: 最新版本实体
```

```mermaid
flowchart LR
    subgraph 同一 key 的版本链
        V1["v1: 预算=5000 ACTIVE"] -->|改口 8000| V2["v1 SUPERSEDED → v2: 8000 ACTIVE"]
        V2 -->|同值再提及| V3["v2 SUPERSEDED → v3: 8000 mention=2 ACTIVE"]
        V3 -->|DELETE| V4["v3 RETRACTED（无新版）"]
    end
    READ["get_active 只读 ACTIVE"] -.-> V3
    AUDIT["history 读全链"] -.-> V1 & V2 & V3 & V4
```

```mermaid
flowchart TB
    A["并发写同一 key（进程内）"] --> B["asyncio.Lock 串行"]
    B --> C["锁内：find_active → 置旧 → 插新"]
    C --> D["读侧无锁：ACTIVE 单文档直查"]
    D --> E["写入路径短暂阻塞读？否——读走 Mongo 单文档，锁仅串行写者"]
```

## 设计取舍

- **进程内锁而非分布式锁**：当前单进程形态足够；多副本时需换 Redis 锁或 Mongo findOneAndUpdate
  原子条件更新（`status=ACTIVE` 作为谓词），属已知边界。
- **同值也产生新版本（R3）而非原地累加**：牺牲少量存储换取「每次提及都有时点」的完整审计；
  mention_count 提供聚合视图。若未来存储敏感可引入快照压缩（保留首末版本 + 计数）。
- **置信度取 max（R2）而非加权平均**：防「低质量重复抽取」稀释高置信事实；代价是错误高置信
  事实需 DELETE 显式撤回，不能靠低分对冲。
- **DELETE 不产生墓碑新版（R4）**：版本号只增不减的语义保持简单；撤回记录靠 status 与
  `history` 表达。

## 已知边界

- 事实冲突**不做跨 key 逻辑校验**（如「预算」与「客单价」矛盾），留给评测与运营层；
- `history` 全链无分页上限，高频提及的 key 链会增长，需运营工具归档（现由保留策略兜底）；
- 多进程部署时 `_subject_lock` 失效，需先解决写者串行化再上多副本。

## 检查清单

- [x] 同 key 改口：旧版 SUPERSEDED + superseded_by 指向新版（R1）
- [x] 置信度合并取 max（R2）
- [x] 同值重复提及 mention_count 累积且版本递增（R3）
- [x] DELETE 撤回后活跃读不可见、历史链留痕（R4/R5）
- [x] 语义有 pytest 固定（`tests/test_reliability.py::test_fact_conflict_semantics_version_chain`）
