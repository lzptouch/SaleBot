# WebSocket 实时通信与多端 Cookie 隔离

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：WS 握手、信封、重连与 Cookie 隔离
> - 状态：**✅ 已实现**
> - 实现证据：`/ws`、`ws-ticket`、`set_auth_cookies`
> - 关键缺口 / 偏差：双心跳、重连补拉与四端 Cookie 隔离已修复（F-01/F-06）
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解浏览器实时通信的通用机制，以及 SaleBot 单通道多角色与多端登录的设计。

---

## 一、通用原理

### 1.1 为什么浏览器原生 WebSocket 鉴权麻烦

浏览器 `new WebSocket(url)` 不支持自定义请求头（如 `Authorization`）。常见方案：
1. **HttpOnly Cookie**：握手时自动携带同域 Cookie，配合查询参数区分应用端。
2. **一次性短期票据**：先通过带鉴权的 REST 接口换取 60s 有效、一次性消费的 ticket，再放入 WS URL，避免长期 Token 泄露到日志。

### 1.2 可靠实时消息的三要素

- **统一信封**：版本号、事件 ID、类型、业务域、时间戳与数据体。
- **心跳保活**：应用层 ping/pong 检测半开连接与代理空闲超时。
- **重连与补拉**：指数退避重连，重连后通过游标或 `resume` 接口补齐离线消息。

```mermaid
sequenceDiagram
    autonumber
    participant C as 客户端
    participant R as REST 鉴权接口
    participant W as WS 网关

    C->>R: POST /auth/ws-ticket（携带 Cookie）
    R-->>C: 60s 一次性 ticket
    C->>W: 握手 /ws?app=user&ticket=...
    W->>R: 校验并销毁 ticket
    W-->>C: ready + 离线消息补投
    loop 保活
        C->>W: ping
        W-->>C: pong
    end
```

---

## 二、SaleBot 四端 Cookie 隔离机制

Cookie 按域名隔离而不区分端口。为了让 `localhost` 下四个前端同时登录互不覆盖，后端按 `X-Client-App`（REST）或 `?app=`（WS）读写不同的 Cookie 名：

| 端 | 默认端口 | 会话 Cookie | CSRF Cookie |
| --- | --- | --- | --- |
| 用户端 | 5273 | `salebot_sid_user` | `salebot_csrf_user` |
| 客服端 | 5274 | `salebot_sid_agent` | `salebot_csrf_agent` |
| 审核员端 | 5275 | `salebot_sid_reviewer` | `salebot_csrf_reviewer` |
| 管理端 | 5276 | `salebot_sid_admin` | `salebot_csrf_admin` |

```mermaid
flowchart TB
    subgraph BR["同一浏览器"]
        T1["标签页 :5273 用户端"]
        T2["标签页 :5276 管理端"]
    end
    T1 -->|X-Client-App: user| B["FastAPI 认证依赖"]
    T2 -->|X-Client-App: admin| B
    B --> C1["读取 salebot_sid_user"]
    B --> C2["读取 salebot_sid_admin"]
    C1 --> R1[("Redis auth:sid:...")]
    C2 --> R2[("Redis auth:sid:...")]
```

---

## 三、前端共享 WS 客户端与分步流程

`@salebot/ws-client` 提供 `SaleBotSocket`：
1. 根据 `window.location.host` 自动选择 `ws://` 或 `wss://`。
2. 支持按事件名订阅（含 `*` 通配）。
3. 非主动关闭时按 `min(30s, 1s * 2^attempts)` 指数退避重连。
4. 客服域发送 `message.send` 后，依次接收 `typing → message.delta* → ack → message.final`。

```mermaid
flowchart LR
    S["SaleBotSocket.connect"] --> O["建立 /ws 连接"]
    O -->|onopen| R["重置重试计数"]
    O -->|onclose| B{"是否主动 close？"}
    B -->|否| E["指数退避（上限 30s）"]
    E --> S
    B -->|是| X([结束])
    R --> M["分发 message.delta / final 等事件"]
```

---

## 本项目代码级步骤

1. `/ws` 握手先按 `app` 取 Cookie 名，读 `auth:sid:{sid}`；`restricted=true` 直接拒绝。
2. 没有 Cookie 时读 `ticket`，命中 `auth:ws-ticket:{ticket}` 后读取即删，再查账号状态。
3. 鉴权失败关闭 4001；成功注册连接、发 `ready`，并 `replay_for_account()` 补投离线消息。
4. 入站帧统一取 `type / domain / data / ref`；`ping` 回 `pong`，`subscribe` 只回执不建过滤表。
5. `message.send(sales)` 回 `ack`，非 `delivered/approved` 再发 `candidate.pending`；`message.send(service)` 先 `typing`，流式发 `message.delta`，`succeeded` 才发 `message.final`。
6. 业务调用包在 `safe_call`：断连异常直接抛，其他异常回 `error(code, message)` 并继续循环。
7. 四端 Cookie 分别为 `salebot_sid_user/agent/reviewer/admin`，CSRF 同前缀；同端多标签后登录覆盖先登录。

---

## 四、已知边界

1. **前端 WS 能力已补齐**：`SaleBotSocket` 现在每 25 秒发送 `ping` 并带 60 秒 `pong` 看门狗，重连采用指数退避（上限 30 秒 + 抖动），非流式事件按 ID 去重（500 条缓存），收到 4001 关闭码即停止重连并派发未授权事件；用户端、客服端与管理端均已接入（审核端无实时通道需求）。客服端另有 20 秒 HTTP 心跳作为双保险。
2. **管理端 Dashboard 必现失败**：原生 `new WebSocket` 漏传 `?app=admin`，默认读取 `salebot_sid` 被 4001 关闭（SB-13）。
3. **事件信封偶发不一致**：管理员手动改派产生的 `agent.assigned` 缺少 `v/id/ts` 字段。
4. **生产端口推导失效**：若四端部署在非 5273~5276 端口且未设 `VITE_CLIENT_APP`，会全部回退到 `user` Cookie（SB-12）。

---

## 五、检查清单

- [ ] 敏感操作是否避免了在 URL 中长期暴露 Token？
- [ ] 前端是否实现了心跳与断线消息补拉？
- [ ] 同账号新连接顶掉旧连接时是否有明确提示？
- [ ] 多端部署时是否显式注入了 `VITE_CLIENT_APP`？
