# 对齐工作流 W3：商城域

> 版本：**2026-12-26** ｜ 分支：`align/w3-mall` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.3 / §4.3](comparison-analysis.md)

## 一、目标

把商城域的营销与检索从「轮询 + 单阶段」升级为「事件驱动 + 两阶段接口」：业务写入与事件发布同生共死（outbox），检索为推荐引擎预留排序接口，对账从「回调验签」补到「文件级核对」。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `backend/app/modules/mall/**` |
| `backend/app/api/mall.py`、`backend/app/api/admin/mall.py` |

共享文件规则：`backend/app/api/user.py` 商城端点区块；跨域放行白名单（`mall.search`/`mall.checkout`/`mall.states`/`mall.models`/`mall.logistics`）是冻结契约，**修改签名或语义 = 契约变更**。

## 三、对外契约（消费/被消费）

**被 W1/W2 消费（冻结，不得破坏）**：`mall.search` 统一商品卡、`mall.checkout` 下单编排、`mall.states` 状态常量、`mall.models` 只读快照、`mall.logistics` 物流口径。本工作流的检索重构必须保持这五个面行为不变。

**被 W6 消费**：营销事件管理页数据契约 `GET /admin/mall/marketing/events?status=`：`{events:[{id, type, dedup_key, status, next_retry_at, payload_summary}]}`。

**依赖他人**：W7 outbox 原语（表 + 发布 job + 消费接口）；迁移接线走集成窗口。

## 四、任务拆解

### P0（一期必做）

| # | 任务 | 说明 |
| --- | --- | --- |
| W3-1 | 营销事件 outbox 化 | 加购提醒/复购唤醒从「job 扫描业务表」改为「业务写入时插 outbox 事件 + job 消费 outbox」；`dedup_key` 幂等语义保留；保留原扫描作为兜底开关 `MALL_MARKETING_FALLBACK_SCAN=true` |
| W3-2 | 检索两阶段接口 | `mall.search` 内抽象 `recall()` / `rank()`：默认实现仍为 SQL 检索（行为不变）；`MALL_SEARCH_BACKEND` 开关语义不变；为后续学习排序留接口 |
| W3-3 | outbox 状态可观测 | 管理端事件列表（§三契约）：pending/done/dead 三态 + 重试次数 + 死信原因 |
| W3-4 | 营销 job 幂等回归 | 双写切换期间新旧路径并行验证：同 `dedup_key` 不重复触达；测试覆盖切换开关两个取值 |

### P1（二期）

| # | 任务 | 说明 |
| --- | --- | --- |
| W3-5 | ~~支付对账~~ ✅ | 已实施：`mall/reconcile.py`——三方记录导入核对（txn_id 优先、order_no 回退；missing_local/amount_mismatch/status_mismatch 三型差异、金额容差 0.01、渠道+txn 去重）；差异单 resolve/ignore 核销全程审计；迁移 w3_reconcile_diff；运营页「对账中心」页签；浏览器 e2e（23-mall-p1.spec，含截图走查）通过 |
| W3-6 | ~~退款自动化~~ ✅ | 已实施：SystemConfig `mall_refund_auto` 规则（开关+金额阈值）；create_request 后对「仅退款+已支付+金额≤阈值」自动审批并执行（终态 refunded），失败仅记录不回滚申请；审计+outbox 事件；GET/PUT /admin/mall/refund-auto-rule；运营页「退款自动化」页签；pytest+浏览器 e2e 通过 |
| W3-7 | ~~运营看板切片~~ ✅ | 已实施：`mall_stats(category_id=)` 类目切片（category_id/category 双键匹配，明细级成交额与订单数聚合）；看板页类目选择器+切片标注（趋势/漏斗保持全局口径并明示）；浏览器 e2e（截图走查）通过 |

### P2（明确不做）

拼团/分销/直播营销、多店铺多租户、拆合单与多仓、学习排序真实接入——演示形态已知边界（接口已预留）。

## 五、契约变更声明

| 变更 | 影响面 | 需要谁评审 |
| --- | --- | --- |
| 迁移 `w3_mall_outbox.py`（outbox 表 + 索引） | 单头线性接线 | W7（集成窗口） |
| 配置键 `MALL_MARKETING_FALLBACK_SCAN` | `shared/config.py` | W7 |
| 指标 `salebot_mall_outbox_lag_seconds` 等 2 个 | 指标注册门禁 | W7 |
| `mall.search` 内部拆分（签名不变） | 跨域白名单行为 | 无需（冻结面不变） |

## 六、验收命令

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_mall.py tests/test_mall_marketing.py tests/test_mall_ai_linkage.py -q
.venv/bin/python tests/mall_e2e_smoke.py   # 161 断言全过
.venv/bin/python scripts/check_layout_spec.py
.venv/bin/python -m scripts.api_smoke
```

## 七、验收清单

- [x] outbox 双写切换完成：加购（add_to_cart）与确认收货（confirm_order）写点同事务发事件（dedup/延迟 30 分钟/30 天），消费复验后触达；旧扫描保留为 `MALL_MARKETING_FALLBACK_SCAN` 兜底（默认关）
- [x] 检索两阶段拆分（`recall`/`rank`）后 `test_mall_hot` / `test_mall_ai_linkage` / 商城 e2e 冒烟无改动通过（实机 161 项全过）
- [x] 营销事件管理端点按契约实现（`GET /admin/mall/marketing/events`，实机可见 pending/done 三态）并进 api_smoke
- [x] 迁移接线：本工作流无新增 MySQL 迁移（复用 W7-6 outbox 表）
- [x] 门禁、ruff、商城全链路冒烟全绿（pytest 236 passed：基线 233 + 新增 3）
