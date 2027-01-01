# 🛒 SaleBot

销售与客服一体化系统 —— 统一 FastAPI 后端、四个 Web 前端（用户 / 客服 / 审核员 / 管理员）与独立的 C 端用户手机 App（React Native + Expo）。
手机 App 已覆盖 R1 服务体验、v1.0 商城交易与账号合规、v1.1 会员增长与内容运营；外部支付按当前目标使用虚拟渠道。

## ✨ 功能说明

| 模块 | 能力 |
| --- | --- |
| 📞 **客服域** | 流式问答（外部 RAG 引用、商品 / 订单卡片）、转人工排队与加权分配、坐席 Copilot 智能建议（可插入编辑、引用来源、幂等生成）、Web Widget 与邮件渠道（pre-chat 访客资料收集）、质检评分卡与效率指标（FCR / 首响 / CSAT / 按坐席）、问题聚类 Top-N、自动摘要填单 |
| 💼 **销售域** | LangGraph 话术编排、六阶段状态机（外置迁移表热更新）、prompt 版本化与用量落库（16 个版本化 prompt）、规则 + LLM 双层合规审查、人工审核全流程（认领 / 改稿 / 驳回 / 投递）、对话式下单、管道看板与按 prompt 版本切片的转化漏斗 |
| 🛍️ **商城域** | SPU / SKU 与库存防超卖、优惠券（范围/来源/并发限领）/ 积分 / 秒杀（限购/批量上下架）/ 拼团 / 砍价 / 签到 / 积分抽奖、营销奖励配置（注册/下单/邀请）、分销资格/等级/关系链/佣金结算失效与月账单、提现（加密账户/多渠道/失败重试/导出）、订单与售后退款状态机（小额自动审批规则）、沙箱支付与三方对账差异单、营销事件驱动（加购提醒 / 复购唤醒，事务性 outbox + 延迟投递）、经营看板与类目切片 |
| 🖼️ **图像识别** | 购物图片解析（OCR + 结构化字段提取）、解析置信度透传与低置信「待确认」提示、人工标注回流评测采样、解析质量看板（低置信率 / 字段缺失率 / 按场景切片） |
| 🏗️ **平台支撑** | RBAC + CSRF + MFA、评测裁判与批量评测、线上采样 → 复核入集 → 按 prompt 版本回归对比（配对 t 检验）、记忆系统（事件流 + 事实版本链 + 冲突五语义）、审计与 SIEM 推送、隐私导出 / 擦除 |
| ⚙️ **基础设施** | LLM 网关（多 provider 熔断 / 主备 / 限流 / 按模态成本归集）、事务性 outbox + Redis Stream 任务队列、api / worker 进程分离部署、全局限流与优雅停机、分层健康探针、Prometheus 双轨指标 |
| 📱 **用户手机 App** | 移动令牌登录 / 刷新轮换 / 设备解绑、MFA、隐私同意、账号注销与冷静期；首页、消息中心、销售 / 客服流式会话、图片咨询、转人工、CSAT、工单与帮助；商城浏览 / 购物车 / 结算 / 虚拟支付、订单 / 物流 / 售后（含凭证图片）、地址、优惠券、积分、评价；会员 / 签到 / 抽奖 / 拼团 / 砍价 / 分销 / 提现；内容 / 直播 / 自提门店；站外推送（mock / Expo 适配）与深链。真实原生推送凭据、真机到达与商店发布不在当前环境验证范围 |

## 🚀 使用说明

### ① 启动数据库（MySQL / Redis / MongoDB）

```bash
docker compose -f deploy/docker/docker-compose.yml up -d
```

端口：MySQL `13307` · Redis `16380` · MongoDB `17018`

### ② 启动后端

```bash
cd backend
uv sync
cp .env.example .env
.venv/bin/python -m alembic upgrade head # 含手机端 m9~m11 迁移：移动令牌、账号注销、推送设备
.venv/bin/python -m scripts.seed     # 种子数据（演示账号 / 商品 / 知识库文章）
.venv/bin/python -m app.main         # 启动于 :8100，接口文档 /docs
```

> 💡 在 `.env` 中配置 `LLM_PROVIDERS` 与 `RAG_BASE_URL` 可接入真实大模型与外部知识库
> （模板见 `.env.example`）；未配置 RAG 时对话自动降级，不影响其他功能。
>
> 手机端相关环境变量见 [backend/.env.example](backend/.env.example)：`MOBILE_ACCESS_TTL_SECONDS`、`MOBILE_REFRESH_TTL_SECONDS`、`MOBILE_REFRESH_MAX_TTL_SECONDS`、`MOBILE_TOKEN_PEPPER`、`PUSH_PROVIDER`、`EXPO_PUSH_ACCESS_TOKEN`、`EXPO_PUSH_API_URL`、`PUSH_HTTP_TIMEOUT_SECONDS`、`APP_PUBLIC_BASE_URL`、`CORS_ORIGINS`。找回密码的邮箱通道复用 `SMTP_*`；未配置 SMTP 时只记录 `channel_outbox`，非生产环境会显示联调验证码。

### ③ 启动四个前端

```bash
cd frontend
npm install
npm run dev -w @salebot/user-web      # 用户端    http://localhost:5273
npm run dev -w @salebot/agent-web     # 客服端    http://localhost:5274
npm run dev -w @salebot/reviewer-web  # 审核员端  http://localhost:5275
npm run dev -w @salebot/admin-web     # 管理员端  http://localhost:5276
```

> 💡 四端经 Vite 将 `/api` 与 `/ws` 代理到 `8100`
> （可用环境变量 `SALEBOT_API_TARGET` 指向其他后端地址）；
> Cookie 按端隔离，同一浏览器可同时登录四端。

### ④ 启动用户手机 App（R1 + v1.0 + v1.1）

手机端使用 React Native + Expo，因依赖 React 19 而现有 Web 四端锁定 React 18，手机端使用独立依赖树：

```bash
cd frontend/apps/user-mobile
npm ci
EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8100 npm run start
```

Web 预览与打包（需后端 CORS 允许 `http://127.0.0.1:8081`，并把 `APP_PUBLIC_BASE_URL` 设为手机端访问后端的地址）：

```bash
cd frontend/apps/user-mobile
EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8124 npm run web        # 开发预览 :8081
EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8124 npm run build:web  # 导出 dist
```

当前已完成移动令牌登录/会话恢复、首页、消息中心、销售/客服流式会话、图片咨询、转人工、CSAT、工单与帮助、商城浏览/购物车/结算/虚拟支付下单、订单继续支付/取消/确认收货、独立售后进度与退货物流（含售后凭证图片上传）、地址管理、优惠券中心、积分流水、订单评价与图片上传、商品评价列表与有帮助反馈、首次启动隐私同意、短信或邮箱验证码找回/修改密码、退出全部设备、7 天冷静期账号注销、设备注册、通知偏好、Outbox 推送分发、登录回跳深链、会员中心、每日签到、积分抽奖、拼团、砍价、分销与提现、内容/直播与自提门店下单核销。真实厂商推送凭据与国内 Android 原生通道、真实 SMTP/短信供应商凭据、真机后台推送到达、原生安装包与应用商店发布仍未完成；支付按当前目标使用虚拟渠道。详情、接口契约与验证记录见 [手机 App README](frontend/apps/user-mobile/README.md)。

### ⑤ 登录演示

| 端 | 账号 | 密码 |
| --- | --- | --- |
| 用户端 | `user01` / `user02` | `User@123456` |
| 客服端 | `agent01` / `agent02` | `Agent@123456` |
| 审核员端 | `reviewer01` | `Review@123456` |
| 管理员端 | `admin` | `Admin@123456` |

手机 App 使用用户端账号（`user01` / `user02`）；分销演示可自行申请或由管理端配置，自提 / 内容 / 直播 / 会员等演示数据由 `scripts.seed` 以幂等方式创建。

### ⑥ 全栈 Docker 一键部署（可选）

```bash
docker compose -f deploy/docker/docker-compose.app.yml up -d --build
```

四端 Nginx + 后端 api / worker 分离进程（`SALEBOT_ROLE=api|worker`、
`SALEBOT_EXECUTOR=inprocess|stream`），端口 `18080`~`18083`。

> 手机 App 不包含在 Web 四端 Nginx 镜像中；原生包需在具备 Xcode / Android SDK 与 EAS 凭据的环境单独构建，Web 预览可用 `npm run build:web` 导出静态产物后自行托管。

### ⑦ 测试与质量门禁

```bash
# 后端
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest -q

# 前端（Web 四端 + 共享包 + 手机端客户端单测）
cd frontend
npm test
npm run test:mobile
npm run typecheck
npm run build
npm run check:boundaries

# 手机端类型检查与 Web 产物
cd frontend/apps/user-mobile
npm run typecheck
npm run build:web
```

2027-01-01 本机验证口径：后端 Ruff 通过、`pytest` **365 passed**；前端 `vitest` **55 passed / 15 文件**（其中手机端 27 passed / 9 文件）；四端 Web 与手机端类型检查、Web 构建通过；架构边界检查 **295 个文件、0 违规**。Web 端 Playwright 全量基线为 26 spec / 54 例（2027-01-01 全量通过）；手机端本轮以真实后端 + 390×844 手机视口逐项验证分销 / 提现、内容 / 直播、自提下单与核销、售后凭证图片、评价列表、邮箱重置密码。CI 的 `mobile` job 会执行移动端单测、类型检查与 Web 导出，但当前环境未执行 iOS / Android 原生构建与真机推送验证。

## 📁 目录结构

```text
backend/                 FastAPI 应用（app/）、Alembic（alembic/，最新 m11_mobile_push）、脚本与测试
frontend/
├── apps/
│   ├── user-web/        用户端 Web（React 18 + Vite）
│   ├── agent-web/       客服端 Web
│   ├── reviewer-web/    审核员端 Web
│   ├── admin-web/       管理员端 Web
│   └── user-mobile/     用户手机 App（React Native + Expo，独立依赖树）
└── packages/            共享类型、UI、认证、API 与 WS 客户端
deploy/                  Docker Compose、Dockerfile、Nginx 配置
docs/                    本地文档（分析 / 开发 / 测试 / 使用引导 / 手机端计划；按 .gitignore 不随仓库推送）
```

手机端认证、推送与深链契约、独立依赖原因、Web 预览方式和完整验证记录见 [手机 App README](frontend/apps/user-mobile/README.md)；需求分析与开发计划见 [手机端需求分析与开发计划](docs/plan/SaleBot-用户手机端App-需求分析与开发计划.md)。
