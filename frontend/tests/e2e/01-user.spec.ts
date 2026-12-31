import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

test("用户端：销售、客服、工单、资料全链路", async ({ page }) => {
  page.on("websocket", (socket) => {
    socket.on("framesent", (frame) => console.log("WS OUT", frame.payload));
    socket.on("framereceived", (frame) => console.log("WS IN", frame.payload));
  });
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  page.on("console", (message) => { if (message.type() === "error") console.log("CONSOLE", message.text()); });
  await login(page, "http://localhost:5273", "user01", "User@123456");
  await expectText(page, "消息中心");

  // 销售与客服已合并进「消息中心」，用页签按钮切换通道
  await nav(page, "消息中心");
  await page.locator(".msg-nav-sub", { hasText: "专属销售顾问" }).click();
  await page.locator("textarea").fill("你好");
  await clickButton(page, "发送");
  await expect(page.locator(".message-row").first()).toBeVisible();
  await expect(page.locator("body")).not.toContainText("发送失败");
  await page.locator("textarea").fill("这个方案多少钱");
  await clickButton(page, "发送");
  // 模型输出可能自动投递，也可能进入人工审核（出现“正在准备回复”），两者均为正常结果。
  await expect(page.locator(".message-list")).toContainText("这个方案多少钱");
  await expect(page.locator("body")).not.toContainText("发送失败");
  await clickButton(page, "转人工");
  await expectText(page, "已提交转人工申请");
  const helpful = page.getByRole("button", { name: "有帮助" }).first();
  if (await helpful.count()) {
    await helpful.click();
    await expectText(page, "感谢您的肯定");
  }

  await page.goto("http://localhost:5273/messages?tab=service");
  await page.getByRole("button", { name: /新建咨询/ }).click();
  await expect(page.locator("body")).toContainText("智能客服为您服务");
  await page.locator("textarea").pressSequentially("如何查询物流", { delay: 30 });
  await clickButton(page, "发送");
  await expectText(page, "物流");
  await page.getByLabel("选择图片").setInputFiles("tests/e2e/fixtures/order.png");
  await clickButton(page, "发送图片");
  await expect(page.locator(".message-bubble img").first()).toBeVisible({ timeout: 60_000 });
  await expectText(page, "SO20261212001");
  const manualButton = page.getByRole("button", { name: "转人工", exact: true });
  if (await manualButton.count()) {
    await manualButton.click();
  }
  await expect(page.locator("body")).toContainText(/已进入人工客服队列|取消转人工/);
  await clickButton(page, "结束会话");
  await expectText(page, "会话已结束");
  await page.getByRole("button", { name: "5 分" }).click();
  await clickButton(page, "提交评价");
  await expectText(page, "评价提交成功");

  await nav(page, "我的工单");
  await clickButton(page, "新建工单");
  await page.locator('input[placeholder="简要描述需要协助的问题"]').fill(`浏览器验收工单 ${Date.now()}`);
  await page.locator('textarea[placeholder="请提供订单号、问题现象及期望处理方式"]').fill("请协助核对订单与退货进度");
  await clickButton(page, "提交工单");
  await expectText(page, "工单创建成功");
  await page.locator('textarea[placeholder="补充问题信息或回复工作人员"]').fill("补充：已提交退货快递单号");
  await clickButton(page, "提交评论");
  await expectText(page, "评论已提交");

  await nav(page, "个人资料");
  await page.locator("input").first().fill("演示用户一");
  await clickButton(page, "保存资料");
  await expectText(page, "个人资料已保存");
  await page.getByRole("main").getByRole("button", { name: "退出登录", exact: true }).click();
  await expect(page).toHaveURL(/\/login/);
});
