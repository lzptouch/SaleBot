# 对齐工作流 W6：前端

> 版本：**2026-12-26** ｜ 分支：`align/w6-frontend` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.6 / §4.6](comparison-analysis.md)

## 一、目标

前端分两批推进：第 1 批与后端并行做「共享包契约测试 + 消息富呈现」；第 2 批在 W1/W2/W4 契约定稿后实现「效率指标卡、管道看板、Copilot 交互、置信度展示」。一律**桩数据先行**，不阻塞后端工作流。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `frontend/` 全部（apps、packages、tests、scripts、根配置文件） |

共享规则：不改后端契约，只消费；发现契约有歧义时在工作流文档评论区记录并通知对应工作流定稿。

## 三、对外契约（消费清单）

| 消费来源 | 契约 | 前端落点 |
| --- | --- | --- |
| W2 | `GET /admin/service/efficiency`（见 [align-w2-service](align-w2-service.md) §三） | admin-web 监控页「效率」卡片区 |
| W1 | `GET /admin/sales/pipeline` + `/funnel` | admin-web 新「管道看板」页 |
| W4 | 消息附件 `confidence` / `low_confidence_fields` | user-web 会话图片卡「待确认」标记 |
| W2(P1) | Copilot `service.suggestion` 事件与查询端点 | agent-web 会话内建议条 |
| W4(P1) | 标注回流管理（复用既有图像记录页） | admin-web 图像记录页扩展 |

## 四、任务拆解

### 第 1 批（与后端并行，P0）

| # | 任务 | 说明 |
| --- | --- | --- |
| W6-1 | 共享包契约测试 | `packages/ws-client`（重连退避、信封编解码、事件去重）、`packages/api-client`（错误信封归一化）、`packages/ui`（AppShell 导航契约）补齐 vitest；目标：共享包行覆盖关键路径 |
| W6-2 | 富文本消息渲染 | 消息体支持 Markdown 子集（列表/加粗/代码/链接），链接外链新窗口 + `rel="noopener"`；XSS 用白名单 sanitize，不直接 `dangerouslySetInnerHTML` 裸渲染 |
| W6-3 | ~~e2e 桩先行~~ ✅（以 route 打桩实现） | 未引入 MSW 依赖，采用 Playwright `page.route` 拦截打桩（17 号 spec Copilot/工单草稿用例），等价达成「确定性 happy-path」目标 |

### 第 2 批（契约定稿后，P1）

| # | 任务 | 说明 |
| --- | --- | --- |
| W6-4 | 效率指标卡 | admin-web 监控页接入 `/admin/service/efficiency`：FCR、首次响应、解决时长、CSAT 四卡 + 按坐席表 |
| W6-5 | ~~管道看板页~~ ✅ | 已实施：admin-web `/pipeline` 页——六阶段卡片（计数/平均/中位停留/转化）+ 漏斗条与 prompt 版本切片输入；浏览器实测通过（16-pipeline-board.spec） |
| W6-6 | ~~Copilot 建议条~~ ✅ | 已实施：agent-web 收件箱会话内「生成智能建议」→ 轮询 → 建议条（引用来源可展开）→「插入输入框」→ 编辑发送；错误态可重试不阻塞会话；浏览器实测通过（17-copilot.spec） |
| W6-7 | 置信度展示 | user-web / agent-web 图片解析卡：低置信字段「待确认」角标 |
| W6-8 | 四端回归 | Playwright 四端套件全绿；新增页面补 spec |

### P2（明确不做）

移动端 H5/PWA、i18n、拖拽自定义仪表盘——演示形态已知边界（见 [comparison-analysis §3.6](comparison-analysis.md)）。

## 五、契约变更声明

无后端契约变更；如发现消费契约不可实现，回报对应工作流修订，前端不私自 mock 后端行为上线。

## 六、验收命令

```bash
cd frontend
npm run typecheck          # 含 check_boundaries 架构门禁
npm test                   # vitest
npm run build              # 四端生产构建
npm run test:e2e           # Playwright 四端（需后端与依赖库在线）
```

## 七、验收清单

- [x] 共享包契约级测试落地：api-client 新增 7 例（成功/错误信封归一化、401 全局事件、CSRF 语义、x-ndjson 文本返回、多端 cookie）；ws-client 事件去重/退避已有 4 例；ui 导航契约 3 例 + markdown 9 例（vitest 12→28）
- [x] Markdown 渲染含 sanitize 单测（XSS 用例：`<img onerror>` 保持文本 token、`javascript:` 链接降级为文本），并接入 user-web / agent-web 消息气泡（生产构建通过）
- [x] 效率指标卡：admin-web 监控页接入真实 API（FCR/首响/解决时长/CSAT 四卡 + 按坐席表，消费 W2 契约）
- [x] 置信度展示：admin-web 图像记录页置信度列 + 低置信「待确认」角标（消费 W4 契约，阈值口径与 IMAGE_CONFIDENCE_THRESHOLD 一致）
- [x] 附带修复前端同款缺陷：api-client content-type 含 'json' 子串误伤 x-ndjson → application/json 精确匹配
- [x] typecheck / vitest 28 / boundaries 门禁 / 四端生产构建全过
- [x] 管道看板页（W6-5）与 Copilot 建议条（W6-6）已开发并通过浏览器实测（16/17 号 spec）
- [x] 四端回归：SALEBOT_API_TARGET 环境变量解决本机代理指向（8100 被占）；全量套件运行结果见 alignment-overview 执行档案
