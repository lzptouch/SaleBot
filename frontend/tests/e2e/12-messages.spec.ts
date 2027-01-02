import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

const USER_BASE = "http://localhost:5273";

test("用户端消息中心：三类会话布局 + 热销推荐与销售会话", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, USER_BASE, "user01", "User@123456");

  await nav(page, "消息中心");
  await expect(page).toHaveURL(/\/messages/);
  await expectText(page, "系统消息");
  await expectText(page, "优惠大促与销售");
  await expectText(page, "优惠活动");
  await expectText(page, "专属销售顾问");
  await expectText(page, "售后客服消息");

  // 优惠活动：展示每日热销榜与商品跳转
  await page.locator(".msg-nav-sub", { hasText: "优惠活动" }).click();
  await expect(page).toHaveURL(/tab=promotion&view=campaigns|tab=promotion/);
  await expectText(page, "热销榜");
  const hotLink = page.locator('.msg-hot-board a[href*="/mall/products/"]').first();
  if (await hotLink.isVisible().catch(() => false)) {
    await hotLink.click();
    await expect(page).toHaveURL(/\/mall\/products\//);
  }

  // 专属销售顾问：嵌入模式渲染聊天窗并发送消息
  await page.goto(`${USER_BASE}/messages?tab=promotion&view=sales`);
  await expect(page.locator(".message-composer textarea").first()).toBeVisible();
  await page.locator(".message-composer textarea").first().fill("三类消息中心验收消息");
  await clickButton(page, "发送");
  await expectText(page, "三类消息中心验收消息");

  // 售后客服消息：会话列表或空态 + 新建咨询入口
  await page.goto(`${USER_BASE}/messages?tab=service`);
  await expectText(page, "售后会话");
});

test("用户端消息中心：系统消息全部已读与旧链接兼容", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, USER_BASE, "user01", "User@123456");

  await page.goto(`${USER_BASE}/messages?tab=system`);
  await expectText(page, "系统消息");
  const readAll = page.getByRole("button", { name: "全部已读" });
  if (await readAll.isEnabled().catch(() => false)) {
    await readAll.click();
    await expect(readAll).toBeDisabled();
  }

  // 旧 ?tab=sales 自动重定向到优惠大促与销售
  await page.goto(`${USER_BASE}/messages?tab=sales`);
  await expect(page).toHaveURL(/tab=promotion/);
});

test("用户端旧路由重定向：/sales 与 /service 统一进入消息中心", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, USER_BASE, "user01", "User@123456");

  await page.goto(`${USER_BASE}/sales`);
  await expect(page).toHaveURL(/\/messages\?.*tab=promotion.*view=sales/);
  await expectText(page, "销售顾问");
  await expect(page.locator(".message-composer textarea").first()).toBeVisible();

  await page.goto(`${USER_BASE}/service`);
  await expect(page).toHaveURL(/\/messages\?.*tab=service/);
  await expectText(page, "售后客服消息");
});
