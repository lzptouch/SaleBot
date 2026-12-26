# LLM 网关多 Provider 路由与熔断限流

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：多协议适配、路由、熔断与限流
> - 状态：**✅ 已实现**
> - 实现证据：`ProviderSpec`、`_ordered`、熔断器与限流器
> - 关键缺口 / 偏差：半开探测泄漏已修；未配置成本的 provider 仍会被当作 0 成本优先
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解多模型网关的通用设计，以及 SaleBot 在协议归一化、故障转移和流式保护上的实现。

---

## 一、通用原理

### 1.1 为什么需要 LLM 网关

直接在各业务代码中调用模型 SDK 会导致：厂商协议耦合、无法统一主备切换、配额不可控、成本不可观测。LLM 网关将“选哪个模型”与“如何调用模型”收敛为统一基础设施。

```mermaid
flowchart LR
    B["业务场景 scene"] --> R["路由选择器"]
    R --> P1["Provider A（OpenAI 协议）"]
    R --> P2["Provider B（Anthropic）"]
    R --> P3["Provider C（Gemini）"]
    R --> L["统一限流与熔断"]
    L --> O["归一化文本 / usage / 成本"]
```

### 1.2 熔断器三态模型

- **CLOSED**：正常放行，统计连续失败次数。
- **OPEN**：连续失败超阈值后跳闸，冷却期内直接拒绝，避免雪崩。
- **HALF_OPEN**：冷却结束后放行单个探测请求；成功则闭合，失败则重新跳闸。

### 1.3 流式调用的特殊性

流式请求一旦已向客户端输出部分 token，就不能像普通 HTTP 请求那样透明重试或切换厂商，否则会出现回答重复或上下文错乱。因此流式网关必须区分“首 token 前失败”（可切备）与“首 token 后断流”（部分失败）。

---

## 二、SaleBot 落位与分步流程

### 2.1 配置与协议适配

`ProviderSpec` 声明 `name, kind, base_url, model, api_key_env, priority, scenes, cost_per_1k_input/output`。网关统一适配 OpenAI、Anthropic（自动拆 system）、Gemini 三种协议，并支持 `api_key_env` 间接读取密钥与脱敏输出。

### 2.2 一次非流式调用的完整流程

1. **过滤**：剔除不支持当前 `scene` 的节点（`test/main` 除外）。
2. **排序**：按 `(priority, cost, name)` 升序排列可用节点；排除处于 `OPEN` 或正在被探测的节点。
3. **限流**：先检查 60s 滑动窗口 RPM，再获取该节点的 `asyncio.Semaphore`（默认 20）。
4. **执行与重试**：可重试错误（429/5xx/网络异常）在当前节点按 `LLM_RETRIES` 指数退避后，切换下一节点。
5. **熔断更新**：成功清零失败计数；失败累加计数，达到 3 次进入 `OPEN`。
6. **落库**：成功调用写入 Mongo `llm_usage` 并累加自研 Prometheus 指标。

```mermaid
flowchart TB
    S["chat(messages, scene)"] --> F["过滤支持 scene 的 Provider"]
    F --> O["按 priority + cost + name 排序"]
    O --> P{"遍历候选节点"}
    P --> L["获取 RPM 与并发信号量"]
    L --> C["chat_json / chat 请求"]
    C -->|成功| U["记录 usage 与成本"] --> E([返回结果])
    C -->|可重试错误| RT{"重试次数未耗尽？"}
    RT -->|是| C
    RT -->|否| CB["记录熔断失败"] --> P
    P -->|全部失败| X["抛 LLMUnavailable"]
```

### 2.3 流式状态流转

```mermaid
sequenceDiagram
    autonumber
    participant B as 业务节点
    participant G as LLM 网关
    participant P as 上游模型

    B->>G: stream_chat
    G->>G: 获取信号量并检查熔断
    G->>P: 发起 SSE 请求
    alt 首 token 前失败
        P-->>G: 连接失败 / 429
        G->>P: 切换下一 Provider
    else 正常输出
        loop 每个 SSE chunk
            P-->>G: delta
            G-->>B: yield 文本增量
        end
    else 输出中断流
        P-->>G: 连接断开
        G-->>B: 抛部分失败错误（retryable=False）
    end
```

---

## 本项目代码级步骤

1. `load_providers()` 解析 `LLM_PROVIDERS` JSON，过滤 `enabled=False`、空 `base_url/model`，按 `(priority, name)` 排序；为空时回退单个 `LLM_BASE_URL` 节点。
2. `chat()` 先 `_ordered(scene)`：过滤场景、剔除熔断/探测节点、按 `(priority, cost, name)` 升序；`cost` 为 0 的节点会排在最前。
3. `_acquire()` 在节点冷却结束且连续失败达阈值时把它加入 `_probing`，随后调用 `_Limiter.acquire()`；若此时被限流或超时，`except` 分支会 `discard` 掉探测标记再抛出，避免该 provider 被永久跳过（SB-09 已修复）。请求真正发出后的成功 / 失败路径也各自清理标记。
4. 同节点内按 `LLM_RETRIES+1` 次调用 `_call`；可重试异常按 `min(0.5×2^retry, 2s)` 退避，仍失败才切换下一节点。
5. 成功调用走 `_mark_success()`（清零失败、记录 p95、清理探测标记）和 `_record()`（指标 + Mongo `llm_usage`）；失败只累加指标，不写 `llm_usage`。
6. `stream_chat()` 一旦 `produced=True` 后断流，立即抛 `retryable=False` 的部分失败，不切换 Provider；未产出时才允许切备。
7. `chat_json()` 解析失败只向原节点发一次 `temperature=0` 修复请求，不跨节点切换。

---

## 三、设计取舍

| 方案 | 优点 | 本项目取舍 |
| --- | --- | --- |
| 网关层统一适配 vs 厂商 SDK | 减少依赖、协议可控 | 使用 `httpx` 直连 REST，便于自定义 Anthropic/Gemini 报文 |
| 成本参与排序 | 同优先级下自动选便宜模型 | 未配置价格默认为 0，需注意“免费”假象 |
| 同节点重试 + 跨节点切换 | 兼顾瞬时抖动与节点级故障 | 流式不做同节点重试，防止重复输出 |
| JSON 修复请求 | 提升结构化输出成功率 | 当前固定使用原节点修复，原节点故障时不会切备 |

---

## 四、已知边界（SB-09）

1. **半开探测死锁（已修复）**：节点进入 `HALF_OPEN` 时先加入 `_probing` 集合，若随后在限流器处被限流，旧实现不会清理标记，该节点将永久不再被选中；现已在限流 / 超时异常路径与成功 / 失败路径统一清理。
2. **RPM 令牌虚耗**：先扣 RPM 再抢并发信号量，信号量等待超时后令牌不回滚。
3. **进程内状态**：熔断计数与信号量都在单进程内存中，多副本部署时各副本独立计算。

---

## 五、检查清单

- [ ] 上游返回 401/403 是否会被当作可重试错误而白白切换？
- [ ] 流式输出中途断开是否会产生重复前缀？
- [x] 半开探测失败或限流后，探测标记是否正确清理？（异常路径与结果路径均已清理，并有专项单测）
- [ ] 每个节点的成本与场景标签是否配置完整？
