# 专题 · 提示词与模型配置表

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：YAML 提示词、场景路由与视觉模型核对
> - 状态：**📄 索引与基线**
> - 实现证据：应用包提示词目录、仓库根提示词目录、兼容配置命名空间
> - 关键缺口 / 偏差：存在双份 eval YAML；默认视觉模型名与 README 不一致；阶段模式固定主顾问
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> **本篇定位**：登记全部提示词 YAML 的接线状态、加载方式、LLM 场景路由、视觉与向量模型配置，以及双目录重复副本问题。
> **事实基准**：2026-12-13 当前代码，按应用包提示词目录全量文件、提示词加载器、LLM 网关与配置模块核对。

---

## 一、提示词加载与组装原理

提示词加载器 的逐步逻辑：

1. `PROMPT_DIR = 应用包/prompts`；`load_prompt(name)` 读取 `{name}.yaml`。
2. YAML 必须包含 `system_prompt`；`user_prompt` 缺省为 `{{input}}`。
3. 返回 `{"system": ..., "user": ...}`，`@lru_cache(maxsize=32)` 缓存；进程内修改 YAML 不会自动生效，需重启。
4. `_PLACEHOLDER = \{\{\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*\}\}`：只替换双花括号变量，缺失变量替换为空串。
5. `build_messages(name, **variables)` 返回 `[{"role":"system",...},{"role":"user",...}]`，交给 LLM 网关。

> 为什么不用 `str.format`：提示词里常有 JSON 示例的单个 `{`、`}`，会被 `format` 当作占位符导致 `KeyError`。

### 1.1 提示词渲染与模型调用时序

```mermaid
sequenceDiagram
    autonumber
    participant N as 图节点
    participant P as 提示词加载器
    participant G as LLM 网关
    participant U as 上游模型

    N->>P: load_prompt（模板名 + 变量字典）
    P->>P: 命中 LRU 缓存或读取 YAML
    P->>P: 正则替换双花括号变量
    P-->>N: system + user 消息列表
    N->>G: chat_json / stream_chat（scene）
    G->>U: 按路由与熔断策略发起请求
    U-->>G: 返回文本与 usage
    G-->>N: 结构化结果或流式增量
```

---

## 二、主链路 YAML 模板接线表

| 模板 | 所属链路 | 图节点 / 调用方 | 输出要求 | 状态 |
| --- | --- | --- | --- | --- |
| `sales_intent` | 销售 | `intent_analysis_node`（scene=`intent`，700 tokens） | 意图、置信度、情绪、异议、风险、事实 JSON | ✅ 已接线 |
| `sales_strategy` | 销售 | `strategy_analysis_node`（scene=`strategy`，700 tokens） | 人设、策略、要点、目标阶段 JSON | ✅ 已接线 |
| `sales_actor` | 销售 | `answer_generation_node`（scene=`answer`，temp=0.3，900 tokens） | 回答正文、引用、追问、风险 JSON | ✅ 已接线 |
| `service_intent` | 客服 | `intent` 节点（scene=`intent`） | 客服意图、是否需要人工 JSON | ✅ 已接线 |
| `service_answer_stream` | 客服 | `answer` 节点（流式，900 tokens） | 纯文本流式输出，引用 `[n]` 标注 | ✅ 已接线 |
| `service_answer` | 客服 | 非流式兼容路径 | 回答、引用、追问 JSON | ✅ 已接线 |
| `rubric_private_chat_v1` | 评测 | `JudgeService`（scene=`eval`） | 4 维 1~5 分 JSON | ✅ 已接线 |
| `rubric_intl_v1` | 评测 | 国际版评分标准 | 4 维 1~5 分 JSON | 🟡 备用 |

```mermaid
flowchart LR
    subgraph YAML["提示词资产"]
        S1["销售三件套<br/>intent / strategy / actor"]
        S2["客服三件套<br/>intent / answer / answer_stream"]
        S3["阶段模式<br/>primary_advisor 6 阶段 YAML"]
        S4["评测 Rubric<br/>private_chat / intl"]
        S5["未接线模板<br/>source / compliance / eval_judge 等"]
    end
    S1 --> G1["销售 7 节点图"]
    S2 --> G2["客服 8 节点图"]
    S3 --> G1
    S4 --> EV["管理端 LLM 裁判"]
```

---

## 三、全部 YAML 资产清单与接线状态

应用包内共 26 份 YAML：

| 目录 / 文件 | 用途 | 状态 |
| --- | --- | --- |
| `sales_intent.yaml` | 销售意图识别 | ✅ 主链路 |
| `sales_strategy.yaml` | 销售策略与人设 | ✅ 主链路 |
| `sales_actor.yaml` | 销售回答生成 | ✅ 主链路 |
| `service_intent.yaml` | 客服意图识别 | ✅ 主链路 |
| `service_answer.yaml` | 客服非流式回答 | ✅ 兼容路径 |
| `service_answer_stream.yaml` | 客服流式回答 | ✅ 主链路 |
| `compliance_review.yaml` | 合规复核 | ❌ 未接线：`review_compliance_llm` 无调用方；实际用合规裁判模块内硬编码 Prompt |
| `eval_judge.yaml` | 0~100 分制评测裁判 | ❌ 未接线：实际用 `JudgeService` + Rubric |
| `eval/rubric_private_chat_v1.yaml` | 私聊 4 维 Rubric | ✅ 主链路 |
| `eval/rubric_intl_v1.yaml` | 国际版 Rubric | 🟡 备用 |
| `private_chat/primary_advisor/phase_1~6_*.yaml` | 六阶段话术模式 | ✅ 被 `stage_patterns` 读取 |
| `private_chat/service_associate/service_associate_unified.yaml` | 服务专员统一话术 | ❌ 未被 `stage_patterns` 读取 |
| `source/actor_prompt_pa_ext.yaml` | 主顾问扩展 Actor | ❌ 未接线 |
| `source/actor_prompt_sa_ext.yaml` | 服务专员扩展 Actor | ❌ 未接线 |
| `source/actor_runtime_prompt.yaml` | Actor 运行时 | ❌ 未接线 |
| `source/intent_analysis_prompt.yaml` | Analyst 意图 | ❌ 未接线 |
| `source/memory_extractor_prompt.yaml` | 记忆抽取 | ❌ 未接线 |
| `source/strategist_prompt.yaml` | Strategist | ❌ 未接线 |

> **阶段模式固定主顾问**：`stage_patterns(phase, role_type='PRIMARY_ADVISOR')` 的默认参数没有调用方覆盖，`sales_answer` 直接调用 `stage_patterns(phase)`，因此无论实际 `persona_id` 是什么，注入的都是 `primary_advisor` 目录下的模式；`PEER_ADVOCATE` 目录不存在。

### 3.1 双目录重复副本治理

```mermaid
flowchart LR
    A["应用包 prompts 目录（26 份）"] --> C{"对比 8 份公共 YAML"}
    B["仓库根 prompts 目录（8 份）"] --> C
    C -->|逐字节相同| D["统一保留应用包内单一副本"]
    D --> E["将评测目录引用迁移至统一位置"]
    E --> F["删除重复目录并跑单测验证"]
```

仓库根 仓库根提示词目录 下 8 份文件（`eval/*` 2 份 + `private_chat/*` 6 份）与应用包逐字节相同；评测目录模块 的 `RUBRIC_DIR` 指向根目录，其余主链路读应用包。两份并存会导致修改一份、另一份不生效。

---

## 四、模型与场景路由配置

| 用途 | 配置键 | 代码默认值 | 说明 |
| --- | --- | --- | --- |
| 对话生成 | `LLM_PROVIDERS`（回退 `LLM_BASE_URL / API_KEY / MODEL`） | 空 providers；回退模型 `qwen-turbo` | 声明式数组，支持 OpenAI/Anthropic/Gemini |
| 场景过滤 | `scenes` 字段 | 空 = 全部场景 | `test/main` 绕过过滤 |
| 成本排序 | `cost_per_1k_input / output` | 0 | 未配置=0，会被当最便宜节点优先选中 |
| 并发 | `LLM_MAX_CONCURRENCY` 或 Provider `max_concurrency` | 20 | 每 Provider 一个信号量 |
| RPM | `LLM_RPM` 或 Provider `rpm` | 0（不限） | 60s 滑动窗口 |
| 熔断 | `LLM_CIRCUIT_FAILURE_THRESHOLD / COOLDOWN_SECONDS` | 3 / 30s | 连续失败跳闸 |
| 重试 | `LLM_RETRIES` | 1 | 单节点指数退避 |
| 文本向量 | `LLM_EMBEDDING_MODEL` | 空（不启用） | 仅 OpenAI `/embeddings` |
| 记忆事件向量 | `MEMORY_EMBEDDING_BASE_URL / API_KEY / MODEL / DIM` + `MEMORY_MILVUS_URI` | 未在 `.env.example` 列出 | 与主 RAG 独立；失败静默 |
| 图片视觉 | `VISION_API_BASE / API_KEY / MODEL / TIMEOUT_SECONDS` | `VISION_MODEL` 默认 `qwen-vl-plus`；客户端兜底 `qwen-vl-max` | README 写 `qwen3-vl-plus`，以部署环境变量为准 |
| 图像域-提取 | `LLM_PROVIDERS` scene=`image_extract` + `IMAGE_EXTRACT_*` | 实测配置 `qwen3-vl-plus`（源 MiniMax-M3 已 402 欠费） | 提示词 `image/shopping_analyze_v1`，购物场景结构化字段提取，`max_tokens` 8192→2048 递减 |
| 视觉并发 | `VISION_MAX_CONCURRENCY` / `VISION_ACQUIRE_TIMEOUT_SECONDS` | 4 / 10s | 独立 Bulkhead |
| 外部知识库 | `RAG_PROVIDER / BASE_URL / SEARCH_PATH / UPLOAD_PATH / FILES_PATH` | `generic` / 空 / 按协议默认 | 未配置时管理端 503、对话 500 |

---

## 五、模板变量与输出契约

| 模板 | 必需变量 | 输出契约 |
| --- | --- | --- |
| `sales_intent` | `text`、`account_id`、`history`、`memory_context` | `primary_intent`、`confidence`、`requires_human`、`emotion`、`key_objection`、`risk_level`、`extracted_facts[]` |
| `sales_strategy` | `text`、`intent_json`、`current_phase`、`allowed_phases`、`memory_context` | `persona_id`、`persona_reason`、`target_phase`、`phase_reason`、`strategy`、`key_points[]` |
| `sales_actor` | `text`、`persona_id`、`persona_reason`、`phase`、`strategy`、`key_points`、`chunks`、`cards`、`memory_context` | `answer`、`citations[]`、`risk_level`、`follow_up` |
| `service_intent` | `text`、`account_id`、`history`、`memory_context` | `primary_intent`、`confidence`、`requires_human`、`risk_level` |
| `service_answer` | `text`、`chunks`、`cards`、`history` | `answer`、`citations[]`、`follow_up`、`need_human` |
| `service_answer_stream` | 同上 | 纯文本，按 `[n]` 标注引用 |
| `rubric_private_chat_v1` | `case_input`、`rubric`、`expected_keywords`、`rule_report`、`answer` | `fact_discipline / alignment / human_likeness / actionability` 各 1~5 分 |

## 六、维护触发

- 新增或切换提示词模板、按人设拆分阶段 YAML，或清理 仓库根提示词目录 重复副本。
- 调整视觉/向量模型默认值、补充 `.env.example` 说明，或让 `stage_patterns` 读取实际人设。
