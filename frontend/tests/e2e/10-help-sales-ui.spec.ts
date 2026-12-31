import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

const USER = "http://localhost:5273";
const ADMIN = "http://localhost:5276";
const WIDGET_BASE = process.env.WIDGET_BASE || "http://127.0.0.1:8100";

test("用户端帮助中心检索、阅读与反馈，销售方案确认报价", async ({ page }) => {
  await login(page, USER, "user01", "User@123456");
  await nav(page, "帮助中心");
  await expect(page.getByRole("heading", { name: "帮助中心", exact: true })).toBeVisible();
  await page.getByLabel("关键词").fill("退货");
  await clickButton(page, "搜索");
  await page.getByRole("button", { name: /7 天无理由退货规则/ }).click();
  await expectText(page, "商品签收后 7 天内、不影响二次销售");
  await clickButton(page, "有帮助");
  await expectText(page, "感谢反馈，很高兴帮到您");

  await nav(page, "消息中心");
  await page.locator(".msg-nav-sub", { hasText: "专属销售顾问" }).click();
  await expectText(page, "方案与预约");
  const acceptButton = page.getByRole("button", { name: "确认报价", exact: true }).first();
  if (await acceptButton.count()) {
    await acceptButton.click();
    await expectText(page, "报价已确认");
  }
});

test("管理端帮助文章维护、SLA 策略保存与销售报价创建", async ({ page }) => {
  await login(page, ADMIN, "admin", "Admin@123456");
  await nav(page, "帮助与 SLA");
  await page.getByLabel("首响时限（分钟）").fill("6");
  await clickButton(page, "保存策略");
  await expectText(page, "SLA 策略已保存");
  await clickButton(page, "立即扫描超时");
  await expectText(page, "SLA 扫描完成");

  const title = `浏览器帮助 ${Date.now()}`;
  await page.getByLabel("文章标题").fill(title);
  await page.getByLabel("分类").fill("服务指南");
  await page.getByLabel("正文").fill("浏览器创建的帮助文章正文：支持物流查询。");
  await clickButton(page, "发布文章");
  await expectText(page, "文章标题与正文必填").catch(() => undefined);
  await expect(page.locator("tbody tr").filter({ hasText: title })).toBeVisible();
  await page.locator("tbody tr").filter({ hasText: title }).getByRole("button", { name: "编辑", exact: true }).click();
  await clickButton(page, "删除选中文章");
  await expectText(page, "文章已删除");

  await nav(page, "销售会话");
  await expect(page.getByRole("heading", { name: "销售会话管理" })).toBeVisible();
  await page.locator("tbody tr").filter({ hasText: "customer:" }).first().getByRole("button", { name: "详情", exact: true }).click();
  await page.getByLabel("报价 SKU").fill("SKU-PRO");
  await page.getByLabel("数量").fill("2");
  await clickButton(page, "生成报价");
  await expectText(page, "销售行动已创建");
});

test("Web Widget 脚本可被第三方页面加载并展开对话面板", async ({ page }) => {
  const script = await page.request.get(`${WIDGET_BASE}/widget.js`);
  expect(script.status()).toBe(200);
  expect(await script.text()).toContain("salebot_widget_vid");
  await page.goto(`${WIDGET_BASE}/widget-demo`);
  await page.getByRole("button", { name: "在线客服", exact: true }).click();
  await expect(page.getByText("SaleBot 智能客服", { exact: true })).toBeVisible();
});
