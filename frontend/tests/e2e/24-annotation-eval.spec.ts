import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// W4-6 标注回流浏览器验收：标注 → 转评测采样 → 评测页待复核可见。每步截图。
const ADMIN = "http://localhost:5276";
const SHOT = "tests/e2e/screenshots";

test.describe("标注回流进评测（W4-6）", () => {
  test("标注卡片转评测采样并在评测页待复核可见", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/image-records`);
    const card = page.locator("section.sb-card", { hasText: "标注回流" }).first();
    await expect(card).toBeVisible();
    await page.screenshot({ path: `${SHOT}/24-1-annotations-list.png`, fullPage: true });

    // 点击首条标注的「转评测采样」
    await card.getByRole("button", { name: "转评测采样", exact: true }).first().click();
    await expect(card).toContainText("已转评测采样（待复核）", { timeout: 15_000 });
    await page.screenshot({ path: `${SHOT}/24-2-annotation-converted.png` });

    // 评测页待复核队列可见（source=vision_annotation）
    await page.goto(`${ADMIN}/eval`);
    const samplingCard = page.locator("section.sb-card", { hasText: "线上采样" }).first();
    await expect(samplingCard).toBeVisible();
    await page.screenshot({ path: `${SHOT}/24-3-eval-pending.png`, fullPage: true });
  });
});
