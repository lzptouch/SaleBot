# 前端四端架构与共享包设计

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：四端路由、共享包与构建代理
> - 状态：**✅ 已实现**
> - 实现证据：四端 `App.tsx`、5 个 workspaces 包
> - 关键缺口 / 偏差：本地草稿与倒计时接单已落地（G-05/G-06）；表格 `key` 用下标
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解多角色前端单仓多包架构的取舍，以及 SaleBot 四端与共享包的实现。

---

## 一、通用原理

### 1.1 单仓多包（Monorepo Workspaces）

当多个前端角色共用同一套设计规范、API 契约和登录逻辑时，使用 npm workspaces 将应用放在 `apps/`、共享能力放在 `packages/`，可以一次修改全局生效，避免多仓库复制粘贴。

### 1.2 轻量状态 vs 全局状态库

- **轻量状态**：React Context（认证态）+ 自定义 Hook（数据拉取 `useResource`、操作 `useAction`），适合 CRUD 与页面级交互为主的系统。
- **全局状态库（Redux/Zustand）**：适合复杂跨页面状态、撤销重做或高频实时数据流。

```mermaid
flowchart TB
    subgraph APPS["apps/"]
        A1["user-web"]
        A2["agent-web"]
        A3["reviewer-web"]
        A4["admin-web"]
    end
    subgraph PKGS["packages/"]
        P1["api-client：信封/CSRF/401/遥测"]
        P2["auth：AuthProvider/RequireRole/Login/MFA"]
        P3["ws-client：重连与事件订阅"]
        P4["ui：受控组件与布局"]
        P5["types：共享 TS 契约"]
    end
    APPS --> PKGS
    P2 --> P1
```

---

## 二、SaleBot 四端职责与分步请求流

| 端 | 角色 | 核心页面 | 实时性现状 |
| --- | --- | --- | --- |
| `user-web` | 客户 | 首页、商城 7 页（含领券中心）、消息中心（三类会话双栏）、工单、帮助、资料（兼容保留 `/sales`、`/service`） | `UserRealtimeProvider` 维护全局唯一 `SaleBotSocket`，支持流式 delta、未读角标与实时 Toast |
| `agent-web` | 客服 | 收件箱、排队、工单、绩效、资料 | 双心跳 + WS 实时刷新与断线补拉 |
| `reviewer-web` | 审核员 | 待审队列、候选详情、自动通过、历史、统计、资料 | 纯 REST |
| `admin-web` | 管理员 | 28 个运营/监控/配置/合规页面（含商城 4 页、图像治理 3 页） | 共享 `SaleBotSocket` |

### 2.1 一次 API 请求的完整链路

1. `api-client.request` 自动为非 `/api` 路径补齐 `/api/v1` 前缀。
2. 注入 `X-Client-App` 标识端身份；非 GET 请求从 Cookie 读取 CSRF 写入 `X-CSRF-Token`。
3. 携带 `credentials: "include"` 发送请求。
4. 自动解包 `{code: 1, data}`；非 2xx 抛 `ApiError`；401 时派发全局 `salebot:unauthorized` 事件清空登录态。

```mermaid
sequenceDiagram
    autonumber
    participant P as 业务页面
    participant H as useResource / useAction
    participant A as @salebot/api-client
    participant B as FastAPI 后端

    P->>H: 调用资源或操作
    H->>A: api.get / post
    A->>A: 补 /api/v1 + X-Client-App + CSRF
    A->>B: HTTP 请求（携带 Cookie）
    alt 返回 401
        B-->>A: AUTH_REQUIRED
        A->>P: 派发 salebot:unauthorized 跳转登录
    else 正常返回
        B-->>A: {code: 1, data}
        A-->>H: 解包 data
        H-->>P: 更新视图
    end
```

```mermaid
flowchart LR
    B["vite build"] --> D1["user-web/dist"]
    B --> D2["agent-web/dist"]
    B --> D3["reviewer-web/dist"]
    B --> D4["admin-web/dist"]
    D1 & D2 & D3 & D4 --> N["生产静态服务器 + 反向代理（当前缺失）"]
```

---

## 本项目代码级步骤

1. 根 `package.json` 用 workspaces 管理 `apps/*` 与 `packages/*`；四端各自 `vite --port 5273~5276`。
2. 四端 `App.tsx` 都先渲染 `/login`、`/mfa`，再用 `RequireRole` 包住业务路由；角色不符显示提示卡片。
3. `api-client.request()` 为非 `/api` 路径补 `/api/v1`，注入 `X-Client-App` 与 CSRF，401 时派发 `salebot:unauthorized`。
4. 用户端用 `SaleBotSocket` 连接 `/ws?app=user`，订阅 `typing / message.delta / message.final / handoff.updated` 等事件。
5. 客服端只发 REST，未使用已声明的 ws-client，也未定时调用 `/heartbeat`，因此 120 秒后被后端回收（SB-01）。
6. 管理端 Dashboard 用原生 `new WebSocket` 且漏传 `?app=admin`，握手必被 4001 关闭（SB-13）。
7. 生产构建只产出四份 `dist/`，没有 Nginx/Dockerfile；`getClientApp()` 依赖端口推导，非 5273~5276 部署会串 Cookie（SB-12）。

---

## 三、设计取舍

| 决策 | 理由 | 边界 |
| --- | --- | --- |
| 自研 UI 组件库而非 Ant Design | 包体积小、样式可控、构建快 | 复杂表格/表单能力需自行实现 |
| 无全局状态库 | 降低学习与维护成本 | 跨页面实时同步依赖手动刷新 |
| Cookie 按端命名隔离 | 支持同一浏览器同时登录四端 | 生产环境需显式配置 `VITE_CLIENT_APP` |

---

## 四、本地持久化边界与已知边界（G-05 / G-06）

- **本地草稿（G-06）**：用户端销售与客服输入框通过 `lib/draft.ts` 写入 IndexedDB（库 `salebot-draft`、表 `drafts`），按 `sales:{thread_id}` / `service:{session_id}` 隔离，300ms 防抖写入，发送成功后清除；IndexedDB 不可用时降级为内存态。凭据仍只走 HttpOnly Cookie，不落 `localStorage`。
- **倒计时接单弹窗（G-05）**：客服端 `AssignmentDialog` 监听 `salebot:agent-event` 中的 `agent.assigned`（`mode="confirm_accept"`），展示客户意图、风险与倒计时；点击接单调用 `/agent/tasks/{id}/accept`，超时自动调用 `/decline`，后端 scheduler 仍保留周期兜底。
- **已知边界**：表格组件使用数组下标作为 React `key`，动态排序时可能出现状态错位；部分类型定义使用 `any`。

---

## 五、检查清单

- [ ] 四端是否通过 `RequireRole` 正确限制了角色访问？
- [ ] 构建产物是否配置了正确的缓存与 SPA fallback？
- [ ] 客服端双心跳、倒计时弹窗与用户端本地草稿是否正常工作？
- [ ] 共享类型是否与后端 OpenAPI 保持同步？
