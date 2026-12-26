# 多模态图片理解与上下文注入

<!-- doc-status:start -->
> **实现状态（2026-12-13 按代码树核对）**
>
> - 主题：图片上传、`analyze_image` 工具调用与购物上下文注入
> - 状态：**✅ 已实现**
> - 实现证据：`read_upload_limited`、`save_upload_image`、`analyze_image`、`image_context_text`
> - 关键缺口 / 偏差：分块限量读取已接线；视觉模型 503 时聊天发图降级保留消息；无调用方的 `StructExtractor` 已清理
>
> 实现状态与缺口以当前代码树为准；完整现状见 [analysis 索引](../analysis/README.md)。
<!-- doc-status:end -->

> 本文讲解多模态输入接入文本 Agent 的通用模式，以及 SaleBot 图片理解链路的设计。

---

## 一、通用原理

### 1.1 图片进入文本 Agent 的两种模式

1. **原生多模态端到端**：将整个图状态改为多模态消息，直接传给支持视觉的大模型。
2. **视觉前置抽取（Caption + OCR）**：先用专用视觉模型提取文字（OCR）、场景摘要和关键字段，转成纯文本上下文注入现有文本 Agent。

```mermaid
flowchart LR
    subgraph M1["模式一：原生多模态"]
        A1["图片 + 文本"] --> L1["多模态大模型"]
    end
    subgraph M2["模式二：前置抽取（SaleBot）"]
        A2["图片"] --> V["视觉模型抽取"]
        V --> T["OCR + 场景摘要 + 关键字段"]
        T --> L2["现有文本 LangGraph"]
    end
```

模式二对现有文本编排改动最小，且结构化字段可落库供前端独立展示。

### 1.2 独立舱壁（Bulkhead）

视觉模型推理慢、成本高，不能与文本生成共用并发池。独立舱壁可以限制视觉并发数（如 4），超限时快速失败，保护核心文本对话链路。

---

## 二、SaleBot 分步流程

1. **上传与校验**：支持 PNG/JPEG/WebP/GIF，限制 10MB，并用 PIL 实际解码验证图片合法性。
2. **落盘与消息关联**：文件写入本地 `uploads` 目录，生成带签名的 `/uploads/...` URL；销售存 Mongo `attachments`，客服存 MySQL `cards(kind="image")`。
3. **工具化视觉抽取**：调用 `analyze_image` 工具（内部走 `LLMGateway.chat(scene="image_extract")`），按购物场景提示词返回 `scene_type`、`product_name`、`order_no`、`amount`、`tracking_no`、`issue_type`、`urgency`、`reply_points` 等结构化字段；识别出订单号时自动联查商城订单状态。
4. **上下文拼接**：将用户补充说明、`【图片类型】`、`【图片提取字段】`、`【关联商城订单】`、`【建议回复要点】` 拼成 `text`，并把结构化对象写入 `AgentState.image_analysis`，送入销售或客服图生成针对性回复。

```mermaid
sequenceDiagram
    autonumber
    participant U as 用户端会话
    participant M as 聊天图片路由与多模态模块
    participant T as analyze_image 工具
    participant Q as 视觉模型网关
    participant G as 销售 / 客服 LangGraph

    U->>M: POST 图片（multipart）
    M->>M: 校验格式、PIL 解码与 10MB 上限
    M->>M: 保存文件并生成签名 URL
    M->>T: execute_tool（file_path + user_text）
    T->>Q: 内容键未命中时调用 image_extract
    alt 分析成功
        Q-->>T: 购物场景结构化字段
        T-->>M: analysis + order_context
        M->>G: 结构化上下文 + image_analysis
        G-->>U: 结合图片与订单状态的针对性回答
    else 视觉模型不可用（503）
        T-->>M: 降级提示
        M->>G: 保留图片消息继续对话
    end
```

```mermaid
flowchart TB
    subgraph ISO["舱壁隔离"]
        T1["文本 LLM 信号量 20"]
        T2["视觉 Bulkhead 4"]
    end
    T1 --> A["销售/客服文本生成"]
    T2 --> B["图片 OCR 与场景理解"]
    B -.->|不挤占| T1
```

---

## 本项目代码级步骤

1. 路由 `read_upload_limited()` 限量读取字节，空数据 422、超过 10MB 413。
2. `save_upload_image()` 校验 MIME（白名单外按扩展名兜底）并用 `PIL.Image.open` 解码，落盘本地 `uploads` 并生成 HMAC 签名 URL。
3. 调用 `execute_tool("analyze_image", ...)`：内容键命中直接复用，未命中则由 `LLMGateway.chat(scene="image_extract")` 按 `image/shopping_analyze_v1` 提取购物结构化字段，并联查订单状态。
4. `image_context_text()` 拼接用户补充文本、`【图片类型】`、`【图片提取字段】`、`【关联商城订单】`、`【建议回复要点】`，同时把结构化结果写入 `AgentState.image_analysis`。
5. 视觉模型返回 503 时不阻断聊天发图，注入降级提示继续对话；销售把附件写 Mongo `attachments`，客服写 MySQL `cards(kind=image)`。

---

## 三、设计取舍

| 决策 | 理由 | 代价 |
| --- | --- | --- |
| 前置视觉抽取为文本 | 复用销售/客服全部图逻辑与合规审查 | 损失部分视觉细节推理能力 |
| base64 Data URL 直传 | 无需让视觉服务回源拉取内网图片 | 请求体膨胀约 33% |
| 独立并发舱壁 | 防止慢视觉请求拖垮文本对话 | 超限时图片功能不可用 |
| 本地磁盘存储附件 | 开发部署简单 | 多副本部署需共享存储或对象存储 |

---

## 四、已知边界（SB-06 / SB-17 已修复）

1. `pillow` 已进入生产依赖；结构化抽取指标 `salebot_vision_extract_failed_total` 已补 `reason` 标签，降级分支不再抛 `ValueError`（G-00）。
2. 视觉模型默认值在三处一致：配置命名空间 `VISION_MODEL` 默认 `qwen3-vl-plus`，LLM 网关与视觉客户端的兜底值同为 `qwen3-vl-plus`，可由环境变量 `VISION_MODEL` 覆盖。
3. 路由层已改为 `read_upload_limited()` 分块限量读取，超过 10MB 提前返回 413。
4. 无生产调用方的 `StructExtractor` 已随死代码清理删除；本地 pytesseract OCR 仍未接线。

---

## 五、检查清单

- [ ] 是否校验了图片真实内容而不仅是扩展名？
- [ ] 视觉服务不可用时，聊天发图是否降级保留图片消息、独立分析接口是否返回明确错误码？
- [ ] 生产环境是否安装了图像处理依赖？
- [ ] 附件 URL 在浏览器端是否可正常访问？
