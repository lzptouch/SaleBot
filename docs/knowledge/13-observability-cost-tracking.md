# 可观测性双轨指标与成本追踪

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：双注册表、用量成本与前端遥测
> - 状态：**✅ 已实现**
> - 实现证据：`Registry.render`、`llm_usage`、`installTelemetry`
> - 关键缺口 / 偏差：视觉抽取指标标签已修复，门禁支持双向校验（G-00）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解可观测性的三大支柱与指标工程实践，以及 SaleBot 在演进中形成的双轨现状。

---

## 一、通用原理

### 1.1 Metrics、Logs、Traces

- **Metrics（指标）**：聚合数值（请求数、延迟分布、错误率），适合告警与容量规划。
- **Logs（日志）**：离散事件详情，适合定位单次异常。
- **Traces（链路）**：跨模块的调用链路与 `trace_id` 传播。

### 1.2 指标标签（Label）规范

Prometheus 指标在定义时固定标签名，写入时必须严格匹配。对 Histogram 调用 `.set()` 或传入未定义的标签键会抛出异常；如果埋点代码用 `try/except: pass` 吞掉异常，会造成“代码看似有埋点、实际数据为空”的假象。

```mermaid
flowchart LR
    subgraph GOOD["规范埋点"]
        D["定义 Counter/Histogram 与标签"] --> W["按定义写入 .inc() / .observe()"]
        W --> E["/metrics 统一导出"]
    end
    subgraph BAD["反模式（SaleBot 部分存在）"]
        D2["官方客户端定义指标"] --> W2["标签不匹配或类型错误"]
        W2 --> EX["抛 ValueError 被 except 吞掉或致业务崩溃"]
        D2 --> NE["无 generate_latest 导出"]
    end
```

---

## 二、SaleBot 双轨现状与数据流

### 2.1 自研注册表（可见）

自研指标注册表实现了轻量内存 Counter/Gauge/Histogram，由业务代码直接调用 `metrics.inc/observe/set`，在 `GET /metrics` 渲染出 **21 个指标**（HTTP、WS、LLM、RAG、工具、前端遥测），另有图像识别域 14 个 `salebot_image_*` 指标由视觉域单独埋点。

### 2.2 官方客户端（已合并导出）

官方监控指标定义与视觉 / 合规 / 记忆组件使用 `prometheus_client` 默认注册表定义了 **12 个指标**，现经 `generate_latest()` 与自研注册表按名去重后**一并导出**；`salebot_vision_extract_failed_total` 漏声明 `reason` 标签的问题已修复，`check_monitoring_refs` 支持双向标签校验。事件向量指标此前以 `salehelper_` 前缀重复定义，导致规范指标名只定义不增长，现已改为复用规范定义（SB-18）。

```mermaid
sequenceDiagram
    autonumber
    participant C as Prometheus 抓取器
    participant S as /metrics 路由
    participant R as 自研 Registry
    participant G as 官方默认 Registry

    C->>S: GET /metrics
    S->>S: 刷新 WS 连接数与账号数 Gauge
    S->>R: render() 输出自研指标文本
    S->>G: generate_latest() 输出官方指标文本
    S->>S: 按指标名去重后合并
    S-->>C: 200 text/plain（实测 21 个指标族）
```

### 2.3 LLM 成本与前端遥测流

```mermaid
flowchart TB
    subgraph BE["后端成本链路"]
        L["LLM 调用返回 usage"] --> C["按 Provider 单价计算 estimated_cost"]
        C --> M[("Mongo llm_usage")]
    end
    subgraph FE["前端遥测链路"]
        E["window error / unhandledrejection"] --> P["POST /observability/client-errors"]
        W["PerformanceObserver FCP/LCP"] --> Q["POST /observability/web-vitals"]
        P --> M2[("Mongo + 自研指标")]
        Q --> M2
    end
```

---

## 本项目代码级步骤

1. `Registry` 提供 `inc / set / observe` 与 `render()`；`GET /metrics` 抓取时先刷新 WS 连接数与账号数两个 Gauge。
2. HTTP 指标在 Trace 中间件写；LLM 指标在 `_record / 失败分支 / 熔断切换` 写；RAG 指标在 `_request` 的 finally 写；工具指标在 `execute_tool` 写。
3. 官方 `prometheus_client` 指标在视觉、合规、记忆、评测组件内写，并与自研 `Registry` 合并导出。
4. 视觉抽取失败指标已补 `["reason"]` 标签，四条降级分支正常返回 `invalid` DTO（G-00）。
5. `/health/ready` 只检查 MySQL/Redis/Mongo；`/health` 始终 200；外部 LLM/RAG/Vision 不在探针范围。
6. `LLMGateway._record()` 成功时写 `llm_usage`（含 `estimated_cost`、`streaming`、`ok`）并累加 token/latency 指标；失败不落库。
7. `service.performance` 的 `accepted` 与 `avg_csat` 已按真实归属与评价落库统计（F-07）。

---

## 三、设计取舍

| 方案 | 优点 | 缺点 |
| --- | --- | --- |
| 自研轻量 Registry | 零额外运维依赖、单事件循环无锁 | 功能简陋，无原生 Histogram 分位数与生态兼容 |
| 官方 prometheus_client | 标准生态完善 | 异步单进程下需避免重复注册与标签错误 |
| Mongo 存 LLM 用量明细 | 便于按场景/链路追溯成本 | 高频写入需关注集合增长 |

---

## 四、已知边界

- 存活/就绪探针仅覆盖 MySQL/Redis/Mongo，不覆盖外部 LLM 与 RAG。
- 无告警评估与外发机制，无统一结构化日志格式。
- 客服绩效表无写入点，坐席平均 CSAT 与接入量恒为 0。

---

## 五、检查清单

- [ ] 所有定义的指标是否都能在 `/metrics` 抓取到？
- [ ] 指标写入是否经过真实调用验证而非只看定义？
- [ ] 健康检查失败是否能准确反映关键依赖故障？
- [ ] LLM 单价是否配置完整，避免成本统计为 0？
