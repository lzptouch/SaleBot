# SaleBot 用户手机 App（R1 + v1.0 + v1.1 会员、拼团砍价、分销提现、内容直播与自提）

面向 C 端用户的 React Native + Expo 手机 App。当前已完成 **M1 技术底座、R1 服务体验和 v1.0 商城交易、售后、账户资产、账号生命周期、隐私同意与推送深链主链路**，并已完成 **v1.1 会员中心、每日签到、积分抽奖、拼团、砍价、分销与提现、内容/直播与自提**：

- 独立于浏览器的移动令牌登录、刷新轮换、设备绑定、退出与撤销；
- 已绑定 MFA 的普通用户在登录时必须校验动态码；
- 登录、会话恢复、首页服务概览、个人资料与退出；
- 首次启动隐私与权限同意门禁：同意前不恢复登录会话、不请求业务接口；记录同意版本并在版本变化时重新提示；
- 隐私与权限说明：数据收集范围、系统权限、第三方组件/SDK 清单、数据保留与注销删除边界，以及平台隐私政策；
- 修改登录密码、绑定手机号短信或邮箱验证码找回密码（邮箱通道复用后台 SMTP 配置；未配置 SMTP 时非生产环境显示联调验证码并只记录 channel_outbox，不声称真实发信）；成功后撤销全部设备会话并返回登录页；
- 账号与安全页：再次验证密码（已开启 MFA 时还需动态码）后提交注销、7 天冷静期、撤销/重新申请，以及退出全部设备；
- 注销申请会展示未完成订单、进行中退款/售后、处理中提现、未关闭工单等阻断项，并支持处理后再申请；
- 设备注册与解绑：登录后绑定当前安装的设备标识，退出登录/退出全部设备前解绑，切换账号时同一安装不会继续收到旧账号的推送；
- 通知权限按需请求：只有用户点击「开启系统通知」才调用系统授权；未授权或缺少推送令牌时如实记录设备状态并说明，不伪装已启用；
- Expo Push 令牌获取与原生通知点击监听；Web 预览明确不支持系统通知但仍可登记设备与保存服务端偏好；
- 通知设置：会话消息、订单、退款/售后、系统与安全通知、营销活动五类偏好；系统与安全通知不可关闭，营销默认关闭且可单独开启/关闭；
- 推送事件：订单支付/发货/取消/退款、售后审核/退货签收/退款、离线会话回复、人工接入及站内系统/营销通知；推送只包含通用标题和站内深链，不携带聊天全文、地址或支付明细；
- 推送事务：写入 Outbox 后异步分发，设备+业务键唯一去重，失败通过 Outbox 重试，失效推送令牌自动停用；推送令牌按现有字段加密方案保存；
- 深链：`salebot://` 与站内路由安全解析；未登录访问受保护深链先恢复会话或跳登录并携带 `next`，登录成功后回跳目标页；通知点击支持冷/热启动；
- 消息中心：系统/优惠通知、未读聚合、全部已读与游标分页；
- 销售顾问会话与售后客服会话；售后会话支持流式回答、历史消息、停止生成；
- 相册/拍照选择图片，客户端降采样并转 JPEG 后上传；支持图片消息展示；
- 转人工/取消转人工、结束会话、CSAT 评价、销售回答有帮助/需改进反馈；
- 我的工单、新建工单、补充评论；帮助中心搜索、文章详情与反馈；
- 我的订单列表与详情（商品明细、金额、收货信息、物流单号与订单动态）；
- 商城 Tab：活动 Banner、商品分类、热销推荐、订单与购物车入口；
- 商品搜索、排序、分类筛选和分页；商品详情、规格选择、收藏、加入购物车、立即购买；
- 购物车选择/数量/移除/失效商品清理；结算试算、地址选择与新增、优惠券、积分与支付方式；
- 下单并完成余额/演示渠道/货到付款支付，支付结果与订单详情衔接；
- 订单详情继续支付（仅原生可用渠道）、取消未支付订单、确认收货；物流公司、单号与轨迹展示；
- 按订单商品发起仅退款/退货退款，填写数量、金额与原因，并上传最多 9 张凭证图片；售后记录支持撤销、拒绝/取消/拒绝收货后再次申请，以及批准后填写退货物流；
- 收货地址列表、新增、编辑、删除与设为默认地址；
- 独立退款与售后列表和详情页：状态、处理进度、商家备注、退款流水、凭证图片展示、退货物流填写/修改、撤销与再次申请；
- 优惠券中心：可领取优惠券、领取结果，以及待使用/已使用/已过期分类；
- 积分页面：可用积分、会员等级、距离下一等级积分与积分流水分页；
- 会员中心：当前会员等级、成长值、累计消费、折扣与权益，下一等级进度条和全部会员等级对比，并可进入签到、抽奖和积分流水；
- 每日签到：连续/累计签到天数、7 天奖励规则、当月记录；每日签到后积分与成长值即时更新；
- 积分抽奖：可用积分、奖品池与库存、消耗积分/每日与累计次数限制、抽奖结果提示、个人抽奖记录与最近中奖名单；
- 拼团：活动列表、开团、加入好友的团、订单支付、拼团进度、成员状态、成团/未成团退款状态与邀请链接分享；实物活动自动使用默认收货地址；
- 砍价：活动列表与详情、发起砍价、邀请链接分享、好友帮砍、砍价进度与助力记录、关闭砍价，以及砍到底价后按当前价下单并支付；
- 分销中心：分销资格申请/审核状态、等级与升级条件、邀请码与上级绑定、已结算/待结算佣金、团队人数与订单数、可提现余额；邀请深链登录后自动带入邀请码；
- 分销推广与明细：我的团队（一级/二级/三级）、佣金明细按状态筛选、月账单与账单明细、推广邀请码/邀请链接/分享与可推广商品入口；
- 余额提现：提现配置与支持渠道、6 位数字支付密码设置/修改、加密脱敏的收款账户新增/删除/设为默认、使用已保存或手填账户申请提现、冻结金额展示、提现记录与待审核撤销；
- 分销与提现已在真实后端完成手机视口验证：新账号申请开通、绑定上级、团队与佣金/月账单查询、支付密码设置、提现申请、撤销、管理端审核打款后手机端显示到账；
- 已完成订单商品评价：1-5 星、文字内容、最多 9 张图片上传、评价结果反馈；
- 商品详情展示用户评价列表：评分与评价数、分页加载更多、评价图片、商家回复与「有帮助」反馈；
- 发现与内容：文章资讯列表/详情、活动专区与商品、直播间列表/详情（可打开已配置的外部直播间，不伪造直播流）、服务条款/隐私政策/售后政策、自提门店；商城首页与个人中心均有入口；
- 门店自提：实物商品结算可选「门店自提」并选择门店（不要求收货地址），提交订单时携带自提门店；订单详情展示自提码、门店地址与营业时间、待核销/已核销/已过期状态；
- 共用 Web 后端的用户、销售、客服、工单、商城等业务 API；
- Keychain/Keystore 安全存储；Web 预览环境使用 `localStorage`，仅用于本地联调。

## 当前边界

本阶段**尚未包含**：真实推送凭据与国内 Android 厂商通道的原生插件、真机后台/杀进程到达验证、真实 SMTP 与短信供应商凭据的线上配置、原生安装包与应用商店发布。直播外部真实直播源/微信小店资质、内容与评价审核、商家回复等管理端运营能力仍由现有 Web 管理端承担，不在用户 App 内；这些外部依赖与原生发布项按需求分析文档继续实施。

**支付口径**：当前目标要求使用虚拟支付。App 已具备余额与模拟支付等可验证虚拟渠道，不把真实微信/支付宝商户 SDK 作为本轮交付前置；若未来需要真实收款与结算，需另行配置商户资质、证书和回调域名。

会员中心、签到、抽奖、拼团、砍价、分销、提现、内容/直播与自提依赖后台配置：会员等级、签到规则、奖品池、拼团/砍价活动、分销开关/等级/可推广商品、提现开关/限额、文章/活动/直播间/服务政策/自提门店和功能开关由管理端维护。后端 seed 脚本会以幂等方式创建 7 天签到规则、演示奖品池、基于 SaleBot 标准版虚拟商品的一组拼团/砍价活动、分销开关/等级与标准版推广商品（仅在无配置时写入，不覆盖后台策略），以及演示文章、活动专区、直播间、服务政策和两家自提门店（仅在对应表为空时写入；新建门店时开启 `mall.features.selffetch`，已有门店不覆盖开关）。管理端可继续编辑，未配置时页面显示空态或返回明确错误，不会伪造中奖、成团、提现到账、直播流或自提核销。

找回密码依赖后台「短信服务」已启用且账号已绑定手机号。非生产环境可使用 mock 通道并显示联调验证码；生产必须接入真实短信供应商凭据，当前不会虚构真实短信发送成功。短信未启用或账号未绑定手机号时，找回请求仍返回通用响应以防账号枚举，用户应联系客服处理。

邮箱找回复用后端 `SMTP_HOST` / `SMTP_PORT` / `SMTP_USER` / `SMTP_PASSWORD` / `SMTP_FROM` 配置；验证码 5 分钟内有效、60 秒发送冷却、每日上限 10 次、连续错误 5 次失效，重置成功后会撤销该账号全部会话。未配置 SMTP 时邮件只写入 channel_outbox（不声称已送达）；非生产环境同时返回联调验证码，生产环境不会返回验证码；若标识符是账号邮箱或账号只绑定了邮箱，会走邮箱通道，否则仍走原短信通道。

当前仅允许 `primary_role=user` 的账号登录。客服、审核员、管理员继续使用 Web 工作台。

## 为什么独立安装依赖

仓库 Web 工作区锁定 React 18.3.1，而 Expo SDK 58 / React Native 0.88 需要 React 19。将手机端放入同一个 npm workspace 会让 React Query、Radix 等依赖解析到错误的 React 版本。因此：

- 手机端保持独立 `package-lock.json` 与 `node_modules`；
- 根 `frontend/package.json` 的 workspaces 不再包含 `apps/*`，而是显式列出四个 Web 应用和共享包；
- 共享的 `@salebot/types` 通过 `file:` 软链引入，Metro 配置已将其加入 watchFolders。

后续不要让手机端重新加入 Web workspace，除非先统一两边的 React 大版本。

## 环境准备

需要 Node.js 20+、npm，以及按仓库根 README 启动的 MySQL、Redis、MongoDB 和后端。

后端新增了迁移与移动认证接口，首次启动前执行：

```bash
cd backend
uv sync
.venv/bin/python -m alembic upgrade head
.venv/bin/python -m scripts.seed
```

手机端依赖独立安装：

```bash
cd frontend/apps/user-mobile
npm ci
```

如需要重新生成 `package-lock.json`，请使用 `npm install --registry=https://registry.npmjs.org/`。部分镜像缺少 Expo 可选原生二进制，会导致锁文件不完整、`npm ci` 报缺少平台包；本仓库已按官方 registry 生成完整锁文件。

推送依赖 `expo-notifications`，已加入 `app.json` 插件。原生端要取得 Expo Push Token 还需要 EAS 项目 ID（`app.json` 的 `extra.eas.projectId` 或 `EXPO_PUBLIC_EAS_PROJECT_ID`）以及在 EAS 配置的 APNs/FCM 凭据。没有 EAS 项目或原生推送资质时，App 仍可登记设备、保存通知偏好，但会明确显示推送未就绪。

## 启动

### 原生开发

```bash
cd frontend/apps/user-mobile
EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8100 npm run start
```

也可从 `frontend/` 执行 `npm run dev:mobile`。真机需要把 API 地址改为电脑的局域网地址；Android 模拟器使用 `http://10.0.2.2:8100`。生产环境必须使用 HTTPS/WSS。

聊天图片由后端返回带签名的绝对 URL。后端若不在默认 `8100` 端口，请设置 `APP_PUBLIC_BASE_URL`（未设置时跟随 `APP_PORT`）为该后端可访问的地址，否则图片消息会指向错误主机。

系统通知权限不会在登录时强弹，需在「我的 → 通知设置」主动点击「开启系统通知」。真实远端推送必须使用 development build 或商店包，并在 EAS 配置 APNs/FCM（国内 Android 还需各厂商通道插件与资质）；当前仓库环境没有这些凭据，也没有 Xcode/Android SDK，因此只完成了代码适配、mock provider 联调和 Web 深链验证，未声称真实设备推送到达。

### Web 预览

```bash
cd frontend/apps/user-mobile
EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8124 npm run web
```

如使用生产/预发后端，请替换地址。本地 Web 预览需要后端 CORS 允许 `http://localhost:8081` 和 `http://127.0.0.1:8081`；`.env.example` 已补充示例。

也可以本地打包后用静态服务器检查：

```bash
EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8124 npm run build:web
python3 -m http.server 8081 --bind 127.0.0.1 --directory dist
```

## 认证契约

后端接口集中在 `/api/v1/auth/mobile/*`：

| 接口 | 作用 |
| --- | --- |
| `POST /api/v1/auth/mobile/login` | 账号/邮箱/手机号 + 密码 + 可选 MFA；返回 access/refresh；不设置 Cookie |
| `POST /api/v1/auth/mobile/refresh` | 轮换 refresh 与 access；可携带 `device_id` 做设备绑定校验 |
| `POST /api/v1/auth/mobile/logout` | 撤销当前设备的 refresh family 和当前 access |
| `POST /api/v1/auth/mobile/revoke-all` | 撤销该账号全部移动会话和 Web 会话 |
| `POST /api/v1/auth/mobile/password/request` | 发送找回密码验证码：标识符为账号邮箱或账号只绑定邮箱时走邮箱通道，否则走绑定手机号短信；账号不存在或通道不可用时仍返回通用响应 |
| `POST /api/v1/auth/mobile/password/reset` | 校验验证码并重置密码；成功后撤销该账号全部会话，需重新登录 |

实现要点：

- access token 是短效 Redis 会话，只放在 `Authorization: Bearer`；
- refresh token 只把带服务端 pepper 的 HMAC-SHA256 摘要写入 `mobile_refresh_tokens`；
- refresh 每次轮换，旧 token 重放会撤销整个 family；设备标识不匹配也会撤销 family；
- access 过期后，客户端单飞刷新并只重试一次原请求；
- Web Cookie 认证和 CSRF 校验保持原样，Bearer-SID 兼容路径仍然强制 CSRF。

默认有效期可用环境变量调整：`MOBILE_ACCESS_TTL_SECONDS=900`、`MOBILE_REFRESH_TTL_SECONDS=2592000`、`MOBILE_REFRESH_MAX_TTL_SECONDS=7776000`、`MOBILE_TOKEN_PEPPER`。

## 推送与深链

后端提供：

| 接口 | 作用 |
| --- | --- |
| `POST /api/v1/mobile/devices` | 注册/刷新当前安装设备；只接受与当前移动会话一致的 `install_id` |
| `DELETE /api/v1/mobile/devices/{install_id}` | 退出前解绑当前安装；不能删除其他账号/设备的记录 |
| `GET /api/v1/mobile/notification-preferences` | 当前账号的五类通知偏好 |
| `PATCH /api/v1/mobile/notification-preferences` | 更新消息、订单、售后、系统与营销偏好；营销单独同意，系统与安全不可关闭 |

实现要点：

- 设备表 `mobile_device` 保存随机 `install_id`、平台、版本、权限状态、加密后的推送令牌与最近活跃时间；令牌不返回客户端；
- 业务事件先写 `outbox_event`，`mobile.push` handler 再按账号偏好和设备分发，并写入 `mobile_push_delivery`（设备 + 业务键唯一）；失败由 Outbox 重试，失效令牌停用设备；
- 只有离线会话才产生消息推送，在线时继续只走 WebSocket；订单、售后等状态变化产生通用提醒，不把完整聊天正文、手机号、地址或支付金额放入通知栏；
- 后端 `PUSH_PROVIDER=auto` 默认按设备 provider 分发，`PUSH_PROVIDER=mock` 仅用于非生产联调，真实 Expo 通道用 `PUSH_PROVIDER=expo` 并可配置 `EXPO_PUSH_ACCESS_TOKEN`；未接入真实凭据不会伪造送达；
- App 通过 `salebot://` scheme 或站内路由接收深链，`AuthGuard` 在未登录时保存 `next` 并跳转登录，登录后回到目标任务；通知点击监听同时覆盖冷启动和运行中响应；
- Web 预览没有系统通知通道；本地验证深链时静态服务器必须配置 SPA fallback（直接访问 `/orders/...` 等路径），普通 `python3 -m http.server` 不支持 history fallback。

## 测试

后端集成测试（需要 MySQL/Redis/MongoDB）：

```bash
cd backend
.venv/bin/python -m pytest -q tests/test_mobile_auth.py tests/test_mobile_push.py
```

移动端客户端单元测试使用 Web 工作区的 Vitest：

```bash
cd frontend
npm run test:mobile
```

类型检查与 Web 打包：

```bash
cd frontend/apps/user-mobile
npm run typecheck
npm run build:web
```

当前环境没有 Xcode/Android SDK，所以未执行 iOS/Android 原生构建；上述测试覆盖了认证后端、客户端刷新/重试逻辑、类型检查、Metro Web 打包和手机视口浏览器走查。原生构建与真机验证需要在具备工具链的环境或 CI 中补跑。

### 验证记录（2027-01-01）

| 检查 | 结果 |
| --- | --- |
| 后端 Ruff | 通过 |
| 后端全量 pytest | 365 passed（含移动认证 14 例、移动推送、邮箱找回等） |
| 前端全量 Vitest | 55 passed / 15 文件；其中手机端 27 passed / 9 文件 |
| 手机端 TypeScript | 通过 |
| 手机端 Web 导出（`build:web`） | 通过 |
| 架构边界检查 | 295 个文件，0 违规 |
| 真实后端 + 390×844 手机视口 | 分销申请/绑定/团队/佣金/月账单、邀请深链、提现密码/账户/申请/撤销/管理端打款到账、内容/直播/政策/门店、自提下单与核销、售后凭证图片、商品评价列表与有帮助、邮箱验证码重置密码，均通过；测试期间仅出现一条历史评价图片签名过期的无关请求失败 |

CI（`.github/workflows/ci.yml`）已包含 `mobile` job：安装独立依赖，执行 `npm run test:mobile`、手机端 `npm run typecheck` 与 `npm run build:web`。原生推送凭据、真机到达、无 Xcode/Android SDK 的原生包构建仍为环境限制项，未作为通过项。

## 目录

```text
app/                         Expo Router 页面与导航
src/features/auth/           登录、会话恢复错误页、修改密码与找回密码
src/features/home/           首页服务概览
src/features/messages/        消息中心、通知收件箱、客服会话列表
src/features/chat/            销售/售后会话、图片选择、流式消息与反馈
src/features/support/         工单与帮助中心
src/features/mall/            商城浏览、商品详情、购物车、地址选择与结算
src/features/member/          会员中心、每日签到与积分抽奖
src/features/team/            拼团活动、开团/参团与拼团进度
src/features/bargain/         砍价活动、发起、助力、邀请与底价下单
src/features/distribution/    分销中心、团队、佣金、月账单与推广邀请
src/features/withdraw/        提现密码、账户、申请、记录与撤销
src/features/content/         文章资讯、活动专区、直播间、服务政策与自提门店
src/features/orders/          订单列表、订单操作、物流与售后申请
src/features/after-sales/     独立售后列表、进度详情、退货物流与状态展示
src/features/account/         收货地址、优惠券、积分、账号安全、注销与通知设置
src/features/reviews/         订单商品评价与图片上传
src/features/privacy/         隐私同意、隐私与权限说明与平台政策
src/features/profile/        个人资料与退出
src/shared/api/              原生 HTTP 适配器（唯一允许裸 fetch 的目录）
src/shared/auth/             认证类型、Provider、令牌会话适配
src/shared/realtime/         WebSocket 建连、重连、事件去重与实时上下文
src/shared/privacy/          隐私同意版本与首次启动门禁
src/shared/push/             系统通知权限、设备登记、Expo 推送令牌与通知点击
src/shared/navigation/       全局登录守卫与安全深链解析
src/shared/storage/          原生安全存储；Web 预览回退
src/shared/ui/               原生基础组件与主题
```

## 下一步

1. 配置 EAS / APNs / FCM 与国内 Android 厂商原生插件，在真实设备上验证后台、杀进程与锁屏推送到达、点击冷启动和深链；
2. 配置真实 SMTP 与短信供应商凭据并验证真实收件/收短信；评价修改/追评与内容审核等运营能力按需补充；
3. 完成 iOS/Android 原生构建、商店合规与发布（支付按当前目标继续使用虚拟渠道）；
4. 在具备资质后接入真实直播源与推送厂商通道，并在真机上复跑自提码、分享与通知深链。
