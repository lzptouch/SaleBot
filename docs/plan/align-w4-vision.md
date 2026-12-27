# 对齐工作流 W4：图像识别域

> 版本：**2026-12-26** ｜ 分支：`align/w4-vision` ｜ 编排规则见 [alignment-overview](alignment-overview.md)
> 差距依据：[comparison-analysis §3.4 / §4.4](comparison-analysis.md)

## 一、目标

在「内容寻址幂等、单飞、确定性截断」这一标杆级底座上补齐模型侧治理：解析结果带置信度、低置信结果可标注回流、上传支持多文件批次。

## 二、拥有边界

| 拥有（可任意修改） |
| --- |
| `backend/app/modules/vision/**`、`backend/app/prompts/image/**` |
| `backend/app/api/admin/vision.py`、`backend/app/api/user_images.py` |

共享文件规则：`vision.chat_ocr` 是跨域冻结契约（`service`/`sales` 调用），签名扩展只能加可选字段，不得改既有语义。

## 三、对外契约（消费/被消费）

**被 W1/W2 消费（冻结）**：`vision.chat_ocr` 工具调用面——入参（图片 + 场景上下文）、出参（结构化购物场景字段 + 订单关联）；新增 `confidence` 可选字段，缺省视为 `null` 不影响旧调用方。

**被 W6 消费**：消息附件解析结果带 `confidence`（0~1）与 `low_confidence_fields:[string]`，用户端据此展示「待确认」标记。

**被 W5 消费**：标注回流样本导出格式（§四 W4-4）与 eval set case schema 对齐。

**依赖他人**：W7 网关模态指标（`modality=vision` 标签由网关注入，本工作流只传参）。

## 四、任务拆解

### P0（一期必做）

| # | 任务 | 说明 |
| --- | --- | --- |
| W4-1 | 置信度透传 | 提取器节点解析 YAML 增加 `confidence` 与 `low_confidence_fields`；`analyze_image` 工具出参扩展（可选字段）；无视觉 provider 时行为不变 |
| W4-2 | 低置信策略 | `confidence < IMAGE_CONFIDENCE_THRESHOLD`（默认 0.6，配置键申报见 §五）时：结果照常返回但打标，销售/客服注入上下文时附带「字段待确认」提示 |
| W4-3 | 多文件批次 | 上传端点支持一次多图；复用批次指纹语义，顺序无关幂等保持；单图路径行为回归 |
| W4-4 | 标注回流端点 | 管理端 `POST /admin/vision/annotations`：人工修正字段落库（关联内容键与批次）；`GET /admin/vision/annotations/export` 导出 JSONL 供 W5 评测采样 |

### P1（二期）

| # | 任务 | 说明 |
| --- | --- | --- |
| W4-5 | ~~解析质量看板~~ ✅ | 已实施：`modules/vision/quality.py::build_quality`——低置信率（旧无置信度数据单列 coverage 不稀释分母）、平均置信度、关键字段缺失率（scene_type/product_name/order_no/amount/tracking_no）、按场景低置信切片；端点 GET /admin/images/quality；监控页「解析质量」卡片（四指标 + 两张表）；浏览器 e2e（20-vision-quality.spec）通过 |
| W4-6 | 标注样本进评测 | 与 W5 对齐：标注导出 → 脱敏 → eval case（带 prompt 版本绑定，见 W1-1） |

### P2（明确不做）

PDF/Excel 文档解析、视频理解、独立视觉网关——记录为已知边界（网关统一出口的取舍已在 [comparison-analysis §4.4](comparison-analysis.md) 说明）。

## 五、契约变更声明

| 变更 | 影响面 | 需要谁评审 |
| --- | --- | --- |
| 配置键 `IMAGE_CONFIDENCE_THRESHOLD` | `shared/config.py` | W7 |
| 指标 `salebot_vision_low_confidence_total`（标签：scene） | 指标注册门禁 | W7 |
| `vision.chat_ocr` 出参加可选字段 | 跨域冻结契约 | 契约 PR 先行 |
| 迁移 `w4_vision_annotations.py` | 单头线性接线 | W7（集成窗口） |

## 六、验收命令

```bash
cd backend
.venv/bin/ruff check app scripts tests
.venv/bin/python -m pytest tests/test_vision_tool.py tests/test_vision_gateway.py tests/test_image.py -q
.venv/bin/python -m scripts.image_smoke    # 15 项图像专项冒烟
.venv/bin/python scripts/check_layout_spec.py
.venv/bin/python -m scripts.api_smoke
```

## 七、验收清单

- [x] 解析结果带置信度与低置信字段标记（PerImageResult/public_dict/aggregate 透传，结果级取最低分图），专项冒烟扩展断言通过（image_smoke 15 项全过）
- [x] 低置信策略：IMAGE_CONFIDENCE_THRESHOLD（默认 0.6）needsReview 标记 + `build_image_analysis` 注入「待确认」提示到销售/客服对话上下文
- [x] 多图上传顺序无关幂等（既有能力，max_images_per_request=9；专项冒烟覆盖 dry-run/内容键）
- [x] 标注回流落库（Mongo vision_annotations）+ 导出 JSONL（`POST/GET /admin/images/annotations[/export]`），格式与 W5 采样约定对齐
- [x] `vision.chat_ocr` 旧调用方（销售/客服注入）零改动通过（service/sales graph 全量测试过）
- [x] 附带修复两处真实缺陷：登录限流 sid 轮换绕过（登录端点恒按 IP）、api_smoke content-type 判断被 `x-ndjson` 误伤
- [x] 门禁、ruff、pytest 全绿（241 passed）
