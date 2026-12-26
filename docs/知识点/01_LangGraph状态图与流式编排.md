# LangGraph 状态图与流式编排

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：状态图、并行分支与自定义流
> - 状态：**✅ 已实现**
> - 实现证据：`StateGraph`、`get_stream_writer`、`astream`
> - 关键缺口 / 偏差：无 checkpointer 持久化，进程中断即丢在途图状态
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文先讲 LangGraph 状态图的通用原理，再讲 SaleBot 双域编排的落地方式与取舍。

---

## 一、通用原理

### 1.1 StateGraph 的三个要素

LangGraph 将多步 LLM 工作流抽象为有向图：
1. **State（状态）**：跨节点共享的 TypedDict 或 Pydantic 模型，节点返回的部分字典会合并进全局状态。
2. **Node（节点）**：接收当前 State、返回状态更新的函数或协程。
3. **Edge（边）**：定义执行顺序；条件边根据路由函数返回值动态选择下一节点。

```mermaid
flowchart LR
    S([START]) --> N1["节点 A：读取状态"]
    N1 --> C{"条件路由函数"}
    C -->|分支 1| N2["节点 B"]
    C -->|分支 2| N3["节点 C"]
    N2 --> E([END])
    N3 --> E
```

### 1.2 并行扇出与汇聚

当两个子任务无数据依赖（如知识检索与商品查询）时，可从同一节点引出两条边并行执行，再在下游节点汇聚。注意：**并行分支不应同时写同一个 State 键**，否则后完成的分支会覆盖先完成的结果。

### 1.3 自定义流（Custom Stream）

LangGraph 的 `astream` 支持多种流模式：
- `values`：每步节点完成后的完整 State。
- `messages`：LLM token 级消息流。
- `custom`：节点内部通过 `get_stream_writer()` 主动写入的任意业务事件（如 `{"delta": "..."}`）。

将 `stream_mode=["custom", "values"]` 组合使用，可以在拿到节点内部逐 token 增量的同时，获得图执行完毕后的最终状态。

---

## 二、SaleBot 落位与分步流程

### 2.1 销售图：7 节点与两处条件跳转

销售图（`build_sales_graph`）采用线性主干 + 条件裁剪：
1. 入站节点裁剪文本并读取最近 8 条历史。
2. 意图节点识别意图、情绪与事实；若失败直接跳转到输出收口节点。
3. 策略节点规划人设与阶段目标；问候、投诉、退款、转人工四类意图跳过 RAG 检索，其余进入检索节点。
4. 回答生成 → 规则校验 → 输出收口。

### 2.2 客服图：8 节点与并行扇出

客服图（`build_service_graph`）在意图节点后并行执行外部 RAG 与商品卡片查询，再进入回答生成与合规守卫：

```mermaid
flowchart TB
    subgraph SG["销售图（7 节点）"]
        S0([START]) --> SI["入站"] --> SINT["意图"]
        SINT -->|失败| SOUT["输出"]
        SINT -->|正常| SST["策略"]
        SST -->|四类意图跳过| SA["回答"]
        SST -->|其他| SRAG["检索"] --> SA
        SA --> SVAL["规则校验"] --> SOUT --> SE([END])
    end
```

```mermaid
flowchart LR
    subgraph VG["客服图（8 节点）"]
        V0([START]) --> VI["入站"] --> VIT["意图"]
        VIT --> VRT["外部检索"]
        VIT --> VTL["商品工具"]
        VRT --> VAN["流式回答"]
        VTL --> VAN
        VAN --> VGD["合规守卫"] --> VHD["转人工判定"] --> VOP["输出"] --> VE([END])
    end
```

### 2.3 客服流式桥接步骤

```mermaid
sequenceDiagram
    autonumber
    participant WS as WS 路由
    participant SG as 客服图 astream
    participant ND as 回答节点
    participant GW as LLM 网关

    WS->>SG: 传入 state 与 on_delta 回调
    SG->>ND: 执行回答节点
    ND->>GW: stream_chat 请求
    loop 每个 token
        GW-->>ND: 文本增量
        ND->>SG: get_stream_writer 写 delta
        SG-->>WS: custom 事件触发 on_delta
        WS-->>WS: 向用户连接发送 message.delta
    end
    SG-->>WS: values 事件返回最终 State
    WS->>WS: 发送 ack 与 message.final
```

---

## 本项目代码级步骤

1. `build_sales_graph()` 依次 `add_node` 七个节点，`START → user_message_handler_node → intent_analysis_node` 为静态边；意图节点用 `sales_after_intent` 条件边在“有 error”时直接去 `output_generation_node`。
2. 策略节点用 `sales_route` 条件边决定是否经过 `rag_query_node`：只有 `greeting / complaint / refund / human` 跳过检索，其余都先检索再回答。
3. 销售图 `ainvoke` 的初始 State 只有 `text / account_id / thread_id / current_phase / memory_context`；`history` 由入站节点从 Mongo 读取最近 8 条消息后写入。
4. 客服图 `build_service_graph()` 在 `intent` 节点后同时连出 `retrieve` 与 `tool` 两条静态边，两个分支分别只写 `chunks` 与 `cards`，在 `answer` 节点汇聚。
5. `stream_service_graph` 把 `on_delta` 放进 State，调用 `astream(stream_mode=['custom','values'])`；`custom` 事件由回答节点内的 `get_stream_writer()` 产生，`values` 事件只保留最后一个 State。
6. 回答节点里 `writer({'delta': delta})` 与 `await on_delta(delta)` 成对出现；前者供 LangGraph 流消费，后者供 WS 路由即时下发。
7. 图没有 checkpointer，异常或进程退出后在途 State 丢失；销售靠候选表、客服靠已落库消息恢复业务事实，而不是恢复图执行位置。

---

## 三、设计取舍

| 决策 | 理由 | 代价 |
| --- | --- | --- |
| 双图独立构建、进程内缓存复用 | 销售与客服拓扑和风险等级不同，避免单图膨胀 | 共享逻辑（如合规）需抽成公共函数 |
| 生成与发送解耦（销售走候选表） | 高风险话术需人工审核或自动门槛过滤 | 链路比直接流式多一次状态落库 |
| 客服使用 `custom` 流而非裸 `messages` 流 | 业务可控制哪些 token 发给用户，并携带引用回填 | 节点内需手动桥接 writer 与回调 |
| 不使用 checkpointer | 每轮请求从 MySQL/Mongo 重建上下文，无状态服务易水平扩展 | 单轮图执行中途崩溃无法续跑 |

---

## 四、已知边界

- 图中没有 `interrupt` 人工暂停节点，人工审核发生在图外的候选表。
- 客服流式模式下，命中合规拦截会下发 `message.replaced` 撤回预览（F-04）。
- 检索节点已捕获 RAG 配置与上游异常：未配置降级为空证据，连续失败达阈值自动转人工（G-01）。

---

## 五、检查清单

- [ ] 并行分支写入的 State 键是否互不冲突？
- [ ] 流式回答是否处理了上游中断后的部分失败？
- [ ] 失败分支是否跳过了不必要的检索与生成调用？
- [ ] 前端是否同时处理了 `delta` 与 `final`，避免重复渲染？
