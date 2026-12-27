import { expect, test } from "@playwright/test";

// W2-7 Widget pre-chat 表单浏览器验收：真实点击浮窗 → 填写表单 → 开始咨询 →
// 发送消息。widget-demo 由后端直接托管（/widget-demo + /widget.js）。

const BASE = process.env.WIDGET_BASE || "http://localhost:8102";

test.describe("Widget pre-chat 表单（W2-7）", () => {
  test("打开浮窗 → 填写资料 → 开始咨询 → 发送消息", async ({ page }) => {
    await page.goto(`${BASE}/widget-demo`);
    const btn = page.getByRole("button", { name: "在线客服", exact: true });
    await expect(btn).toBeVisible();

    // 点击浮窗按钮 → pre-chat 表单出现
    await btn.click();
    const panel = page.locator("#sbw-panel");
    await expect(panel).toBeVisible();
    await expect(page.locator("#sbw-prechat")).toBeVisible();
    await expect(page.getByText("咨询前请填写（选填）")).toBeVisible();

    // 模拟输入表单三字段
    await page.locator("#sbw-pn").fill("浏览器访客");
    await page.locator("#sbw-pc").fill("visitor@test.com");
    await page.locator("#sbw-pt").fill("订单发货咨询");

    // 开始咨询 → 聊天界面出现
    await page.getByRole("button", { name: "开始咨询", exact: true }).click();
    await expect(page.locator("#sbw-chat")).toBeVisible();
    await expect(page.locator("#sbw-msgs")).toContainText("已为您建立会话");

    // 发送消息（真实后端）：LLM 欠费时应优雅降级为转人工文案，消息本身必达
    const input = page.locator("#sbw-in");
    await input.fill("你好，请帮我查一下订单");
    await page.getByRole("button", { name: "发送", exact: true }).click();
    await expect(page.locator("#sbw-msgs")).toContainText("你好，请帮我查一下订单");

    // 关闭再打开面板：会话已建立，直接进聊天界面不重复填表
    await page.getByRole("button", { name: "在线客服", exact: true }).click();
    await expect(page.locator("#sbw-panel")).toBeHidden();
    await page.getByRole("button", { name: "在线客服", exact: true }).click();
    await expect(page.locator("#sbw-chat")).toBeVisible();
    await expect(page.locator("#sbw-prechat")).toBeHidden();
    // 且历史消息仍在（同一会话）
    await expect(page.locator("#sbw-msgs")).toContainText("你好，请帮我查一下订单");
  });
});
