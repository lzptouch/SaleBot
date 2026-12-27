import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// W5-4 评测线上采样浏览器验收：导入采样 → 待复核列表（脱敏标记）→ 复核入集。
// 前置：backend 运行于 8102（SALEBOT_API_TARGET 指向），admin-web dev server 启动。

const ADMIN = "http://localhost:5276";

test.describe("评测线上采样（W5-4）", () => {
  test.beforeEach(async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
  });

  test("导入采样 → 待复核（脱敏）→ 复核入集进入评测用例", async ({ page }) => {
    await page.goto(`${ADMIN}/eval`);
    await expect(page.getByRole("heading", { name: "模型评测" })).toBeVisible();
    const card = page.locator("section.sb-card", { hasText: "线上采样" }).first();
    await expect(card).toBeVisible();

    // 选客服域并导入（真实后端抽样 + 脱敏）
    await card.getByLabel("采样域").selectOption("service");
    await card.getByRole("button", { name: "导入采样", exact: true }).click();
    await expect(card).toContainText("已脱敏", { timeout: 20_000 });

    // 待复核行出现：点首个「复核入集」展开编辑
    await card.getByRole("button", { name: "复核入集", exact: true }).first().click();
    const keywordsInput = card.getByPlaceholder("期望关键词（逗号分隔，可选）");
    const rubricInput = card.getByPlaceholder("评分要点 rubric（可选）");
    await expect(keywordsInput).toBeVisible();
    await keywordsInput.fill("订单，核实");
    await rubricInput.fill("先安抚情绪，再核实订单信息，不承诺超出政策的时限");

    // 确认入集：行从待复核消失，且评测用例表包含新用例
    await card.getByRole("button", { name: "确认入集", exact: true }).click();
    await expect(card).toContainText("已复核入集", { timeout: 15_000 });
    await expect(card.getByRole("button", { name: "确认入集" })).toHaveCount(0);
    // 用例表（含「期望关键词」表头的卡片）包含 online_ 前缀用例
    const casesCard = page.locator("section.sb-card", { hasText: "期望关键词" }).first();
    await expect(casesCard).toContainText("online_service_", { timeout: 15_000 });
  });
});
