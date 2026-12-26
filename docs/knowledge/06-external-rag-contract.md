# 外部 RAG 检索契约与故障边界

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：检索协议归一化、重试与并发控制
> - 状态：**✅ 已实现**
> - 实现证据：`ExternalRagClient`、`_normalize_hit`、对话降级与计数
> - 关键缺口 / 偏差：对话链路已降级（G-01）；以文搜图在 Kquery 模式返回 501
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解检索增强生成（RAG）外置化的通用契约设计，以及 SaleBot 对接 Kquery 的实践。

---

## 一、通用原理

### 1.1 为什么把 RAG 外置为独立服务

文档解析、OCR、切片、向量化、索引更新与重排序是重资源、独立演进的能力。业务系统通过 HTTP 契约调用外部 RAG 服务（如 Kquery），可以独立扩容检索集群，避免业务进程被 PDF 解析阻塞。

```mermaid
flowchart LR
    B["业务对话系统"] -->|HTTP 契约| R["外部 RAG 服务"]
    R --> P["文档解析与切片"]
    R --> V[("向量数据库")]
    R --> K[("关键词索引 BM25")]
    P --> V
    P --> K
```

### 1.2 防腐层（Anti-Corruption Layer）

不同 RAG 服务的请求字段（`question` vs `query`）和响应结构（`evidence` vs `chunks`）各异。客户端应内置协议适配与归一化层，向上层业务输出统一的 `DocumentChunk` 结构。

### 1.3 超时、重试与并发闸

检索处于对话主链路的关键路径上，必须设置：
- **短超时**：避免拖垮整体响应（如 10s 总超时、3s 连接超时）。
- **有限重试**：仅对 429/5xx/网络抖动重试，尊重 `Retry-After`。
- **并发信号量**：防止上游慢查询耗尽业务进程连接。

---

## 二、SaleBot 落位与分步流程

### 2.1 Kquery 与 Generic 双协议

`ExternalRagClient` 根据 `RAG_PROVIDER` 切换协议：
- **检索**：Kquery 调 `POST /ask`（`question/top_k/mode=auto`），读取 `data.evidence[]` 并过滤 `used=False`；Generic 调 `POST /search`。
- **归一化**：统一输出 `{chunk_id, doc_id, title, content, score(0~1)}`。
- **上传**：文本上传在 Kquery 模式下自动包装为 `.txt` 文件走 multipart 上传。

### 2.2 检索与降级时序

```mermaid
sequenceDiagram
    autonumber
    participant N as 对话图检索节点
    participant C as RAG 客户端
    participant K as Kquery 服务

    N->>N: 短句拼接历史与意图提示词
    N->>C: search(query, top_k)
    C->>C: 检查 RAG_BASE_URL 配置
    alt 未配置
        C-->>N: 抛 ExternalRagConfigError
        Note over N: 捕获并降级为空证据，不累计失败（G-01）
    else 已配置
        C->>C: 获取并发信号量（16）
        C->>K: POST /ask（带 X-Request-ID）
        alt 成功
            K-->>C: evidence 列表
            C-->>N: 归一化 chunks 与引用
        else 5xx 或 429
            C->>K: 退避重试（最多 2 次）
            K-->>N: 重试耗尽抛 ExternalRagError
            Note over N: 空证据降级 + 连续失败计数，达阈值转人工（G-01）
        end
    end
```

```mermaid
flowchart TB
    Q["用户问题"] --> R{"意图是否需跳过检索？"}
    R -->|问候/投诉/退款/转人工| SKIP["跳过检索直接生成"]
    R -->|其他| EN["查询改写与检索"]
    EN --> RES{"检索结果"}
    RES -->|有证据| GEN["注入 chunks 生成并标注 [n] 引用"]
    RES -->|无证据| EMPTY["空证据生成通用回答"]
    RES -->|未配置/故障| ERR["管理端 503 / 对话链路降级为空证据并计数转人工"]
```

---

## 本项目代码级步骤

1. `_config()` 每次请求校验 `RAG_PROVIDER / RAG_BASE_URL / 路径`；未配置或路径含 `..`、反斜杠时抛配置错误。
2. `_request()` 先获取并发信号量，再按 `max_retries+1` 次循环；429/5xx 按 `Retry-After` 或指数退避，网络错误按 `0.1×2^attempt` 退避。
3. 200/201 才视为成功；其他 4xx 或重试耗尽抛 `ExternalRagError`；全程受 10 秒总 deadline 约束。
4. `search()` 在 Kquery 模式发 `question/top_k/mode=auto`，读 `data.evidence[]` 并过滤 `used=false`；Generic 模式发 `query/top_k/score_threshold/tenant_id/request_id`。
5. `_normalize_hit()` 统一 `chunk_id / doc_id / title / content / score`，score 钳制 0~1，空 content 直接报错。
6. 管理端路由捕获 `ExternalRagError` 并映射 501/503/502/404；销售与客服图节点捕获异常后降级为空证据，上游连续失败达 `RAG_FAILURE_HANDOFF_THRESHOLD` 自动转人工（G-01）。
7. 记忆语义召回对异常降级并设 3s 单路超时，只损失召回能力，不影响对话。

---

## 三、设计取舍

| 决策 | 理由 | 边界 |
| --- | --- | --- |
| 禁止静默回退本地演示语料 | 防止金融销售场景引用错误知识 | 对话节点需显式捕获并转人工或友好提示 |
| 上传与检索分离超时（120s vs 10s） | 大文件解析耗时远长于检索 | 管理端限制文件 ≤50MB |
| 商品卡片直接查 MySQL | 价格库存要求强一致，不能依赖向量库 | 与 RAG 证据分开组装 |

---

## 四、已知边界

1. 对话检索节点已实现未配置/上游故障双分支降级与连续失败转人工（G-01）。
2. 管理端以文搜图在 Kquery 协议下返回 501 `RAG_FEATURE_UNSUPPORTED`。
3. `components/rag` 包内混入了供记忆系统使用的 Milvus 适配器，命名易与 HTTP RAG 客户端混淆。

---

## 五、检查清单

- [x] 未配置外部检索时，对话链路是否有明确兜底而非 500？（已按「未配置」与「上游故障」双分支降级，连续失败达阈值自动转人工）
- [ ] 重试是否只针对瞬时错误，且遵守 `Retry-After`？
- [ ] 检索结果是否做了分数归一化与无效证据过滤？
- [ ] 前端是否对 501 能力禁用了对应按钮？
