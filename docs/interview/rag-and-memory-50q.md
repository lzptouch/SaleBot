# RAG 检索与记忆系统面试 50 题

> **覆盖范围**：外部 RAG 双协议契约、查询改写、重试与并发、故障边界、知识库管理代理；记忆双写架构、事件流、事实版本链、确定性摘要与上下文注入。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知缺陷分开描述，不使用源码路径与行号。

---

## 0. 速查卡片

| 模块 | 核心实现 | 关键边界 |
|---|---|---|
| 外部 RAG | `ExternalRagClient`（Kquery / Generic） | 未配置时管理端 503、对话 500（SB-03） |
| 事件记忆 | Redis Stream + Mongo `events` / `memory_events` | 双写并存 |
| 事实记忆 | `unified_facts`（版本链）+ `memory_facts`（覆盖写） | DELETE 不清旧表（SB-11） |
| 语义召回 | Milvus `salebot_events` | 异常静默降级 |
| 摘要 | `memory_summaries` 确定性拼接 | 未注入提示词 |

```mermaid
flowchart LR
    G["销售/客服图"] --> R["外部 RAG 客户端"]
    R --> K["Kquery / Generic"]
    G --> M["记忆门面"]
    M --> E["事件流 + 向量"]
    M --> F["事实新旧双写"]
    M --> S["确定性摘要"]
```

---

## 一、外部 RAG 契约（Q1–Q15）

### Q1. SaleBot 的检索能力是内置的吗？
不是。文档解析、切片、嵌入、索引和检索全部委托给外部 RAG 服务（如本机 18090 端口的 Kquery），系统不内置演示语料。

### Q2. 支持哪两种 RAG 协议？
`kquery` 与 `generic`，通过 `RAG_PROVIDER` 切换。

### Q3. 两种协议的检索请求有什么区别？
Kquery 默认 `POST /ask`，请求体为 `{question, top_k, mode: "auto"}`；Generic 默认 `POST /search`，请求体为 `{query, top_k, score_threshold, tenant_id, request_id}`。

### Q4. 如何统一两种协议的返回结果？
归一化为 `{chunk_id, doc_id, title, content, score}`；Kquery 模式读取 `data.evidence[]` 并过滤 `used is False` 的证据，分数归一到 0~1。

### Q5. 文本上传在 Kquery 模式下如何处理？
因为 Kquery 以上传文件为主，客户端会把纯文本包装成 `{title}.txt` 文件，通过 multipart 接口上传。

### Q6. 管理端知识库支持哪些操作？
文档/文件上传、列表、详情、预览、重解析、摄入任务查询与重试、删除、检索、图谱构建与统计、以文搜图、健康检查，共 15 个代理接口。

### Q7. 以文搜图在所有模式下都可用吗？
不是。Kquery 模式下直接抛 `RagFeatureUnsupported`，管理端返回 501。

### Q8. 检索超时和上传超时分别是多少？
检索总超时默认 10s（连接超时 3s），上传超时 120s。

### Q9. RAG 客户端如何做重试？
对 HTTP 429、500、502、503、504 和网络错误最多重试 `RAG_MAX_RETRIES=2` 次，支持解析 `Retry-After` 响应头。

### Q10. 如何防止外部 RAG 慢查询拖垮业务？
使用 `RAG_MAX_CONCURRENCY=16` 的并发信号量限制单进程外部请求数，并记录 `salebot_rag_inflight` 与延迟指标。

### Q11. 销售检索前为什么要改写查询？
用户短句（如“多少钱”）缺乏上下文，系统会拼接最近历史用户发言，并按意图追加提示词，再调 `top_k=4` 检索。

### Q12. 客服检索在什么情况下会跳过？
当 `need_human=True` 或前置节点已出错时跳过检索，直接进入转人工或失败收口。

### Q13. 未配置 `RAG_BASE_URL` 时管理端返回什么？
返回 503 `RAG_UNAVAILABLE`，错误信息明确提示未配置外部知识库。

### Q14. 未配置 `RAG_BASE_URL` 时对话链路返回什么？
销售与客服图的检索节点未捕获配置异常，会冒泡为 HTTP 500 `INTERNAL_ERROR`（SB-03）。

### Q15. 为什么 README 中关于 RAG 降级的描述是矛盾的？
README 一处写未配置返回 503，另一处写使用内置演示语料；代码实际禁止静默使用本地语料，以 503/500 为准。

---

## 二、记忆双写架构（Q16–Q30）

### Q16. 记忆系统为什么有新旧两套存储？
迁移时引入了 SaleHelper 的记忆组件（Redis Stream + `events` + `unified_facts` + Milvus），同时保留了 SaleBot 原有的 `legacy` 实现（`memory_*` 集合），形成双写过渡。

### Q17. 一次事件记录会写哪些存储？
新组件写 Redis Stream `events:stream:{thread_id}`（TTL 30d，maxlen 2000）+ Mongo `events` + Milvus `salebot_events`；旧实现写 Mongo `memory_events`。

### Q18. 事件写入失败会阻断业务吗？
不会。Redis/Mongo 事件写入异常均 fail-open（记日志），Milvus 向量索引失败也仅记日志。

### Q19. 客户事实是如何抽取的？
完全依赖销售意图节点 LLM 输出的 `extracted_facts`，支持 `budget, team_size, interest, lifecycle, use_case, timeline, other` 白名单键和 `ADD/UPDATE/DELETE/NONE` 操作。

### Q20. 本地正则抽取事实的代码生效了吗？
没有。`legacy.extract_facts` 能识别预算、人数和版本意向，但全仓无调用方。

### Q21. 新旧事实表有什么区别？
新表 `unified_facts` 带 `version`、`superseded_by` 和 `retracted` 软删除版本链；旧表 `memory_facts` 按 `(account_id, key)` 覆盖写。

### Q22. 对话上下文实际读哪张事实表？
只读旧表 `memory_facts` 的前 6 条，因此新表的版本链和撤回状态不会影响当前上下文。

### Q23. 删除（DELETE）事实有什么一致性缺陷？
`DELETE` 只把新表标记为 `retracted`，**不删除旧表 `memory_facts` 中的旧值**，导致已撤回事实仍可能注入销售提示词（SB-11）。

### Q24. 写新事实表时人设字段正确吗？
不正确，`apply_llm_facts` 写 `unified_facts` 时硬编码了 `persona_id="per_advocate"`。

### Q25. 语义召回是如何工作的？
写事件时同步把文本向量化写入 Milvus；组装上下文时按查询召回 Top 2 相关历史事件，失败静默忽略。

### Q26. 确定性摘要什么时候触发？
在销售候选生成、转人工创建、客服会话结束、人工任务结束时同步触发。

### Q27. 确定性摘要包含什么内容？
读取最近 40 条 `memory_events`，统计事件类型计数，拼接最近 4 条用户诉求与 Top 10 事实，覆盖写入 `memory_summaries`。

### Q28. 摘要会被注入到下一轮对话吗？
不会。`context_for` 不读取摘要，摘要目前仅供管理端 `/admin/memory/query` 展示。

### Q29. 客服会话接入了记忆上下文吗？
没有，客服图状态未携带 `memory_context`。

### Q30. 管理端有哪些记忆查询接口？
`timeline`（读新事件存储）、`recall`（语义召回，未配向量时可能 500）、`query`（只查销售线程摘要，遗漏客服事件）、`facts` 查询与人工修正。

---

## 三、设计取舍与原理（Q31–Q42）

### Q31. 为什么外部 RAG 禁止静默回退本地语料？
金融与销售场景对事实准确性要求高，本地假语料可能给出错误的收益或条款承诺，显式失败优于误导客户。

### Q32. 为什么对话链路需要“空证据降级”？
检索无命中或短暂故障时，可以回退到通用回答或转人工，而不是直接 500；当前代码缺少这一层捕获。

### Q33. 新旧双写架构的优点和代价是什么？
优点是迁移平滑、不丢历史数据；代价是存储冗余、读取口径分裂和删除一致性缺陷。

### Q34. 确定性摘要和 LLM 摘要如何取舍？
确定性摘要零成本、低延迟、无幻觉，适合运营概览；LLM 摘要语义压缩更好，但增加成本，移植版 LLM 摘要构建器尚未接线。

### Q35. 为什么记忆事件用 Redis Stream + Mongo？
Redis Stream 提供低延迟追加与定长裁剪，Mongo 提供持久化与灵活查询；但当前时间线接口 `seq` 恒为 0，按时间戳排序。

### Q36. 记忆召回指标有哪些已知问题？
官方客户端曾存在重复定义的 `salebot_` / `salehelper_` 事件向量指标，且部分未导出或标签错误；现官方 12 个指标已全部合并导出，事件向量指标改为复用规范定义（SB-07 / SB-18 已修复）。

### Q37. 商品卡片与 RAG 证据如何协同？
RAG 提供政策/知识文本并标注 `[n]` 引用，MySQL 商品卡片提供结构化价格库存，两者在 `answer` 节点汇聚。

### Q38. 检索分数为什么要归一化？
不同向量模型和检索后端的原始分数范围不同，归一到 0~1 便于统一过滤和前端展示。

### Q39. `components/rag` 下的 Milvus 客户端是干什么的？
它是供记忆模块写入事件向量使用的适配器（DashScope Embedding + 本地 Milvus），并非 Kquery HTTP 客户端，命名容易混淆。

### Q40. 如果 Milvus 未启动，销售对话还能进行吗？
可以。语义召回异常被 `try/except` 静默忽略，仅损失历史语义召回能力。

### Q41. 如何改进事实生命周期管理？
统一以带版本链的事实存储为唯一读取源，完成旧表数据回填，确保 `ADD/UPDATE/DELETE` 原子生效。

### Q42. 管理端人工修正事实需要注意什么？
目前修正接口只操作旧表，若未来切换到新表读取，需要同步双写或废弃旧表。

---

## 四、排障与实践（Q43–Q50）

### Q43. 对话报 500 且日志显示 RAG 配置错误，怎么处理？
配置 `RAG_BASE_URL` 指向可用的 Kquery 实例；同时在代码上应为检索节点补充异常捕获与降级（SB-03）。

### Q44. 为什么客户已经说过预算，AI 下一轮还是不知道？
检查意图 LLM 是否输出了 `extracted_facts` → 是否成功写入旧表 `memory_facts` → 该事实是否曾被 DELETE 但残留在旧表。

### Q45. 为什么管理端记忆时间线里 `seq` 都是 0？
因为时间线接口读取的是移植版 `EventStore`，未维护递增 `seq` 字段，实际按 `timestamp` 排序。

### Q46. 如何验证外部 RAG 重试是否生效？
查看 `/metrics` 中的 `salebot_rag_retries_total` 与 `salebot_rag_requests_total{status=...}`。

### Q47. 知识库文件上传失败如何排查？
确认文件 ≤50MB → 检查 RAG 上传超时（120s）→ 查管理端返回的错误码（502 上游故障 / 503 未配置）。

### Q48. 为什么客服查询不到销售阶段的记忆？
因为客服链路未接 `memory_context`，且管理端 `memory/query` 只查 `customer:{account_id}` 销售线程。

### Q49. 移植的记忆聚合模块可以直接启用吗？
不可以。记忆服务 等模块引用了不存在的依赖，直接导入会报 `ModuleNotFoundError`。

### Q50. 如果要统一 RAG 与记忆架构，你的演进路线是什么？
先修复对话检索异常兜底 → 统一事实存储读写口径并清理死表 → 将客服接入记忆上下文 → 评估是否启用滚动摘要构建器。
