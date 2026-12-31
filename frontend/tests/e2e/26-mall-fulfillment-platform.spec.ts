import { expect, test } from "@playwright/test";
import { login } from "./helpers";

// 阶段 5/6 浏览器冒烟：管理端履约与平台配置页、用户端通知绑定入口。
const USER = "http://localhost:5273";
const ADMIN = "http://localhost:5276";
const SHOT = "tests/e2e/screenshots";

test.describe("阶段 5/6：履约与平台配置页面", () => {
  test.beforeEach(async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 960 });
  });

  test("管理端：履约与自提页签渲染", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/mall/fulfillment`);
    await expect(page.getByRole("heading", { name: "履约与自提" })).toBeVisible();
    await expect(page.getByText("运费模板", { exact: true }).first()).toBeVisible();
    await expect(page.locator("body")).toContainText("地区规则格式");
    await page.screenshot({ path: `${SHOT}/26-01-admin-fulfillment-freight.png`, fullPage: true });
    for (const tab of ["快递公司", "自提门店与核销员", "核销台", "面单与打印", "退款流水"]) {
      await page.getByRole("button", { name: tab, exact: true }).click();
      await expect(page.locator("body")).not.toContainText("加载失败");
    }
    await page.getByRole("button", { name: "面单与打印", exact: true }).click();
    await expect(page.locator("body")).toContainText("云打印机");
    await page.screenshot({ path: `${SHOT}/26-02-admin-fulfillment-printing.png`, fullPage: true });
  });

  test("管理端：平台配置、统计、任务与导出页签渲染", async ({ page }) => {
    await login(page, ADMIN, "admin", "Admin@123456");
    await page.goto(`${ADMIN}/mall/platform`);
    await expect(page.getByRole("heading", { name: "平台配置与任务" })).toBeVisible();
    await expect(page.locator("body")).toContainText("站点名称");
    await page.getByRole("button", { name: "短信", exact: true }).click();
    await expect(page.locator("body")).toContainText("短信服务配置");
    await expect(page.locator("body")).toContainText("测试发送与发送记录");
    await page.getByRole("button", { name: "运营统计", exact: true }).click();
    await expect(page.locator("body")).toContainText("运营统计（近 30 天）");
    await page.getByRole("button", { name: "定时任务与缓存", exact: true }).click();
    await expect(page.locator("body")).toContainText("定时任务（白名单 handler）");
    await page.getByRole("button", { name: "日志与导出", exact: true }).click();
    await expect(page.locator("body")).toContainText("导出中心");
    await page.screenshot({ path: `${SHOT}/26-03-admin-platform-logs.png`, fullPage: true });
  });

  test("用户端：会员页通知与绑定入口", async ({ page }) => {
    await login(page, USER, "user01", "User@123456");
    await page.goto(`${USER}/mall/member`);
    await expect(page.locator("body")).toContainText("短信验证码与微信绑定");
    await expect(page.locator("body")).toContainText("发送验证码");
    await expect(page.locator("body")).toContainText("绑定小程序");
    await page.screenshot({ path: `${SHOT}/26-04-user-member-binding.png`, fullPage: true });
  });

  test("用户端：搜索、退款售后、自提门店与内容路由可达", async ({ page }) => {
    await login(page, USER, "user01", "User@123456");
    await page.goto(`${USER}/mall`);
    await page.getByLabel("搜索商品").fill("SaleBot");
    await page.getByRole("button", { name: "搜索", exact: true }).click();
    await expect(page).toHaveURL(/\/mall\?q=SaleBot/);
    await page.goto(`${USER}/mall/refunds`);
    await expect(page.getByRole("heading", { name: "退款与售后" })).toBeVisible();
    await page.goto(`${USER}/mall/selffetch/shops`);
    await expect(page.getByRole("heading", { name: "自提门店" })).toBeVisible();
    await page.goto(`${USER}/mall/articles`);
    await expect(page.locator("body")).toContainText("文章资讯");
    await page.goto(`${USER}/mall/live`);
    await expect(page.locator("body")).toContainText("直播间");
    await page.goto(`${USER}/mall/policy/service`);
    await expect(page.locator("body")).toContainText("服务政策");
    await expect(page.locator(".sb-spinner")).toHaveCount(0);
    await expect(page.locator("body")).toContainText("服务条款");
    await expect(page.locator("body")).not.toContainText("政策不存在");
    await page.screenshot({ path: `${SHOT}/26-05-user-content-policy.png`, fullPage: true });
  });
});
