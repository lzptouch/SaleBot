import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// W5-5 评测回归对比浏览器验收：输入两版本 → 配对对比 → 结果或样本不足提示。

const ADMIN = "http://localhost:5276";

test.describe("评测回归对比（W5-5）", () => {
  test("输入两版本点击配对对比，渲染统计结果", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/eval`);
    const card = page.locator("section.sb-card", { hasText: "回归对比" }).first();
    await expect(card).toBeVisible();

    // 默认已填 v1/v2，直接点击配对对比
    await expect(card.getByLabel("版本 A")).toHaveValue("sales/actor@v1");
    await card.getByRole("button", { name: "配对对比", exact: true }).click();

    // 两种合法结果：配对样本不足提示 或 统计指标格
    const insufficient = card.getByText(/配对样本不足/);
    const tiles = card.getByText("平均分差 (A-B)");
    await expect(insufficient.or(tiles)).toBeVisible({ timeout: 15_000 });
  });
});
