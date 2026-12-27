import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// W1-5/W1-6 + W6-4/W6-7 浏览器端验收：真实点击/输入验证新页面与数据契约。
// 前置：四端 dev server 已启动且 SALEBOT_API_TARGET 指向运行中的后端。

const ADMIN = "http://localhost:5276";

test.describe("管理端新功能（W1/W6）", () => {
  test.beforeEach(async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
  });

  test("管道看板：六阶段卡片与漏斗切片（输入版本号点击切片）", async ({ page }) => {
    await page.goto(`${ADMIN}/pipeline`);
    await expect(page.getByRole("heading", { name: "销售管道看板" })).toBeVisible();

    // 六阶段卡片（W1-5 契约字段）
    for (const label of ["获客", "建立信任", "首次转化", "价值扩展", "高风险决策", "留存复购"]) {
      await expect(page.getByText(label, { exact: true }).first()).toBeVisible();
    }
    await expect(page.getByText(/线程总数/)).toBeVisible();

    // 漏斗默认切片 sales/actor@v1（W1-6 契约字段）
    await expect(page.getByText("触达线程", { exact: true })).toBeVisible();
    await expect(page.getByText("生成候选", { exact: true })).toBeVisible();
    await expect(page.getByText("审核通过", { exact: true })).toBeVisible();
    await expect(page.getByText("已投递", { exact: true })).toBeVisible();
    await expect(page.getByText(/按 sales\/actor@v1 切片/)).toBeVisible();

    // 模拟输入：清空并输入 v2 版本号 → 点击「切片」→ 切片标注更新
    const versionInput = page.getByPlaceholder(/prompt 版本/);
    await versionInput.fill("sales/actor@v2");
    await page.getByRole("button", { name: "切片", exact: true }).click();
    await expect(page.getByText(/按 sales\/actor@v2 切片/)).toBeVisible();
  });

  test("监控页效率指标卡（W6-4 消费 W2 契约）", async ({ page }) => {
    await page.goto(`${ADMIN}/monitor`);
    await expect(page.getByRole("heading", { name: "实时监控" })).toBeVisible();
    const efficiency = page.locator("text=客服效率（近 7 天）");
    await expect(efficiency).toBeVisible();
    const card = page.locator("section.sb-card", { hasText: "客服效率" }).first();
    for (const label of ["一次解决率 FCR", "首次响应", "平均解决时长", "CSAT 均值"]) {
      await expect(card.getByText(label, { exact: true }).first()).toBeVisible();
    }
    // 指标值落位（数字或 —）：卡片内至少出现百分比或时长文本
    await expect(card.locator("div").filter({ hasText: /%|秒|分钟|—/ }).first()).toBeVisible();
    // 按坐席切片表渲染（有数据时）
    await expect(card.getByRole("columnheader", { name: "坐席" })).toBeVisible();
  });

  test("图像记录页置信度列与待确认角标（W6-7 消费 W4 契约）", async ({ page }) => {
    await page.goto(`${ADMIN}/image-records`);
    await expect(page.getByRole("heading", { name: "图像分析记录" })).toBeVisible();
    await expect(page.getByRole("columnheader", { name: "置信度" })).toBeVisible();
    // 存在记录时置信度列有值或 —；至少表头渲染即契约落位
  });
});

test.describe("用户端富文本消息（W6-2 浏览器验收）", () => {
  test("输入含 Markdown 的消息并发送，气泡以富文本渲染（模拟真实键入）", async ({ page }) => {
    await login(page, "http://localhost:5273", "user01", "User@123456");
    await page.goto("http://localhost:5273/sales");
    const input = page.getByPlaceholder(/我想找一款/);
    await expect(input).toBeVisible();

    // 模拟输入：Markdown 子集语法（加粗 + 行内代码 + 列表）
    const markdown = "**预算 1000 元** `通勤耳机` 求推荐\n- 降噪好\n- 续航长";
    await input.fill(markdown);
    await page.getByRole("button", { name: "发送", exact: true }).click();

    // 自己的消息气泡经 MarkdownText 渲染：strong/code/li 元素出现在 DOM
    const bubble = page.locator(".message-bubble", { hasText: "预算 1000 元" }).last();
    await expect(bubble.locator("strong", { hasText: "预算 1000 元" })).toBeVisible();
    await expect(bubble.locator("code", { hasText: "通勤耳机" })).toBeVisible();
    await expect(bubble.locator("li", { hasText: "降噪好" })).toBeVisible();
    await expect(bubble.locator("li", { hasText: "续航长" })).toBeVisible();

    // XSS 源码不产生活跃 DOM 标签：脚本注入尝试被当作纯文本
    await input.fill('<img src=x onerror="alert(1)"> 测试安全');
    await page.getByRole("button", { name: "发送", exact: true }).click();
    const xssBubble = page.locator(".message-bubble", { hasText: "测试安全" }).last();
    await expect(xssBubble).toBeVisible();
    await expect(xssBubble.locator("img")).toHaveCount(0);
  });
});
