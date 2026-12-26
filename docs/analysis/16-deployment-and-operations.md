# 16 · 部署与运维

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：Compose 三库、应用编排、环境变量与 16 个后台 job
> - 状态：**✅ 已实现**
> - 实现证据：三库 Compose + 应用 Compose、后端与四端镜像、`.env.example`、Vite 代理
> - 关键缺口 / 偏差：演示密钥为明文默认值，生产需覆盖；非标准端口需显式设置 `VITE_CLIENT_APP`
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](./README.md)。
<!-- doc-status:end -->

> **本篇定位**：说明 Compose 基础服务与应用编排、后端启动与配置项漂移、前端开发代理与生产镜像、密钥安全及常见排障步骤。
> **事实基准**：2026-12-19 当前代码，按 Compose 编排、Dockerfile、Nginx 配置、后端环境变量示例、配置类与四端构建配置 核对。核心缺陷 **SB-12**（已修复）。

---

## 一、当前交付形态

SaleBot 是**单实例开发/演示部署形态**，同时提供开发态与容器化两套编排：

- 数据层由部署编排目录的 Compose 编排 MySQL、Redis、MongoDB 三个容器。
- 开发态：后端以本地虚拟环境运行（`.venv/bin/python -m app.main`，监听 8100），前端以四个独立 Vite 开发服务器运行（5273~5276）。
- 容器态：后端非 root 镜像 + 四个 Nginx 静态镜像，由应用编排一键起全栈（18080~18083）。
- CI 有 4 条工作流：单元测试与门禁、合规守卫、夜间冒烟、安全审计（依赖漏洞 + 密钥扫描 + SAST）。

```mermaid
flowchart LR
    subgraph HOST["开发机 / 单实例主机"]
        subgraph DEV["开发态进程"]
            BE["FastAPI :8100"]
            F1["user-web :5273"]
            F2["agent-web :5274"]
            F3["reviewer-web :5275"]
            F4["admin-web :5276"]
        end
        subgraph DOCKER["Docker Compose"]
            MY[("MySQL :13307")]
            RD[("Redis :16380")]
            MO[("MongoDB :17018")]
        end
    end
    F1 & F2 & F3 & F4 -->|"/api 与 /ws 代理"| BE
    BE --> MY & RD & MO
    BE --> KQ["外部 RAG :18090"]
    BE --> LLM["外部 LLM / Vision API"]
```

### 1.1 容器化全栈形态（已具备）

```mermaid
flowchart LR
    C["浏览器"] --> N1["Nginx user :18080"]
    C --> N2["Nginx agent :18081"]
    C --> N3["Nginx reviewer :18082"]
    C --> N4["Nginx admin :18083"]
    N1 & N2 & N3 & N4 -->|"/api /ws /uploads /health"| API["FastAPI :8100（非 root 镜像）"]
    API --> DB[("MySQL / Redis / MongoDB")]
    API --> EXT["外部 LLM / RAG"]
```

| 组件 | 镜像 | 宿主端口 | 关键设计 |
| --- | --- | --- | --- |
| `backend` | `python:3.12-slim` + uv | `8100:8100` | 以 uid 10001 的 `salebot` 用户运行；`CMD python -m app.main`；健康检查 `GET /health`；上传目录挂载为命名卷 |
| `user-web` | `node:20-alpine` 构建 → `nginx:1.27-alpine` | `18080:80` | 构建参数 `CLIENT_APP=user` 注入 `VITE_CLIENT_APP` |
| `agent-web` | 同上，`CLIENT_APP=agent` | `18081:80` | — |
| `reviewer-web` | 同上，`CLIENT_APP=reviewer` | `18082:80` | — |
| `admin-web` | 同上，`CLIENT_APP=admin` | `18083:80` | — |

**Nginx 关键配置**：`client_max_body_size 20m`；`/api/` 关闭 `proxy_buffering` 与 `proxy_cache`（保障 SSE 流式实时性）、读超时 300 秒；`/ws` 开启 Upgrade 并关闭缓冲、收发超时 3600 秒；`/uploads/` 与 `/health` 反代到后端；`/` 回退到 `index.html`（SPA 路由兜底）；`/assets/` 强缓存 7 天、`index.html` 不缓存。

**后端镜像内容**：`uv sync --frozen --no-dev --no-install-project` 安装生产依赖，复制 `app/`、`alembic/`、`alembic.ini`、`security/`、`scripts/`；**不复制** `tests/`、`data/`、`docs/`。生产依赖已包含 `pillow`，不存在精简安装缺 `PIL` 的问题（SB-12 已修复）。

---

## 二、Compose 基础服务

| 服务 | 镜像 | 宿主端口 | 卷 | 关键配置与健康检查 |
| --- | --- | --- | --- | --- |
| `mysql` | `mysql:8.0` | `13307:3306` | `salebot_mysql` | 库 `salebot`、`utf8mb4_unicode_ci`、`TZ=Asia/Shanghai`；root 密码明文硬编码；`mysqladmin ping`（3s×30） |
| `redis` | `redis:7-alpine` | `16380:6379` | `salebot_redis` | `--appendonly yes --maxmemory-policy noeviction`；**无密码**；`redis-cli ping`（3s×30） |
| `mongo` | `mongo:7` | `17018:27017` | `salebot_mongo` | 无认证；`mongosh ping`（5s×30） |

**边界**：默认网络，无资源限制、日志轮转或备份脚本；三个端口映射到 `0.0.0.0`，公网部署需配防火墙。MySQL 容器时区为 `Asia/Shanghai`，但**应用引擎与迁移会话都显式固定 `+00:00`**，因此库内时间基准统一为 UTC，不受容器时区影响。

---

## 三、配置体系与漂移（84 + 52 + 14 项）

### 3.1 加载机制

配置模块通过 `load_dotenv` 读取后端 `.env`：

- `Settings` 冻结数据类 **88 项**：应用与运行环境、业务画像、MySQL / Redis / Mongo、认证与安全、Widget 与渠道、邮件、RAG、LLM、候选与转人工、调度与保留、记忆与人设、商城轮播间隔、遥测与 CORS 等；2026-12-24 新增商城检索后端 `MALL_SEARCH_BACKEND` / `MALL_SEARCH_ES_URL`、支付网关密钥 `MALL_GATEWAY_SECRET`、快递 100 `EXPRESS100_KEY`。
- `ImageSettings` **52 项**：图像识别域的开关、上限、并发、预算、购物提示词键（`IMAGE_PROMPT_EXTRACTOR=image/shopping_analyze_v1`）、缓存与监控参数（全部 `IMAGE_` 前缀；原图像分类相关配置、分类提示词键、聊天自动分析开关与分类缩放边长配置已随分类/审核与死代码清理移除）。
- 兼容命名空间 `config` **14 项**：记忆与向量开关 3、合规 4、视觉 7、记忆承诺去重与衰减 1。
- **绕过配置类直读的环境变量**：`APP_PUBLIC_BASE_URL`、`LANGFUSE_PUBLIC_KEY/SECRET_KEY`、`MEMORY_EMBEDDING_BASE_URL/API_KEY/MODEL/DIM`、`MEMORY_MILVUS_URI`、`PROMPT_CACHE_ENABLED`。
- **免登录回调白名单**：`POST /api/v1/mall/payments/callback`（支付网关异步通知）已加入 CSRF 豁免清单，准入完全依赖 HMAC-SHA256 验签，生产必须配置强 `MALL_GATEWAY_SECRET`。

### 3.2 `.env.example` 与实际运行差异

- `.env.example` 提供开发默认值；本地 `.env` 可覆盖。
- **运行时脱节**：配置中心的 `candidate.auto_approve_*` 与 `service.auto_transfer_enabled` 只用于展示，业务只读 `settings.*`；只有 `assignment.strategy` 真正读库。

### 3.3 密钥与安全风险

- 本地后端环境变量文件的 `LLM_PROVIDERS` 可能直接硬编码明文 API Key（未用 `api_key_env`）。
- Compose 的 MySQL root 密码、Redis/Mongo 无认证均为默认值。
- `FIELD_CRYPTO_KEY` 默认 `dev-only`；`INTERNAL_TOKEN` 默认 `salebot-internal`；`WIDGET_PUBLIC_KEY` 与 `CHANNEL_WEBHOOK_TOKEN` 均为演示值。
- Cookie `secure` 在 `ENV=prod` 时自动置 `True`，但 HTTPS 终结仍需外部网关承担。

---

## 四、前端代理与生产部署

### 4.1 开发态代理

四端构建配置一致（仅端口不同）：`/api` 与 `/ws` → `http://127.0.0.1:8100`（`ws: true`）。**未代理 `/uploads`**：图片 URL 由 `APP_PUBLIC_BASE_URL` 拼成绝对地址，浏览器直接跨端口访问后端。

### 4.2 生产部署要点

1. **静态托管与反代已具备**：前端镜像内置 Nginx，含 SPA fallback、`/api` 与 `/ws` 反代、上传体积限制（20 MB）与静态资源强缓存。
2. **四端串 Cookie 的解法**：容器构建时通过 `ARG CLIENT_APP` 显式注入 `VITE_CLIENT_APP`（`user/agent/reviewer/admin`），不再依赖端口推导；`api-client` 保留端口推导作为开发态兜底。**若自建部署未注入该变量，四端会回退到 `user` 并共用同一会话 Cookie**。
3. **生产依赖完整**：`pillow` 已在生产依赖中；`--no-dev` 安装不会缺 `PIL`。

### 4.3 上线前配置检查流程

```mermaid
flowchart TB
    S["准备部署"] --> E["注入独立强随机密钥与 LLM Key"]
    E --> P["为四端显式设置 VITE_CLIENT_APP"]
    P --> V["执行 Alembic 增量迁移而非依赖 create_all"]
    V --> M["验证 /health/ready 与 /metrics 抓取"]
    M --> H["验证四端 Cookie 隔离与 WSS 连通"]
    H --> W["覆盖 FIELD_CRYPTO_KEY / INTERNAL_TOKEN / 渠道令牌"]
```

---

## 五、常见排障顺序

| 现象 | 优先排查 |
| --- | --- |
| 后端启动即退出 | MySQL 13307 是否可达（`create_all`/`seed_base` 致命）；Mongo 17018 是否可达（索引步骤致命）；`.env` 密码 |
| 登录正常但接口 401/403 | `X-Client-App` 是否与登录端一致；非 GET 是否带 `X-CSRF-Token`；权限点是否包含该操作 |
| 销售/客服对话 500 | 是否未配置 `RAG_BASE_URL` 或 RAG 上游不可达（对话侧已区分未配置与上游故障两种降级） |
| AI 不生成 | `/admin/llm/health`、`salebot_llm_circuit_open`；无 Key 时销售转人工、客服转人工 |
| 客服 2 分钟后离线 | 坐席心跳是否正常（在线 TTL 120 秒）；调度器会回收超时坐席并回池 |
| 管理端 Dashboard WS 断开 | 前端 `VITE_CLIENT_APP` 是否正确注入；后端要求 Origin 在 `CORS_ORIGINS` 内 |
| 图片上传后不显示 | `APP_PUBLIC_BASE_URL` 是否浏览器可访问；`/uploads` 权限；容器化下是否挂载了共享卷 |
| 图像识别报 503 | 视觉模型 Key/URL 是否正确；视觉 provider 是否配置；是否触发降级熔断 |
| 冒烟跑到知识库端点失败 | 外部 RAG 契约桩是否已启动（管理端知识库端点依赖它） |

---

## 六、完整配置键分组

| 分组 | 键名 |
| --- | --- |
| 应用 | `ENV`、`BUSINESS_PROFILE`、`APP_PORT` |
| MySQL | `MYSQL_HOST`、`MYSQL_PORT`、`MYSQL_USER`、`MYSQL_PASSWORD`、`MYSQL_DB` |
| Redis/Mongo | `REDIS_HOST`、`REDIS_PORT`、`MONGO_URI`、`MONGO_DB` |
| 认证安全 | `AUTH_SESSION_TTL_SECONDS`、`MFA_ENFORCED`、`MFA_ENROLLMENT_POLICY`、`AUTH_COOKIE_NAME`、`AUTH_CSRF_COOKIE`、`COOKIE_SECURE`、`FIELD_CRYPTO_KEY`、`INTERNAL_TOKEN`、`CORS_ORIGINS` |
| 渠道与邮件 | `WIDGET_PUBLIC_KEY`、`CHANNEL_WEBHOOK_TOKEN`、`SMTP_HOST/PORT/USER/PASSWORD/FROM`、`UPLOAD_URL_TTL_SECONDS` |
| RAG | `RAG_PROVIDER`、`RAG_BASE_URL`、`RAG_API_KEY`、`RAG_SEARCH_PATH`、`RAG_UPLOAD_PATH`、`RAG_FILES_PATH`、`RAG_HEALTH_PATH`、`RAG_TIMEOUT_SECONDS`、`RAG_CONNECT_TIMEOUT_SECONDS`、`RAG_UPLOAD_TIMEOUT_SECONDS`、`RAG_MAX_RETRIES`、`RAG_MAX_CONCURRENCY` |
| LLM | `LLM_API_KEY`、`LLM_BASE_URL`、`LLM_MODEL`、`LLM_PROVIDERS`、`LLM_CONNECT_TIMEOUT_SECONDS`、`LLM_MAX_CONCURRENCY`、`LLM_RPM`、`LLM_RETRIES`、`LLM_CIRCUIT_FAILURE_THRESHOLD`、`LLM_CIRCUIT_COOLDOWN_SECONDS`、`LLM_EMBEDDING_MODEL` |
| 销售/客服/调度 | `AUTO_TRANSFER_ENABLED`、`CANDIDATE_AUTO_APPROVE_ENABLED`、`CANDIDATE_AUTO_APPROVE_QA_SAMPLE_RATE`、`CANDIDATE_AUTO_APPROVE_DAILY_LIMIT`、`CANDIDATE_TTL_SECONDS`、`CANDIDATE_LEASE_SECONDS`、`CANDIDATE_DELIVERY_MAX_ATTEMPTS`、`HANDOFF_TIMEOUT_SECONDS`、`HANDOFF_AUTO_SUPPRESS_SECONDS`、`HANDOFF_CONFIRM_ACCEPT_ENABLED`、`AGENT_ACCEPT_TIMEOUT_SECONDS`、`AGENT_DECLINE_COOLDOWN_SECONDS`、`CAPACITY_ENFORCE`、`OFFLINE_MESSAGE_TTL_SECONDS`、`SCHEDULER_ENABLED`、`SCHEDULER_INTERVAL_SECONDS`、`RBAC_CACHE_TTL_SECONDS`、`RETENTION_ENABLED`、`GENERATION_GUARD_PENDING_TTL`、`GENERATION_GUARD_RESULT_TTL` |
| 记忆与人设 | `MEMORY_LEGACY_WRITE`、`MEMORY_CONTEXT_TIMEOUT_SECONDS`、`RAG_FAILURE_HANDOFF_THRESHOLD`、`PROMPT_ISOLATION_ENABLED`、`INJECTION_TAG_ENABLED`、`PERSONA_SPEECH_LEARNING_ENABLED`、`PERSONA_SPEECH_MIN_ANSWER_LENGTH`、`PERSONA_SPEECH_INJECT_COUNT`、`PERSONA_SPEECH_MAX_PER_BUCKET` |
| 遥测 | `TELEMETRY_RATE_LIMIT_PER_MIN` |
| 商城 | `MALL_BANNER_INTERVAL_SECONDS`（首页轮播切换间隔，默认 5 秒） |
| 图像识别域（52 项） | `IMAGE_ENABLED`、`IMAGE_PERSISTENCE_ENABLED`、`IMAGE_MAX_FILE_SIZE_MB`、`IMAGE_MAX_DOWNLOAD_SIZE_MB`、`IMAGE_MAX_IMAGES_PER_REQUEST`、`IMAGE_MAX_TOTAL_UPLOAD_MB`、`IMAGE_URL_MAX_REDIRECTS`、`IMAGE_URL_ALLOWED_PORTS`、`IMAGE_MAX_BASE64_CHARS`、`IMAGE_DAILY_QUOTA_PER_ACCOUNT`、准入/工作流/下载/PDF 舱壁并发与超时、URL 连接/读取/总超时与重试、`IMAGE_REQUEST_DEADLINE_SEC`、`IMAGE_SKIP_EXTRACT_BUDGET_SEC`、`IMAGE_GRAPH_TIMEOUT_SEC`、`IMAGE_EXTRACT_CALL_TIMEOUT_SEC`、`IMAGE_CALL_MIN_BUDGET_SEC`、`IMAGE_SHUTDOWN_DRAIN_SEC`、提取重试/温度/token 上限与下限、`IMAGE_FAIL_COOLDOWN_SEC`、`IMAGE_PROMPT_EXTRACTOR`、`IMAGE_CACHE_TTL_SEC`、`IMAGE_CACHE_KEY_PREFIX`、`IMAGE_FAIL_KEY_PREFIX`、一致性重试、日志保留、监控缓冲与探针、模拟开关 |
| 兼容命名空间 | `MEMORY_COMMITMENT_DEDUP_THRESHOLD`、`MEMORY_DECAY_HALF_LIFE_DAYS`、`EVENT_MEMORY_VECTOR_ENABLED`、`COMPLIANCE_*`（4）、`VISION_*`（7） |
| 直读环境变量 | `APP_PUBLIC_BASE_URL`、`LANGFUSE_PUBLIC_KEY`、`LANGFUSE_SECRET_KEY`、`MEMORY_EMBEDDING_BASE_URL`、`MEMORY_EMBEDDING_API_KEY`、`MEMORY_EMBEDDING_MODEL`、`MEMORY_EMBEDDING_DIM`、`MEMORY_MILVUS_URI`、`PROMPT_CACHE_ENABLED` |

---

## 七、启动依赖与失败矩阵

| 启动步骤 | 依赖 | 失败表现 | 是否致命 |
| --- | --- | --- | --- |
| MySQL 建表 | MySQL | 连接拒绝/权限错误 | 是 |
| 销售 Mongo 索引 | MongoDB | 选择超时/权限错误 | 是 |
| 记忆索引 | MongoDB | 同上 | 是 |
| 话术样本与保留索引 | MongoDB | 同上 | 是 |
| 种子数据 | MySQL | 唯一键冲突/连接失败 | 是 |
| 图像域自检 | 视觉 provider | 内部降级，能力置不可用 | 否 |
| 调度器启动 | 无 | 仅创建任务，不阻塞 | 否 |
| Redis 首次使用 | Redis | 登录/会话时报错 | 否（启动时） |

---

## 八、维护触发

- 新增环境变量、Compose 服务、Nginx 路由或 CI 工作流。
- 更新 `.env.example`、修复生产端识别逻辑或补充资源限制与日志轮转。
- 变更镜像构建参数（尤其是 `CLIENT_APP`）时，同步本篇 §一.1 与根 `README.md` 的部署说明。
