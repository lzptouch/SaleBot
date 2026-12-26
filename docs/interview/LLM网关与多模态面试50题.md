# LLM 网关与多模态面试 50 题

> **覆盖范围**：多 Provider 协议适配、场景与成本路由、重试与三态熔断、并发/RPM 限流、SSE 真流式、用量成本、工具注册表与视觉图片理解。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知缺陷分开描述，不使用源码路径与行号。

---

## 0. 速查卡片

| 模块 | 核心机制 | 关键配置 |
|---|---|---|
| 协议适配 | OpenAI / Anthropic / Gemini | `LLM_PROVIDERS` |
| 路由 | `(priority, cost, name)` 升序 | `scenes`、`cost_per_1k_*` |
| 熔断 | 三态 CLOSED/OPEN/HALF_OPEN | 阈值 3 次、冷却 30s |
| 限流 | 信号量 + 60s 滑动窗口 | `LLM_MAX_CONCURRENCY=20` |
| 视觉 | base64 + JSON 抽取 + 独立舱壁 | `VISION_MODEL`、并发 4 |

```mermaid
flowchart LR
    B["业务场景"] --> G["LLM 网关"]
    G --> R["过滤 + 排序 + 熔断检查"]
    R --> L["RPM + 并发信号量"]
    L --> P1["OpenAI 兼容"]
    L --> P2["Anthropic"]
    L --> P3["Gemini"]
    G --> U[("Mongo llm_usage")]
```

---

## 一、协议与路由（Q1–Q12）

### Q1. 为什么自研 LLM 网关而不直接用厂商 SDK？
统一三种协议的消息格式、流式增量与 usage 统计，集中实现场景路由、主备切换、熔断、限流和成本落库，业务代码只需指定 `scene`。

### Q2. 支持哪几种模型协议？如何适配？
`openai` 走 `/chat/completions`；`anthropic` 走 `/v1/messages` 并自动拆出 `system` 字段；`gemini` 走 `/v1beta/models/{model}:generateContent` 并转换 contents/parts 结构。向量接口仅支持 OpenAI `/embeddings`。

### Q3. `LLM_PROVIDERS` 如何配置密钥更安全？
支持 `api_key_env` 指定环境变量名间接读取，避免把明文 Key 写进配置 JSON；日志输出通过 `redacted()` 脱敏。当前本地 `.env` 存在明文 Key，生产需整改。

### Q4. 路由排序规则是什么？
先过滤支持当前 `scene` 的节点（`test/main` 场景绕过限制），排除熔断或探测中的节点，再按 `(priority, cost, name)` 升序排列。

### Q5. `tier` 字段参与路由决策吗？
不参与。`tier` 仅用于展示，真正影响选择的是 `priority` 与 `cost`。

### Q6. 成本是怎么计算的？有什么坑？
`cost = cost_per_1k_input + cost_per_1k_output`。如果某个节点没配置价格，成本默认为 0，会被当作“最便宜”在同优先级下优先选中。

### Q7. 非流式请求的重试策略是什么？
对 408/409/425/429/5xx 和网络异常，先在当前节点按 `LLM_RETRIES`（默认 1）做 0.5s→2s 指数退避，仍失败则记录熔断并切换下一节点。

### Q8. `chat_json` 如何保证结构化输出？
首次返回解析失败时，携带原始错误输出向**同一节点**发起一次 `temperature=0` 的修复请求。局限是若该节点故障不会切换备用节点。

### Q9. 提示词 YAML 为什么用正则替换变量？
避免 `str.format` 把 JSON 示例中的单花括号当作占位符解析报错；`{{var}}` 双花括号正则替换更安全。

### Q10. 业务中有哪些场景（scene）？
主要包括 `intent`（双域意图）、`strategy`（销售策略）、`answer`（销售/客服回答）、`compliance`（合规裁判）、`eval`（评测裁判）。

### Q11. 管理端如何测试 LLM 连通性？
通过 `GET /api/v1/admin/llm/health` 查看节点与熔断状态，`POST /api/v1/admin/llm/test` 发起测试调用。

### Q12. 未配置任何 LLM Key 时系统会怎样？
网关直接抛 `LLMUnavailable`；销售落库占位文案转人工审核，客服直接转人工，不会用本地模板伪装 AI 生成。

---

## 二、熔断、限流与流式（Q13–Q28）

### Q13. 熔断器有哪些状态？
`CLOSED`（正常）→ 连续失败达 `LLM_CIRCUIT_FAILURE_THRESHOLD`（默认 3）→ `OPEN`（冷却 30s）→ 冷却结束首个请求进入 `HALF_OPEN` 探测 → 成功回 `CLOSED`，失败回 `OPEN`。

### Q14. 半开状态如何防止大量请求同时涌入？
首个请求会把节点名加入 `_probing` 集合，其他请求在路由时看到该节点处于探测中便跳过，只放行一个探测请求。

### Q15. 半开探测存在什么边界 Bug？
如果探测请求加入 `_probing` 后，在限流器阶段因并发或 RPM 超限被限流，代码直接 `continue` 而未清理 `_probing`，导致该节点永久被视为“探测中”而不再被选中（SB-09）。

### Q16. 限流器由哪两部分组成？
每个 Provider 一个 `asyncio.Semaphore`（`LLM_MAX_CONCURRENCY=20`）和一个 60 秒滑动窗口 `deque`（`LLM_RPM`，默认 0 不限）。

### Q17. 触发限流会触发熔断吗？
不会。限流排队超时抛 `LLMRateLimited`，与上游服务故障区分，不累计熔断失败次数。

### Q18. 先扣 RPM 再抢信号量有什么问题？
如果信号量等待超时，之前扣掉的 RPM 令牌不会回滚，造成配额虚耗。

### Q19. 流式 `stream_chat` 为什么不做同节点重试？
流式生成对延迟敏感，且同节点重试会拉长首字等待；直接切换下一节点能更快恢复服务。

### Q20. 流式输出到一半断流了怎么办？
一旦已产出 token（`produced=True`），立即抛出 `retryable=False` 的部分失败错误并计数 `salebot_llm_stream_partial_failures_total`，不再切换节点，防止回答重复。

### Q21. 三种协议的 SSE 流如何解析？
分别处理 OpenAI 的 `choices[].delta`（带 `include_usage`）、Anthropic 的 `content_block_delta` 和 Gemini `alt=sse` 的 candidates 增量，统一 yield 文本。

### Q22. 并发信号量是在进程级还是节点级？
按 Provider 节点维护，单进程内所有业务场景共享该节点的 20 个并发槽位；多副本部署时各副本独立计数。

### Q23. LLM 用量记录在哪里？
Mongo `llm_usage` 集合，字段含 `trace_id, provider, model, scene, input/output_tokens, estimated_cost, latency_ms, streaming, ok`。

### Q24. 成本指标如何暴露？
成功调用累加自研注册表的 `salebot_llm_tokens_total`、`salebot_llm_latency_seconds`、`salebot_llm_requests_total`，并在 `/metrics` 导出。

### Q25. 上游返回 401/403 会重试或熔断吗？
认证错误属于客户端配置问题，代码主要对 408/409/425/429/5xx 与网络错误做可重试处理；配置错误需通过 `/llm/health` 排查。

### Q26. 网关关闭时会释放资源吗？
会。服务关闭钩子里调用 `close_gateway()` 关闭共享 `httpx.AsyncClient`。

### Q27. 如何排查某个 Provider 响应慢？
查 `/metrics` 的 `salebot_llm_latency_seconds` 分桶、Mongo `llm_usage.latency_ms`，并确认是否发生了重试或切换。

### Q28. 如果让你修复半开探测泄漏，怎么改？
在 `_acquire` 获取限流失败或任何异常退出的 `finally` 分支中清理 `_probing`；或将探测标记与限流获取封装为原子上下文管理器。

---

## 三、工具体系（Q29–Q36）

### Q29. 系统有多少个工具？分哪几类？
注册表共 16 项（15 个独立工具 + `product_search` 别名）：计算与文本 6 个、商品交易 5+1 个、知识与客户 4 个。

### Q30. 计算器工具如何防止代码注入？
使用 AST 白名单节点解析四则运算表达式，不使用 Python `eval`，杜绝任意代码执行。

### Q31. 哪些工具会写审计日志？
如 `profile_update`（更新客户资料）等写操作，`audit_required=True`，强制要求 `agent/admin` 角色并记录审计。

### Q32. 商品搜索在客服对话中是自动触发的吗？
客服图 `tool` 节点通过关键词匹配触发，查询 MySQL 上架商品生成卡片；管理端也可通过 `POST /admin/tools/{name}/invoke` 手动调用。

### Q33. 工具调用有指标埋点吗？
有。成功与失败都会记录 `salebot_tool_invocations_total` 与 `salebot_tool_duration_seconds`。

### Q34. `memory_recall` 工具调用失败会影响对话吗？
记忆语义召回在上下文组装时有异常捕获，失败会静默降级为仅使用结构化事实。

### Q35. 工具参数缺失怎么处理？
`ToolSpec` 声明必填参数与可选参数，执行前做参数校验，缺失时返回明确错误而不是直接抛未处理异常。

### Q36. 为什么商品卡片不通过 RAG 获取？
商品价格、库存属于高频变动的强一致交易数据，MySQL 查询比向量索引更实时准确。

---

## 四、多模态图片理解（Q37–Q50）

### Q37. 哪些端支持上传图片？
用户端销售对话与客服对话均支持，通过 `POST /user/sales/threads/{id}/images` 和 `/user/service/sessions/{id}/images` 上传。

### Q38. 图片上传有哪些限制？
格式限 PNG/JPEG/WebP/GIF，大小 ≤10MB（超限 413），并用 PIL 实际解码校验图片格式与宽高，空图返回 422。

### Q39. 图片大小校验有什么内存隐患？
路由层先 `await file.read()` 将整个文件读入内存再检查大小，超大并发上传可能造成内存峰值。

### Q40. 图片如何被视觉模型理解？
`VisionClient.describe` 将图片编码为 base64 Data URL，请求 `{VISION_API_BASE}/chat/completions`，`temperature=0.1` + JSON mode，输出 `{ocr_text, scene_summary, key_fields}`。

### Q41. 视觉理解失败会降级为纯文本对话吗？
不会。失败或超时抛 503 `VISION_UNAVAILABLE`，由前端提示用户。

### Q42. 视觉调用如何防止拖垮文本对话？
使用独立 `Bulkhead`，并发上限 `VISION_MAX_CONCURRENCY=4`，排队超时 10s 快速拒绝，不占用文本 LLM 的 20 个并发槽位。

### Q43. 图片理解结果如何进入销售/客服图？
`image_context_text` 把用户补充文本、`【图片场景】`、`【图片文字】` 拼成纯文本作为 `text` 输入，后续流程与文本消息完全一致。

### Q44. 图片附件在前端如何展示？
销售域在 Mongo `sales_messages` 存 `attachments` 与 `ocr_text`；客服域在 MySQL `cards` 存 `{kind: "image", url, ...}`；前端渲染 `<img>` 并展示 OCR 文本。

### Q45. 代码默认视觉模型是什么？
配置类默认 `qwen-vl-plus`，客户端兜底 `qwen-vl-max`；根目录 README 写的 `qwen3-vl-plus` 对应本机 `.env` 配置，存在默认值漂移。

### Q46. 生产环境部署多模态有什么依赖坑？
`pillow` 现已列入后端生产依赖清单，`--no-dev` 安装不会再因缺 `PIL` 导致启动失败（SB-06 已修复）。

### Q47. 本地 OCR 组件接线了吗？
没有。移植的 pytesseract 本地 OCR 与结构化字段抽取组件均未接入主链路，且后者的指标调用有未捕获的标签错误。

### Q48. 静态图片目录 `/uploads` 经过 Vite 代理吗？
不经过。后端返回带 `APP_PUBLIC_BASE_URL` 的绝对 URL，浏览器直接访问后端 8100 端口获取图片。

### Q49. 多副本部署时本地磁盘存图有什么问题？
各副本本地磁盘不共享，负载均衡到不同副本时图片可能 404，生产应改用对象存储或共享卷。

### Q50. 如果让你优化多模态链路，你会先做哪三件事？
① 流式读取上传文件边读边校验大小；② 把 `pillow` 移入生产依赖并统一视觉模型默认值；③ 增加按句缓冲或异步视觉预处理，提升大图并发稳定性。
