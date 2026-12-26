import { expect, test } from "@playwright/test";
import { expectText, login, nav } from "./helpers";

test("同一浏览器可同时登录管理端与用户端，会话互不覆盖", async ({ page, context }) => {
  await login(page, "http://localhost:5276", "admin", "Admin@123456");
  await expectText(page, "SaleBot 管理台");

  await page.goto("http://localhost:5273/login");
  await login(page, "http://localhost:5273", "user01", "User@123456");
  await expectText(page, "SaleBot 用户中心");

  const names = (await context.cookies()).map((cookie) => cookie.name);
  expect(names).toContain("salebot_sid_admin");
  expect(names).toContain("salebot_sid_user");

  await page.goto("http://localhost:5276/dashboard");
  await expectText(page, "SaleBot 管理台");
  await nav(page, "人员管理");
  await expectText(page, "人员");
});
