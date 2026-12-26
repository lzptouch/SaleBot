# 前端四端与实时交互面试 50 题

> **覆盖范围**：npm workspaces 四端架构、路由与状态管理、共享包契约、WS 客户端、流式渲染、图片上传、遥测、构建与生产部署缺口。
> **回答口径**：以 2026-12-19 当前代码为准。正常链路与已知缺陷分开描述，不使用源码路径与行号。

---

## 0. 速查卡片

| 端 | 端口 | 业务路由数 | 实时性 |
|---|---|---:|---|
| `user-web` | 5273 | 6 | 完整接入 `SaleBotSocket` |
| `agent-web` | 5274 | 5 | 纯 REST，无 WS/心跳 |
| `reviewer-web` | 5275 | 6 | 纯 REST |
| `admin-web` | 5276 | 21 | 仅 Dashboard 原生 WS（有缺陷） |

```mermaid
flowchart LR
    subgraph WS["npm workspaces"]
        U["user-web"] --> P["packages/*"]
        A["agent-web"] --> P
        R["reviewer-web"] --> P
        D["admin-web"] --> P
    end
    P --> B["FastAPI :8100"]
```

---

## 一、四端架构与路由（Q1–Q12）

### Q1. 前端整体技术栈是什么？
React 18.3 + TypeScript 5.9 + Vite 5.4 + React Router 6.30，npm workspaces 管理四端应用和五个共享包。

### Q2. 前端用了哪些状态管理和 UI 库？
没有使用 Redux/Zustand 等状态库，也没有用 Ant Design；状态靠 React Context + 自定义 Hook，UI 使用自研 `@salebot/ui` 组件和原生 CSS。

### Q3. 为什么采用 npm workspaces 单仓多包？
四端共享同一套 API 客户端、登录鉴权、WS 客户端、UI 组件和 TS 类型，单仓修改可一次性同步，避免多仓库复制。

### Q4. 用户端有哪些业务路由？
`/`（首页）、`/mall`（商城 7 页，含 `/mall/coupons`）、`/messages`（三类会话双栏消息中心，兼容重定向 `/sales`、`/service`）、`/tickets`（工单）、`/help`（帮助中心）、`/profile`（资料），另有 `/login` 和 `/mfa`。图像分析已整合进会话发图，用户端不再设独立 `/images` 页；全局实时状态由 `UserRealtimeProvider` 单连接提供。

### Q5. 客服端有哪些页面？
`/inbox`（收件箱，含待接入/进行中/历史）、`/queue`（排队与在线负载）、`/tickets`、`/performance`、`/profile`。

### Q6. 审核员端有哪些页面？
`/queue`（待审列表）、`/queue/:id`（候选详情与改稿）、`/auto`（自动通过抽检）、`/history`、`/stats`、`/profile`。

### Q7. 管理端有多少业务页面？
21 个，涵盖总览、账号、角色、双域会话、候选、工单、分配、记忆、CSAT、公告、知识库、评测、合规、审计、隐私、配置、监控、报表、工具、运行态和资料。

### Q8. 前端如何做角色路由守卫？
`@salebot/auth` 的 `RequireRole` 挂载时调用 `GET /auth/me` 恢复会话，校验角色列表；角色不符显示提示卡片，`restricted=true` 强制跳转 `/mfa`。

### Q9. 401 未授权如何全局处理？
`api-client` 收到 401 时派发 `window` 事件 `salebot:unauthorized`，`AuthProvider` 监听后清空内存态并跳转登录页。

### Q10. 前端使用 localStorage 存 Token 吗？
不使用。认证凭据全部在 HttpOnly Cookie 中，业务代码未使用 localStorage 或 sessionStorage 存 Token。

### Q11. 同端多标签页登录状态会实时同步吗？
没有使用 `BroadcastChannel` 或 `storage` 事件同步；后登录覆盖 Cookie，旧标签页需等接口返回 401 才发现掉线。

### Q12. 四端 TypeScript 配置完全一致吗？
不完全一致。用户端和客服端开启了 `noUnusedLocals/Parameters`（ES2020），审核端和管理端使用 ES2022 且未开启未使用变量检查。

---

## 二、共享包与 API 契约（Q13–Q25）

### Q13. `api-client` 如何拼接请求 URL？
如果路径不以 `/api/`、`/health`、`/internal` 开头，自动补上 `/api/v1` 前缀。

### Q14. `getClientApp()` 如何判断当前属于哪一端？
优先读构建期环境变量 `VITE_CLIENT_APP`，否则按浏览器端口号映射（5273→user、5274→agent、5275→reviewer、5276→admin），缺省回退 `user`。

### Q15. 非 GET 请求如何携带 CSRF Token？
从 `document.cookie` 读取 `salebot_csrf_${app}`（回退 `salebot_csrf`），写入 `X-CSRF-Token` 请求头。

### Q16. `api-client` 如何处理后端响应信封？
自动解包 `{code: 1, message, data}` 返回 `data`；非 2xx 抛出包含 `status, code, message, data` 的 `ApiError`。

### Q17. `useResource` 和 `useAction` 分别解决什么问题？
`useResource` 封装数据加载、loading/error 状态与手动 `reload`；`useAction` 封装增删改等操作提交与错误提示，减少页面样板代码。

### Q18. `@salebot/ui` 提供哪些组件？
`Button, Input, Textarea, Card, Badge, Spinner, Empty, Field, Modal, AppShell, DataTable, InlineForm` 等受控组件。

### Q19. 自研表格组件有什么 React 渲染隐患？
`DataTable` 使用数组下标作为 `key`，当列表动态增删或排序时可能导致组件内部状态错位。

### Q20. 共享类型包 `@salebot/types` 定义了哪些模型？
`Role, Message, Candidate, ServiceSession, HandoffTask, Ticket, Product` 等；部分字段（如 `citations/cards/compliance`）仍使用 `any`。

### Q21. Vite 开发代理配置了哪些规则？
四端一致：`/api` 代理到 `http://localhost:8100`，`/ws` 开启 `ws: true` 代理到 8100。

### Q22. `/uploads` 图片为什么没走 Vite 代理？
后端返回带 `APP_PUBLIC_BASE_URL` 的绝对 URL（如 `http://127.0.0.1:8100/uploads/...`），浏览器直接请求后端静态目录。

### Q23. 四端生产构建命令是什么？
根目录执行 `npm run build`，等价于先跑架构边界门禁，再各端 `tsc --noEmit` 类型检查与 `vite build`；2026-12-19 实测四端全部通过，边界门禁检查 129 个文件、0 违规。

### Q24. 前端遥测上报哪些数据？
监听全局 `error`、`unhandledrejection` 和 `PerformanceObserver`（FCP/LCP），上报到公开的 `/observability/client-errors` 与 `/web-vitals`。

### Q25. 为什么管理端报表导出要新开窗口？
`/admin/reports/export` 返回 CSV 文件流，通过 `window.open` 携带 Cookie 直接触发浏览器下载；E2E 目前只断言了提示文字。

---

## 三、WebSocket 与流式交互（Q26–Q38）

### Q26. `SaleBotSocket` 提供哪些能力？
封装 `/ws?app={app}` 连接、按事件名订阅（支持 `*` 通配）、`send` 发送和 `close` 主动关闭。

### Q27. WS 断线重连策略是什么？
非主动关闭时按 `min(30000, 1000 * 2^attempts)` 指数退避重连，连接成功后重置计数；无最大重试次数和随机抖动。

### Q28. 前端 WS 客户端有离线发送队列吗？
没有。socket 非 `OPEN` 状态时调用 `send` 直接返回 `false`，由页面提示或降级走 REST。

### Q29. 用户端客服对话如何渲染流式打字效果？
发送 `message.send(domain="service")` 后，监听 `typing` 显示正在输入，逐条接收 `message.delta` 追加到当前气泡，最后以 `message.final` 替换为完整消息和引用卡片。

### Q30. 销售对话在 WS 上监听哪些事件？
`message.final`、`message.delta`、`typing`、`message.recalled`、`phase.changed`、`candidate.pending`、`agent.assigned`、`handoff.updated`、`session.closed`、`error`。

### Q31. 销售发送图片后如何进入对话流？
先调用 REST 图片上传接口，后端完成视觉理解并写入带 `ocr_text` 的消息，图执行完成后将图片上下文注入销售回答。

### Q32. 客服端为什么必须手动刷新才能看到新任务？
因为 `agent-web` 虽然声明了 `@salebot/ws-client` 依赖，但源码中没有任何 `SaleBotSocket` 调用，也未订阅后端推送的 `agent.assigned`（SB-01）。

### Q33. 客服端不调用哪个接口会导致被强制下线？
`POST /api/v1/agent/heartbeat`。后端在线租约只有 120 秒，前端不上报心跳就会被调度器判定离线（SB-01）。

### Q34. 管理端 Dashboard 的 WebSocket 为什么连不上？
页面用原生 `new WebSocket(.../ws)` 时漏传了 `?app=admin`，后端默认找 `salebot_sid` 而找不到管理员 Cookie，握手被 4001 关闭（SB-13）。

### Q35. 前端 WS 重连后会自动补齐断线期间的消息吗？
不会。`SaleBotSocket` 重连后未发送 `message.resume`，只能依赖用户手动刷新或重新进入页面拉取历史。

### Q36. WS 事件 ID 有什么小概率冲突？
前端生成事件 ID 使用 `evt_${Date.now()}`，同一毫秒内发送多条消息可能产生相同 ID。

### Q37. 用户端注册了 WS 错误监听，测试会因此失败吗？
不会。E2E 中虽然监听了 WS 帧和 `pageerror`，但只做了 `console.log`，没有断言失败，可能掩盖前端运行时异常。

### Q38. 如何改进管理端的实时大屏？
复用 `SaleBotSocket` 并传入 `app="admin"`，按事件类型触发对应数据源的 `reload`，而不是只显示最后一条事件类型字符串。

---

## 四、部署缺口与优化（Q39–Q50）

### Q39. 当前仓库有生产可用的前端部署配置吗？
没有。缺少 Nginx/Caddy 配置和 Dockerfile，无法直接提供 SPA fallback、API/WS 反代与 HTTPS。

### Q40. 生产环境四端共用 80/443 端口有什么风险？
若构建时未注入 `VITE_CLIENT_APP`，`getClientApp()` 无法通过端口识别端身份，四端都会回退为 `user`，共用 `salebot_sid_user` 导致串端（SB-12）。

### Q41. 子域名部署和路径部署对 Cookie 有什么影响？
Cookie 按域名隔离；若用同一域名的不同路径区分四端，仅靠不同 Cookie 名也不够，还需结合路径或 `VITE_CLIENT_APP` 与网关路由规划。

### Q42. 图片上传为什么要在前端做类型和大小预检？
可以在请求发出前拦截不支持的格式和超过 10MB 的文件，减少无效网络传输；但后端仍必须做权威校验。

### Q43. 前端如何防止重复提交销售消息？
为每次发送生成 `request_message_id` 传给后端，后端依靠数据库唯一约束幂等去重。

### Q44. 客服上传 10MB 图片时后端有什么性能问题？
后端先全量读入内存再校验大小，前端预检和网关 `client_max_body_size` 限制都很重要。

### Q45. 四端构建产物体积如何？
单端转换 41~49 个模块，构建耗时约 0.5s，属于轻量级 SPA；后续若引入复杂图表库需关注分包。

### Q46. 为什么审核员端没有实时新候选提醒？
审核员端未接入 WS，后端虽然广播了 `review.new` 和 `candidate.expired`，前端只能手动刷新列表。

### Q47. 前端表单和弹窗如何实现？
使用自研 `Field`、`Modal` 与 `InlineForm` 受控组件，配合 CSS 类名实现统一交互。

### Q48. 如果要给客服端补实时能力，需要改哪些点？
接入 `SaleBotSocket` 订阅 `agent.assigned / handoff.updated / message.final`；增加 30s 周期心跳；重连后刷新收件箱和当前会话消息。

### Q49. 如何提升四端契约安全性？
从 FastAPI OpenAPI 自动生成 TypeScript 类型或客户端，消除手工维护 `@salebot/types` 的字段漂移。

### Q50. 前端当前最值得优先修复的三件事是什么？
① 客服端接入 WS 与心跳（SB-01）；② 修复管理端 Dashboard WS 参数（SB-13）；③ 显式注入 `VITE_CLIENT_APP` 并补齐 Nginx/Docker 生产部署配置（SB-12）。
