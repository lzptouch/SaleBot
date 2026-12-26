# 图像识别与多模态迁移面试 50 题

> **覆盖范围**：imageIdentify → SaleBot 迁移取舍与购物场景工具化（`analyze_image`）、内容键幂等、多图批次指纹、进程内单飞、3 节点图（无分类）、请求级 deadline、防脏闸门、MySQL 改写、RBAC 归口与历史对比实测。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知边界分开描述，不使用源码路径与行号。

---

## 0. 速查卡片

| 模块 | 核心机制 | 关键契约 |
|---|---|---|
| 端点归口 | 用户 4 操作（无写），管理端 19 操作（审核 CRUD 已删） | `/api/v1/user/images/*`、`/api/v1/admin/images/*`、`analyze_image` 工具 |
| 内容键 | 单图 MD5；多图 `m_{N}_{avg32}` | `matchedScore=1.0` 跳过模型 |
| 单飞 | 进程内 `OrderedDict` + `shield` | 上限 256，失败不共享 |
| 图结构 | 3 节点（无分类）+ 图外提取 | preprocess → content_key → aggregate |
| 模型 | 购物场景结构化提取 | scene `image_extract`，提示词 `image/shopping_analyze_v1` |
| 超时 | 共享 115s deadline | 200 + `truncated=true` |
| 落库 | MySQL upsert + 落库闸门 | 失败零入库 |
| 对话联动 | 发图同步调用工具 + 订单联查 | 视觉故障降级不丢消息 |

---

## 一、迁移背景与架构边界（Q1–Q8）

### Q1. 为什么把 imageIdentify 迁进 SaleBot，而不是继续独立部署？
SaleBot 已有用户体系、四端 RBAC、LLM 网关与审计能力；独立服务需要重复维护 ApiKey 鉴权、Gradio 控制台和一套部署资产。迁入后图像能力成为销售/客服的增强域，用户发图即可分析，管理端统一治理。

### Q2. 迁移时最大的架构决策是什么？
五个：放弃 ApiKey 签名改用 SaleBot 会话/CSRF/RBAC；PostgreSQL 改写为 MySQL；模型直连改走 `LLMGateway` 并封装为 `analyze_image` 工具嵌入销售/客服会话；用户端只留分析与本人读取（前端独立图像页已下线）、其余 19 个端点全归管理端；3 张表统一 `image_*` 命名（已审核图像表已删除）。

### Q3. 哪些源系统能力明确没有迁移？
ApiKey 签名中间件、分级三文件日志、Agent 实例池（改为无状态 Agent）、Gradio WebUI、Dockerfile 与 K8s 清单，以及 `/analyze` 旧兼容壳。向量检索在源系统早已物理删除，也不存在迁移问题。

### Q4. 为什么没有复用 SaleBot 已有的 `VisionClient`？
`VisionClient` 只支持单图、无重试、无思维链剥离，且自带 4 槽舱壁服务于会话内 OCR/场景摘要。图像识别需要多图整批判定、重试与 8 字段提取，SLA 不同，混用会互相抢槽位。

### Q5. 图像识别图与销售/客服 LangGraph 是什么关系？
图像分析是独立的 3 节点流水线 + 图外购物字段提取。会话里发图时**同步调用 `analyze_image` 工具**，将购物结构化字段（`scene_type`、`key_fields`、`reply_points`）与联查到的订单状态注入 `AgentState.image_analysis`，直接驱动销售与客服回复；视觉故障时降级保留图片消息。

### Q6. 为什么用 `uploads/image_analysis/` 落盘原图？
两个用途：管理端查看记录时能预览缩略图；管理员点「按原图重跑」时能直接读取本地文件重新分析，无需用户重新上传。

### Q7. 用户端为什么没有 `PUT/DELETE` 端点？
模型结论是内容键复用的事实源。如果允许用户改写 `trade_result`，篡改内容会被后续所有同图请求以 `matchedScore=1.0` 永久复用，相当于篡改放大器。

### Q8. 迁移后如何软回滚？
`IMAGE_ENABLED=false` 时所有图像端点统一返回 503 `IMAGE_DISABLED`，已落库的 3 张表数据完整保留，不删表。

---

## 二、内容键、单飞与幂等（Q9–Q18）

### Q9. 内容键是怎么算的？
单图取原始字节的 MD5（32 hex）；多图取 `m_{N}_{avg32}`，`avg32` 是各图 MD5 转 128 位整数后的算术平均值格式化为 32 hex。

### Q10. 多图为什么用算术平均而不是直接拼接 MD5 再哈希？
求和满足交换律，同一批图换顺序提交得到同一个 `image_id`，天然幂等。拼接哈希对顺序敏感，用户调整图片顺序就会重复分析。

### Q11. 算术平均有什么风险？怎么缓解？
理论上不同图片集合可能撞出相同平均值，且无法从键还原单图。 SaleBot 在 `image_metadata` 中保留全部逐图 MD5，供管理端审计核对。

### Q12. 有了数据库唯一索引，为什么还需要进程内单飞？
唯一索引只能防止「写两行脏数据」，防不住「并发窗口内两次都查不到 → 调两次模型 → 后写覆盖先写」。单飞在并发窗口内合并请求，直接省掉重复的模型调用。

### Q13. 单飞为什么用 `asyncio.shield`？
防止 follower 客户端断开（取消等待）时连带取消 leader 的 Task，导致正在执行的真实分析前功尽弃。

### Q14. 单飞为什么「只广播成功、不共享失败」？
如果 leader 因一次上游瞬态 502 失败，所有 follower 直接拿到同样异常会把一次抖动放大成批量失败。follower 捕获异常后自行重试一次，提高整体成功率。

### Q15. 单飞在多副本下会怎样？
`_inflight` 是进程内字典，多副本下同图落不同 Pod 会各算一次。后果只是重复消耗视觉配额，MySQL upsert 保证数据仍只有一行，因此登记为可接受的设计边界。

### Q16. 什么时候会生成降级内容键？怎么处理？
任一图片 MD5 缺失时退化为 `req-{request_id}`。这种键不可复现，打 WARNING 且被 G-3 闸门拦截，**绝不落库**。

### Q17. MySQL 的 upsert 是怎么写的？有什么坑？
用 SQLAlchemy MySQL 方言 `insert().on_duplicate_key_update(...)`，并加 `id=LAST_INSERT_ID(id)` 让冲突时也能拿到原行 ID。注意每次冲突都会消耗一个自增 ID，不能用自增差值统计新增行数。

### Q18. 命中内容键后还会调用提取模型吗？
不会。提取触发条件为 `not matched and not skip_llm`，命中内容键即 0 次模型调用。

---

## 三、工作流、模型与输出校验（Q19–Q30）

### Q19. 3 个节点各自做什么？
`preprocess` 初始化单图状态并做单图前置快查；`content_key` 做单图双保险快查；`aggregate` 命中回查并组装逐图结果（原 `classify` 分类节点已移除）。

### Q20. 多图请求为什么不走 `content_key` 节点？
多图只认「整批结论」：即使批内某张图曾被单图分析过，也不能拿单图结论替代整批合并结论。因此多图在 `preprocess` 后直接按整批指纹决定命中或进入提取。

### Q21. `aggregate` 里命中后为什么还要回查？
快查（尤其 Redis 缓存）与真正组装之间，记录可能被管理员删除。回查发现 miss 时降级为未命中并转入图外提取，避免返回空结果。

### Q22. 为什么 `extract` 不放进图里？
图表达的是「内容键命中与结果归并」，而提取是「跨多张图合并成一组购物结构化字段」的请求级操作。放在图外由服务层驱动，职责更清晰。

### Q23. 为什么取消了分类节点，直接做购物场景提取？
SaleBot 的图像是购物咨询与售后凭证，无需先做金融/非金融分类。直接以原图调用 `image_extract` 输出 `scene_type` 等购物字段，减少一次模型往返，避免延迟与 Token 翻倍。

### Q24. 接入 SaleBot LLM 网关时最容易踩的三个坑是什么？
① provider 必须显式写 `scenes: ["image_extract"]`，否则路由匹配不到；② `kind` 必须是 `openai`，因为 Anthropic/Gemini 分支不支持多模态 content 数组；③ `extra` 必须为空，不能继承文本模型的 `thinking` 参数。

### Q25. 视觉 provider 并发打满时返回什么状态码？
网关抛 `LLMRateLimited`，`chat()` 尝试下一个 provider，全部失败后抛 `LLMUnavailable`，对外表现为 **503 `IMAGE_MODEL_UNAVAILABLE`** 而不是 429。429 只来自四个 Bulkhead。

### Q26. 思维链是怎么清洗的？
先剥离闭合的 `<think>…</think>`，再剥离未闭合的 `<think>…` 截断尾部，兼容独立的 `reasoning_content` 字段。顺序必须是：剥离 → JSON 截断修复 → 别名归一 → R1~R8 校验。

### Q27. 提取重试时为什么要递减 `max_tokens`？
视觉思考型模型的思维链会占用输出预算。首次给 8192，失败后按 0.8 倍递减（下限 2048），在控制成本的同时避免长思维链反复打满。

### Q28. `validate_output_payload` 做了什么？
空输入直接返回 None；对 `scene_type`、`urgency` 做枚举兜底，字符串金额转数值，缺失字段补 None，描述/OCR 全空时降级为 None；软校验只记录 `issues` 不阻断。

### Q29. 聊天发图时视觉模型不可用会怎样？
`_analyze_chat_upload` 捕获 5xx 领域错误后降级保留图片消息，并在上下文中注入「图片结构化分析暂时不可用」提示，避免用户上传被直接拒绝；独立图像分析接口仍返回 503。

### Q30. JSON 截断修复能处理所有坏 JSON 吗？
不能。它主要处理「末尾恰好是完整键值对但缺右花括号」的情况；对未闭合的字符串不强行补全，解析失败会进入重试。

---

## 四、超时、并发与防脏（Q31–Q38）

### Q31. 请求级 deadline 为什么比固定分段超时好？
固定分段超时的总和容易超过边缘网关 120s 上限，用户拿到 502/504。共享 deadline 让每级只看剩余预算（`min(cap, 剩余)`，下限 0.5s），超时时返回 200 + `truncated=true` 和已完成的部分结果。

### Q32. 剩余预算不足时怎么降级？
剩余预算 <10s 直接跳过提取，`analysis=null` 并返回已有描述；节点超时则以占位结果补齐该图，响应 `truncated=true`。

### Q33. 四层落库闸门分别拦什么？
降级内容键（`req-*`）、全部图失败或被截断（`no_valid_result`）、未命中但提取结果为空（`extract_failed`）均不落库，防止脏数据被内容键永久复用。

### Q34. 为什么 PG 叫「Fail-Hard」而 Redis 叫「Fail-Open」？
MySQL 是唯一事实源，写失败必须让整个请求失败，不能假装成功；Redis 只是缓存，读失败回源 MySQL、写失败跳过缓存、冷却读失败直接放行，均不阻断主流程。

### Q35. 两端一致删除的顺序是什么？
先删 MySQL，成功后再重试删 Redis（默认 3 次，指数退避）。MySQL 删失败绝不动缓存；Redis 重试耗尽只在响应里标 `cache_deleted=false` 并记 ERROR，由对账脚本清理。

### Q36. 四个 Bulkhead 分别防什么？
`image_admission` 防接入洪峰；`image_workflow` 防工作流堆积；`image_download` 防外部 URL 慢连接拖垮连接池；`image_pdf` 把 CPU 密集的解码/拆页挪出事件循环并限流。

### Q37. 响应日志为什么查的时候可能晚几秒？
响应日志通过 `deferred.schedule` 在响应发出后异步写入，实现对响应延迟零贡献；停机时 `lifespan` 会 `drain(5s)` 收尾。秒级延迟是设计使然，不是丢日志。

### Q38. 请求日志和响应日志为什么要拆两张表？
请求日志在链路早期同步写，用于拿到自增 `request_id` 串联全链路并保存请求期业务快照；响应日志记录结果快照、`is_success` 与 `error_detail`，两者生命周期和写入时机不同。

---

## 五、数据模型、权限与实测（Q39–Q50）

### Q39. PostgreSQL 迁 MySQL 时索引和约束怎么处理？
`image_analysis.image_id` 直接内联 UNIQUE，杜绝源系统 `try/except` 建索引失败静默退化；原 `image_reviewed` 人工审核表与 `is_business`/`confidence` 分类列已通过迁移 `d5e6f7a8b9c0` 删除。

### Q40. 为什么新建表靠 `create_all`，还要注意什么？
SaleBot 启动时执行 `Base.metadata.create_all`，但它不会给已存在的表加列或删列，改表结构必须补 Alembic revision 并先执行 `alembic upgrade head`。

### Q41. 权限矩阵是怎么设计的？
`user` 只加 `image:analyze` 与 `image:record.read.own`；`agent`/`reviewer` 不授任何 `image:*`；`admin` 是 `{"*"}`。由于运行时权限取「内置 `ROLE_PERMISSIONS` 字典 ∪ 数据库动态权限」的并集（SB-08 已修复），权限码既可写进 `ROLE_PERMISSIONS` 常量，也可由管理员在管理端动态授予。

### Q42. 源系统的 `ApiKeyMiddleware` 为什么被删掉？
它与 SaleBot 的 Cookie 会话、CSRF、四端隔离和 `account_id` 归属冲突。并存会产生两套身份，绕过 Session 的请求无法做用户配额与越权隔离。

### Q43. 管理端相比源系统新增了哪两个治理能力？
`POST /admin/images/records/{image_id}/replay`（读本地落盘原图按记录重跑）和 `POST /admin/images/cache/purge`（按 `image_id` 前缀清 Redis，要求至少 4 字符防误清）。

### Q44. 监控体系有哪些组件？
13 个 `salebot_image_*` 指标进自研 Registry 经 `/metrics` 导出；7 个探针（5 local + 2 external）；1000 条错误环形缓冲 + 180 分钟桶；舱壁水位与分阶段耗时；默认不落库、不调 LLM 的 dry-run 模拟。

### Q45. 运行时开关有哪些？有什么限制？
`cache_enabled`、`fail_cooldown_enabled`、`persist_enabled`，通过 `/admin/images/monitor/switches` 修改，内存态、重启复位；`IMAGE_ENABLED` 是环境变量总开关。

### Q46. 源系统的历史压测结论是什么？能直接套到 SaleBot 吗？
源系统 K8s 2 副本吞吐约为单副本 2.4×，3× 突发 0 错误 0 429，CPU 峰值仅 19%（瓶颈在云模型时延而非 CPU）。不能直接套用，因为 SaleBot 是单实例且换了提取模型，需重新标定。

### Q47. 怎么用 `image_probe.py` 标定视觉模型并发？
按 `--ramp 1,2,4,8` 阶梯对 `image_extract` 发压，统计限流/错误与时延，找到最大无拒绝并发后打 8 折回填 provider `max_concurrency`。

### Q48. 迁移前的双项目同图对比结果如何？
历史迁移验证曾用 32 个金融交易用例对比源系统与 SaleBot（当时统一用 Kimi 分类 + `qwen3-vl-plus` 提取），业务判定与核心字段 32/32 一致。注意：当前 SaleBot 已切换为购物场景分析契约，不再提供金融交易字段。

### Q49. 对比中发现了源系统哪些既有问题？
源 MiniMax 订阅额度耗尽（402）；纯计算模式下多图批次路径仍尝试写未初始化的 PG 并自行降级告警；提取节点预算 130s 装不下 45s×3 重试。这些都没有带入 SaleBot。

### Q50. 这个域目前最大的生产边界是什么？
单实例进程内语义（单飞、错误缓冲、下载缓存不跨副本）和本地磁盘附件存储。扩多副本前需要引入 Redis 结果键做全局单飞，并把附件迁到共享存储或对象存储。
