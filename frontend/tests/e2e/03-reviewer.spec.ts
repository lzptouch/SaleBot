import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

test("审核员端：认领、改稿通过、抽样、历史与统计", async ({ page }) => {
  await login(page, "http://localhost:5275", "reviewer01", "Review@123456");
  await expectText(page, "待审核队列");
  await page.getByRole("link", { name: "审核", exact: true }).first().click();
  await expectText(page, "候选审核详情");
  await clickButton(page, "认领");
  await page.locator("textarea").first().fill("价格需要结合预算与使用人数确认，我先为您整理一版不含收益承诺的方案。");
  await clickButton(page, "通过并投递");
  await expectText(page, "候选已通过并投递");

  await nav(page, "自动通过与质检");
  await expectText(page, "自动通过记录");
  const sampleButton = page.getByRole("button", { name: "质量合格" }).first();
  if (await sampleButton.count()) {
    await sampleButton.click();
    await expectText(page, "已提交质检结论");
  }
  await nav(page, "审核历史");
  await expectText(page, "人工与自动审批");
  await nav(page, "审核统计");
  await expectText(page, "自动通过率");
  await nav(page, "个人资料");
  await expectText(page, "维护联系方式与登录密码");
});

test("审核员端：驳回候选必须填写原因", async ({ page, browser }) => {
  const userContext = await browser.newContext();
  const userPage = await userContext.newPage();
  await login(userPage, "http://localhost:5273", "user02", "User@123456");
  await userPage.goto("http://localhost:5273/sales");
  await userPage.locator("textarea").fill("这个价格还能再优惠吗");
  await clickButton(userPage, "发送");
  await expectText(userPage, "正在准备回复");
  await userContext.close();

  await login(page, "http://localhost:5275", "reviewer01", "Review@123456");
  await page.goto("http://localhost:5275/queue");
  await page.getByRole("link", { name: "审核", exact: true }).first().click();
  await clickButton(page, "认领");
  await page.locator('textarea[placeholder="请说明不合规或不适合发送的原因"]').fill("需要补充客户预算与使用场景");
  await clickButton(page, "驳回候选");
  await expectText(page, "候选已驳回");
});
