import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// W2-8 问题聚类 Top-N 浏览器验收：监控页聚类卡片渲染（含规则兜底标注）。

const ADMIN = "http://localhost:5276";

test.describe("问题聚类 Top-N（W2-8）", () => {
  test("监控页渲染聚类条形与口径标注", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/monitor`);
    const card = page.locator("section.sb-card", { hasText: "问题聚类" }).first();
    await expect(card).toBeVisible();
    await expect(card).toContainText("已关闭会话");
    await expect(card).toContainText(/意图识别 \d+ \/ 规则兜底 \d+/);
    // 开发库有已关闭会话与「我要退款」消息 → 退款退货桶应出现
    await expect(card.getByText("退款退货", { exact: true })).toBeVisible();
  });
});
