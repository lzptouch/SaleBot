import { expect, request as apiRequest, test, type APIRequestContext } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

async function loginApi(api: APIRequestContext, identifier: string, password: string) {
  const response = await api.post("/api/v1/auth/login", { data: { identifier, password } });
  expect(response.ok()).toBeTruthy();
  const state = await api.storageState();
  return state.cookies.find((cookie) => cookie.name.startsWith("salebot_csrf"))?.value ?? "";
}

async function prepareAssignedTask() {
  const api = await apiRequest.newContext({ baseURL: "http://localhost:5274", extraHTTPHeaders: { "X-Client-App": "agent" } });
  try {
    let csrf = await loginApi(api, "agent01", "Agent@123456");
    await api.post("/api/v1/agent/presence", { headers: { "X-CSRF-Token": csrf }, data: { online: false } });
    csrf = await loginApi(api, "agent02", "Agent@123456");
    await api.post("/api/v1/agent/presence", { headers: { "X-CSRF-Token": csrf }, data: { online: true } });
    csrf = await loginApi(api, "user02", "User@123456");
    const sessionResponse = await api.post("/api/v1/user/service/sessions", { headers: { "X-CSRF-Token": csrf }, data: {} });
    const session = (await sessionResponse.json()).data;
    await api.post(`/api/v1/user/service/sessions/${session.id}/messages`, {
      headers: { "X-CSRF-Token": csrf },
      data: { text: "我要投诉，请人工处理" },
    });
  } finally {
    await api.dispose();
  }
}

test("客服端：接入、回复、结束、排队、工单、绩效与资料", async ({ page }) => {
  await prepareAssignedTask();
  await login(page, "http://localhost:5274", "agent02", "Agent@123456");
  await expectText(page, "会话工作台");
  const activeTab = page.getByRole("button", { name: "进行中", exact: true });
  await activeTab.click();
  let task = page.locator("button.task-item").first();
  if (!(await task.count())) {
    await page.getByRole("button", { name: "待接入", exact: true }).click();
    task = page.locator("button.task-item").first();
  }
  await expect(task).toBeVisible();
  await task.click();
  const accept = page.getByRole("button", { name: "接入任务", exact: true });
  const replyBox = page.locator('textarea[placeholder="输入回复内容，或点击上方快捷回复直接发送"]');
  await expect(accept.or(replyBox)).toBeVisible();
  if (await accept.isVisible()) {
    await accept.click();
    await expectText(page, "接入成功");
  }
  await expect(replyBox).toBeVisible();
  await replyBox.fill("您好，我是人工客服，我来继续处理您的问题。");
  await clickButton(page, "发送回复");
  await expectText(page, "您好，我是人工客服");
  await page.locator('input[placeholder="例如：订单问题已解决"]').fill("浏览器验收：问题已处理");
  await clickButton(page, "结束任务");
  await expectText(page, "任务已结束");

  await nav(page, "排队");
  await expectText(page, "排队与客服状态");
  await expectText(page, "客服在线情况");
  await nav(page, "工单");
  const ticket = page.locator("button.ticket-select").first();
  if (await ticket.count()) {
    await ticket.click();
    await page.locator('textarea[placeholder="记录处理过程，或向客户说明进度"]').fill("客服浏览器验收评论");
    await clickButton(page, "提交评论");
    await expectText(page, "评论已提交");
  }
  await nav(page, "绩效");
  await expectText(page, "我的绩效");
  await nav(page, "资料");
  await expectText(page, "个人资料与状态");
  await expectText(page, "agent02");
});
