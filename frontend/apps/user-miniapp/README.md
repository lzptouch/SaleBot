# SaleBot 用户小程序（M0 + 交易链路增量）

面向 C 端用户的微信小程序，使用 **Taro 4.4 + React 18 + TypeScript**，独立依赖树，与仓库中 React 18 的 Web 四端、React 19 的 React Native 手机端隔离。

## 当前已完成

- 独立 Taro 工程、`weapp` 构建、TypeScript 严格检查、Vitest 单测；
- 微信小程序一键登录页面：调用 `wx.login` 获取 code，由后端换 openid，客户端不接触 `session_key`；
- 未绑定微信时的已有账号绑定流程：输入 SaleBot 账号、密码与已启用的 MFA，再签发移动会话；
- 已绑定且启用 MFA 的账号走独立 MFA 页面；
- 账号密码登录兜底，支持在登录响应要求 MFA 时补输动态码；
- 访问令牌只在本地沙箱存储保存，401 时单飞刷新 access token 并只重试一次；刷新失败清理会话并回到登录；
- 商城首页、消息未读摘要、个人账号与微信绑定状态，均走真实后端接口；
- 商品详情与 SKU 选择、加入购物车、立即购买；
- 购物车勾选/全选/数量调整/移除与合计、选择或新增收货地址；
- 结算页服务端试算、提交订单、调用 `wx.requestPayment`、支付后调用服务端主动查询确认；
- 订单列表、订单详情、继续支付、取消未支付订单、确认收货；
- 售后：从订单发起仅退款/退货退款、售后列表、进度详情、撤销售后、重新申请、填写/修改退货物流、查看退款流水；
- 消息订阅页：按场景获取模板、用户点击后调用 `wx.requestSubscribeMessage`、上报一次性授权结果；
- 账号与安全：查看账号/微信绑定、修改密码、退出全部设备、解绑微信、申请注销、撤销注销及注销阻断项展示；
- 隐私说明：数据收集清单、用户权利、权限说明、微信隐私授权状态检查与 `agreePrivacyAuthorization` 按钮；
- 帮助中心：文章搜索、文章详情；工单：列表、新建、详情、补充评论；
- 会员中心、每日签到、积分明细、优惠券中心（领取/待使用/已使用/已过期）；
- 积分抽奖：奖品池、积分/次数限制提示、抽奖、个人抽奖记录与最近中奖名单；
- 拼团：活动列表、发起拼团、参团、拼团进度/成员状态、邀请分享；我参与的拼团列表；
- 砍价：活动列表、发起砍价、好友帮砍、关闭砍价、底价下单、邀请分享；
- 分销：申请资格、审核状态、绑定上级邀请码、团队/佣金/月账单、邀请分享与提现入口；
- 提现：提现配置、支付密码设置/修改、收款账户、提现申请、提现记录与待审核撤销；
- 会话增强：聊天图片上传、售后客服消息增量渲染、停止生成、CSAT 评价；图片审核通过后才恢复投递；
- 售后增强：凭证图片上传/展示、物流轨迹、商品评价提交与商品评价列表；
- 通知偏好设置：会话、订单、售后、系统安全、营销类别开关；系统与安全通知锁定开启；
- 直播间外链可通过小程序 `web-view` 打开（需业务域名合法配置）；仍保留复制链接降级；
- 收藏：商品详情收藏/取消收藏，我的收藏列表与取消收藏；
- 限时秒杀：场次/商品展示、库存与限购、进行中状态判断、秒杀下单并进入订单支付；
- 消息中心：系统消息/优惠活动分页列表、点击展开并标记已读、全部标为已读；销售/售后入口保留；
- 收货地址：列表与新增默认地址，供拼团、砍价等订单使用；
- 自提交易：结算选择自提门店，免收货地址；订单详情读取并展示自提码、门店与核销状态；
- 发现页：文章资讯/详情、活动专区、直播间列表/详情（外部链接复制）、服务政策、自提门店列表；
- AI 销售顾问与 AI 售后客服基础会话：创建/复用会话、历史消息、HTTP 发送、转人工、阶段提示；
- 通过 `wx.connectSocket` 申请一次性 ticket 建立 WebSocket，收到最终消息/人工接入等事件后刷新消息，断线 3 秒退避重连，并以 4 秒轮询兜底；
- 三个自定义底部入口：商城、消息、我的（M0 先以自定义导航实现，后续再评估原生 tabBar）；
- 隐私同意勾选与说明弹窗，同意前不能发起登录。

后端已配套完成：

- `POST /api/v1/auth/wechat/mini/login`、`bind`、`mfa`、`unbind` 与查询绑定；
- 微信支付 v3 JSAPI 预下单、支付回调验签/解密、主动查询、退款受理与退款异步回调；
- 生产环境禁止沙箱/模拟支付和 mock 微信身份；
- 场景化订阅消息模板配置与客户端模板下发接口；
- 微信内容安全：会话/评价/工单文本同步检查、图片异步检查与回调、审核记录表；聊天图片审核通过后才恢复投递；
- 真实小程序发货信息同步：读取支付流水 `transaction_id`、用户 openid 与物流信息，生产 mock 明确拒绝；
- 真实微信渠道与原有手机 App 移动令牌、订单/支付状态机复用。

## 尚未完成（后续里程碑）

- 销售会话的逐字流式展示/停止生成、普通文件上传；
- 微信隐私 API 的自定义授权弹窗全流程；
- 原生 tabBar、分包、真实包体优化与微信真机验收。

## 启动

要求 Node.js 20+。先启动仓库根目录的后端、MySQL、Redis。后端需在 `.env` 中开启：

```bash
WECHAT_PAY_ENABLED=false
```

开发联调可使用后台 `mnp.mock=true`（仅非生产）完成微信 code 登录；真实微信登录需要在后台的微信配置中填写小程序 AppID/Secret，并关闭 mock。

安装依赖：

```bash
cd frontend/apps/user-miniapp
npm install --legacy-peer-deps
```

开发构建（按微信开发者工具打开项目根目录，`project.config.json` 的 `miniprogramRoot` 指向 `dist`）：

```bash
TARO_APP_API_BASE_URL=http://127.0.0.1:8100 npm run dev:weapp
```

生产构建：

```bash
TARO_APP_API_BASE_URL=https://api.example.com npm run build:weapp
```

生产 API 必须为 HTTPS。微信后台需要配置 `request` 合法域名以及图片/CDN、上传下载域名；当前 `project.config.json` 使用 `touristappid`，发布前替换为真实小程序 AppID。

类型检查与单测：

```bash
npm run typecheck
npm test
```

## 后端真实微信支付配置

`.env.example` 已列出变量。生产环境至少需要：

```bash
WECHAT_PAY_ENABLED=true
WECHAT_PAY_APPID=wx...
WECHAT_PAY_MCHID=...
WECHAT_PAY_SERIAL_NO=商户证书序列号
WECHAT_PAY_PRIVATE_KEY=商户私钥 PEM 或文件路径
WECHAT_PAY_API_V3_KEY=32字节APIv3密钥
WECHAT_PAY_PLATFORM_CERT=微信支付平台证书 PEM 或文件路径
WECHAT_PAY_NOTIFY_URL=https://api.example.com/api/v1/miniapp/wechat/pay/notify
WECHAT_PAY_REFUND_NOTIFY_URL=https://api.example.com/api/v1/miniapp/wechat/refund/notify
```

平台证书由部署方提供并负责轮换；证书序列号必须与回调 `Wechatpay-Serial` 一致。没有微信商户资料时，测试通过带签名的回调夹具和 HTTP 测试替身验证协议，不代表真实商户交易已验收。

内容安全默认关闭，需在后台开启 `mall.features.wechat_content_security` 或 `mnp.content_security_enabled`，并配置小程序 AppID/Secret、消息推送 Token（安全模式还需 EncodingAESKey）。真实发货同步依赖 `transaction_id`、openid、快递编码/单号和后台任务 worker；生产环境禁止 mock。

## 后端接口概览

| 接口 | 说明 |
| --- | --- |
| `POST /api/v1/auth/wechat/mini/login` | code 快捷登录；未绑定返回绑定票据，启用 MFA 返回 MFA 票据 |
| `POST /api/v1/auth/wechat/mini/bind` | 绑定已有账号并签发移动会话，票据一次性消费 |
| `POST /api/v1/auth/wechat/mini/mfa` | 完成快捷登录的 MFA 步骤 |
| `POST /api/v1/auth/wechat/mini/unbind` | 重新验证密码/MFA 后解绑 |
| `GET /api/v1/auth/wechat/mini/binding` | 查看打码后的绑定状态 |
| `GET /api/v1/miniapp/bootstrap` | 启动配置、支付可用性、场景模板 ID |
| `GET /api/v1/miniapp/subscribe/templates` | 登录后获取场景订阅模板 |
| `POST /api/v1/miniapp/orders/{id}/pay` | 当前账号订单发起真实微信 JSAPI 支付 |
| `POST /api/v1/miniapp/orders/{id}/pay/sync` | 客户端支付后主动查询并幂等结算 |
| `POST /api/v1/miniapp/wechat/pay/notify` | 微信支付平台回调 |
| `POST /api/v1/miniapp/wechat/refund/notify` | 微信退款异步结果 |

## 验证口径

- 后端集成测试覆盖：未绑定→绑定→再次登录、MFA 绑定/快捷登录、绑定冲突、解绑、支付预下单幂等、主动查询、支付回调、退款 `PROCESSING` 保持处理中、退款成功回调、生产沙箱/ mock 门禁、按场景渲染订阅消息；
- 微信 HTTP 与回调使用签名夹具/测试替身，未执行真实微信商户交易；
- 小程序端完成 TypeScript、Vitest 与 `weapp` 构建；未使用微信开发者工具/真机执行，不把编译通过当作真机验收。
