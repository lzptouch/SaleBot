import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// 收尾 P1 浏览器验收（W3-5 对账 / W3-6 退款自动化 / W3-7 看板切片）：
// 每一步截图，既验证功能也用于前端视觉走查。
const ADMIN = "http://localhost:5276";
const SHOT = "tests/e2e/screenshots";

test.describe("商城收尾 P1（W3-5/6/7）", () => {
  test.beforeEach(async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
  });

  test("看板类目切片：选择类目后指标切换", async ({ page }) => {
    await page.goto(`${ADMIN}/mall`);
    await expect(page.getByRole("heading", { name: "商城交易看板" })).toBeVisible();
    await expect(page.locator(".metric").first()).toBeVisible();
    await page.screenshot({ path: `${SHOT}/23-1-dashboard-full.png`, fullPage: true });

    // 选择第一个非空类目
    const select = page.getByLabel("类目切片");
    await expect(select).toBeVisible();
    const options = await select.locator("option").allTextContents();
    expect(options.length).toBeGreaterThan(1);
    await select.selectOption({ index: 1 });
    await expect(page.locator("text=类目切片视图")).toBeVisible();
    await page.screenshot({ path: `${SHOT}/23-2-dashboard-sliced.png`, fullPage: true });

    // 切回全量
    await select.selectOption("");
    await expect(page.locator("text=类目切片视图")).toBeHidden();
  });

  test("对账中心：导入差异 → 差异单列表 → 忽略核销", async ({ page }) => {
    await page.goto(`${ADMIN}/mall/operations`);
    await page.getByRole("button", { name: "对账中心", exact: true }).click();
    const panel = page.locator("section.sb-card", { hasText: "支付对账" }).first();
    await expect(panel).toBeVisible();
    await page.screenshot({ path: `${SHOT}/23-3-reconcile-empty.png` });

    // 粘贴两条对账记录（一条幽灵流水必产生差异单）
    const runId = Date.now();
    await panel.getByLabel("对账记录 JSON").fill(JSON.stringify([
      { txn_id: `BROWSER-GHOST-${runId}`, order_no: "NOPE", amount: 66, status: "success" },
      { txn_id: "", order_no: "NOPE2", amount: 1, status: "success" },
    ]));
    await page.getByRole("button", { name: "导入对账记录", exact: true }).click();
    await expect(panel).toContainText(/导入 2 条：匹配 \d+ · 新建差异 [1-9] · 跳过 \d+/, { timeout: 15_000 });
    await page.screenshot({ path: `${SHOT}/23-4-reconcile-imported.png` });

    // 忽略第一条差异单
    await panel.getByRole("button", { name: "忽略", exact: true }).first().click();
    await expect(panel).toContainText("已忽略", { timeout: 15_000 });
    await page.screenshot({ path: `${SHOT}/23-5-reconcile-resolved.png` });
  });

  test("退款自动化：开启规则并保存", async ({ page }) => {
    await page.goto(`${ADMIN}/mall/operations`);
    await page.getByRole("button", { name: "退款自动化", exact: true }).click();
    const panel = page.locator("section.sb-card", { hasText: "退款自动审批规则" }).first();
    await expect(panel).toBeVisible();
    await page.screenshot({ path: `${SHOT}/23-6-refund-auto-before.png` });

    await panel.getByLabel("自动审批开关").check();
    await panel.getByLabel("金额阈值").fill("88");
    await page.getByRole("button", { name: "保存规则", exact: true }).click();
    await expect(panel).toContainText("已保存：开启 · 阈值 ¥88", { timeout: 15_000 });
    await page.screenshot({ path: `${SHOT}/23-7-refund-auto-saved.png` });

    // 还原关闭，避免影响其他演示数据
    await panel.getByLabel("自动审批开关").uncheck();
    await page.getByRole("button", { name: "保存规则", exact: true }).click();
    await expect(panel).toContainText("已保存：关闭", { timeout: 15_000 });
  });
});
