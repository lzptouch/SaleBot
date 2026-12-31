import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// 阶段 4 浏览器验收：分销中心 / 提现申请与后台分销、提现审核。
const USER = "http://localhost:5273";
const ADMIN = "http://localhost:5276";
const SHOT = "tests/e2e/screenshots";

test.describe("阶段 4：分销与提现", () => {
  test.beforeEach(async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 960 });
  });

  test("用户端：分销中心概览、团队与账单展示", async ({ page }) => {
    await login(page, USER, "user01", "User@123456");
    await page.goto(`${USER}/mall/distribution`);
    await expect(page.getByRole("heading", { name: "分销中心" })).toBeVisible();
    await expect(page.locator("body")).toContainText("我的分销资格");
    await expect(page.locator("body")).toContainText("邀请码");
    await expect(page.locator("body")).toContainText("收益概览");
    await page.screenshot({ path: `${SHOT}/25-01-user-distribution-overview.png`, fullPage: true });

    await page.getByRole("button", { name: "我的团队" }).click();
    await expect(page.locator("body")).toContainText("我的团队");
    await page.screenshot({ path: `${SHOT}/25-02-user-distribution-team.png`, fullPage: true });

    await page.getByRole("button", { name: "分销订单/佣金" }).click();
    await expect(page.locator("body")).toContainText("分销订单与佣金明细");
    await page.screenshot({ path: `${SHOT}/25-03-user-distribution-commissions.png`, fullPage: true });

    await page.getByRole("button", { name: "月账单" }).click();
    await expect(page.locator("body")).toContainText("月账单");
    await page.screenshot({ path: `${SHOT}/25-04-user-distribution-bills.png`, fullPage: true });

    await page.getByRole("button", { name: "推广邀请" }).click();
    await expect(page.locator("body")).toContainText("推广邀请");
    await page.screenshot({ path: `${SHOT}/25-05-user-distribution-poster.png`, fullPage: true });
  });

  test("用户端：保存加密提现账户并申请提现，后台审核出款", async ({ page, browser }) => {
    const runId = Date.now();
    await login(page, USER, "user02", "User@123456");
    await page.goto(`${USER}/mall/withdraw`);
    await expect(page.getByRole("heading", { name: "余额提现" })).toBeVisible();
    await page.getByRole("button", { name: "保存账户" }).click();
    // 未填账户信息时表单应有错误提示，不消默认数据
    await page.getByPlaceholder("姓名 / 账号 / 手机号").fill(`E2E测试账户 ${runId}`);
    await page.getByRole("button", { name: "保存账户" }).click();
    await expect(page.locator("body")).toContainText("提现账户已保存");
    await expect(page.locator("body")).toContainText("****");
    await expect(page.locator("body")).not.toContainText(`E2E测试账户 ${runId}`);

    await page.getByPlaceholder(/最低/).fill("20");
    await page.locator('input[type="password"]').last().fill("123456");
    await page.getByRole("button", { name: "提交提现申请" }).click();
    await expect(page.locator("body")).toContainText("提现申请已提交");
    await expect(page.locator("body")).toContainText("待审核");
    await page.screenshot({ path: `${SHOT}/25-06-user-withdraw-applied.png`, fullPage: true });

    const adminPage = await browser.newPage();
    await login(adminPage, ADMIN, "admin", "Admin@123456");
    await adminPage.goto(`${ADMIN}/mall/assets`);
    await adminPage.getByRole("button", { name: "提现审核", exact: true }).click();
    const panel = adminPage.locator("section.sb-card", { hasText: "提现申请" }).first();
    await expect(panel).toBeVisible();
    const item = panel.locator(".app-list-item", { hasText: "¥20.00" }).first();
    await expect(item).toBeVisible();
    const note = item.locator("textarea");
    await note.fill("E2E审核通过并打款");
    await item.getByRole("button", { name: "通过", exact: true }).click();
    await expect(adminPage.locator("body")).toContainText("提现已审核通过");
    await item.getByRole("button", { name: "开始出款", exact: true }).click();
    await expect(adminPage.locator("body")).toContainText("已开始出款处理");
    await note.fill("E2E打款完成");
    await item.getByRole("button", { name: "确认打款", exact: true }).click();
    await expect(adminPage.locator("body")).toContainText("提现已完成出款");
    await adminPage.screenshot({ path: `${SHOT}/25-07-admin-withdraw-paid.png`, fullPage: true });
    const [withdrawDownload] = await Promise.all([
      adminPage.waitForEvent("download"),
      adminPage.getByRole("button", { name: "导出 CSV", exact: true }).click(),
    ]);
    expect(withdrawDownload.suggestedFilename()).toContain("mall-withdrawals");

    await page.reload();
    await expect(page.locator("body")).toContainText("已到账");
    await page.screenshot({ path: `${SHOT}/25-08-user-withdraw-paid.png`, fullPage: true });
    await adminPage.close();
  });

  test("后台：分销设置、等级、商品与佣金记录", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/mall/distribution`);
    await expect(page.getByRole("heading", { name: "分销管理" })).toBeVisible();
    await page.screenshot({ path: `${SHOT}/25-09-admin-distribution-applications.png`, fullPage: true });

    await page.getByRole("button", { name: "分销设置", exact: true }).click();
    await expect(page.getByText("启用分销（默认关闭，合规开关）")).toBeVisible();
    await page.screenshot({ path: `${SHOT}/25-10-admin-distribution-settings.png`, fullPage: true });

    // 等级：创建一个临时等级并清理
    const levelNo = 100 + Math.floor(Math.random() * 800);
    const levelName = `E2E等级-${Date.now()}`;
    await page.getByRole("button", { name: "分销等级", exact: true }).click();
    await page.getByLabel("等级名称").fill(levelName);
    await page.getByLabel("等级序号").fill(String(levelNo));
    await page.getByRole("button", { name: "保存等级", exact: true }).click();
    await expect(page.locator("body")).toContainText("分销等级已保存");
    await expect(page.locator("body")).toContainText(levelName);
    await page.screenshot({ path: `${SHOT}/25-11-admin-distribution-levels.png`, fullPage: true });
    const row = page.locator("tr", { hasText: levelName });
    await row.getByRole("button", { name: "删除", exact: true }).click();
    await expect(page.locator("body")).toContainText("等级已删除");

    // 商品：使用现有商品 ID 保存分销配置
    const products = await page.request.get(`${ADMIN}/api/v1/admin/mall/products?page_size=1`, {
      headers: { "x-client-app": "admin" },
    });
    const productBody = await products.json();
    const productId = productBody?.data?.items?.[0]?.id;
    expect(productId, "需要至少一个演示商品").toBeTruthy();
    await page.getByRole("button", { name: "分销商品", exact: true }).click();
    await page.getByLabel("商品 ID").fill(productId);
    await page.getByLabel(/商品佣金比例/).fill("0.1");
    await page.getByRole("button", { name: "保存分销商品", exact: true }).click();
    await expect(page.locator("body")).toContainText("分销商品已保存");
    await page.screenshot({ path: `${SHOT}/25-12-admin-distribution-goods.png`, fullPage: true });

    await page.getByRole("button", { name: "佣金记录", exact: true }).click();
    await expect(page.locator("body")).toContainText("佣金记录");
    await expect(page.locator("body")).toContainText("已结算");
    await page.getByRole("button", { name: "立即结算", exact: true }).click();
    await expect(page.locator("body")).toContainText("结算完成");
    await page.screenshot({ path: `${SHOT}/25-13-admin-distribution-commissions.png`, fullPage: true });
    const [commissionDownload] = await Promise.all([
      page.waitForEvent("download"),
      page.getByRole("button", { name: "导出 CSV", exact: true }).click(),
    ]);
    expect(commissionDownload.suggestedFilename()).toContain("mall-distribution-commissions");

    await page.getByRole("button", { name: "分销会员", exact: true }).click();
    await expect(page.locator("body")).toContainText("分销会员");
    await expect(page.locator("body")).toContainText("user01");
    await page.screenshot({ path: `${SHOT}/25-14-admin-distribution-members.png`, fullPage: true });
  });
});
