import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// W4-5 解析质量看板浏览器验收：监控页「解析质量」卡片指标与缺失率表渲染。

const ADMIN = "http://localhost:5276";

test.describe("图像解析质量看板（W4-5）", () => {
  test("监控页渲染质量指标卡与字段缺失率表", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/image-monitor`);
    await expect(page.getByRole("heading", { name: "图像运行监控" })).toBeVisible();
    const card = page.locator("section.sb-card", { hasText: "解析质量" }).first();
    await expect(card).toBeVisible();

    // 四指标卡（「低置信率」与场景表头同名，取第一个匹配）
    for (const label of ["低置信率", "平均置信度", "置信度覆盖", "统计样本"]) {
      await expect(card.getByText(label, { exact: true }).first()).toBeVisible();
    }
    // 字段缺失率表头与至少一个关键字段行
    await expect(card.getByRole("columnheader", { name: "关键字段" })).toBeVisible();
    await expect(card.getByRole("columnheader", { name: "缺失率" })).toBeVisible();
    await expect(card.getByRole("cell", { name: "order_no", exact: true })).toBeVisible();
    // 按场景切片表（有样本时渲染表头）
    await expect(card.getByRole("columnheader", { name: "低置信率" })).toBeVisible();
  });
});
