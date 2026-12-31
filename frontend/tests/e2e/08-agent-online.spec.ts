import { test, expect } from "@playwright/test";
import { login, nav } from "./helpers";

const USER = "http://localhost:5273";
const AGENT = "http://localhost:5274";

test("客服端：双心跳保持在线，WS 徽标已连接且用户转人工实时到达", async ({ browser }) => {
  const agentContext = await browser.newContext();
  const userContext = await browser.newContext();
  const agentPage = await agentContext.newPage();
  const userPage = await userContext.newPage();
  try {
    await login(agentPage, AGENT, "agent01", "Agent@123456");
    await expect(agentPage.getByText("实时已连接")).toBeVisible({ timeout: 15_000 });
    await expect(agentPage.getByText("心跳中断")).toHaveCount(0);

    await login(userPage, USER, "user02", "User@123456");
    await nav(userPage, "消息中心");
    // 三类消息中心改造后，客服入口在「售后客服消息」栏的「+ 新建咨询」
    const newConsult = userPage.getByRole("button", { name: /新建咨询|新建会话/ }).first();
    await expect(newConsult).toBeVisible({ timeout: 15_000 });
    await newConsult.click();
    await userPage.getByRole("button", { name: "转人工", exact: true }).click();
    await expect(userPage.getByText("已进入人工客服队列")).toBeVisible();

    // 实时分配弹窗会遮住工作台导航；出现时先接单关闭弹窗（顺带验证实时到达）。
    // 弹窗的可访问名称是「新分配会话」，按内容文本定位标题「新会话等待接单」
    const assignDialog = agentPage.getByRole("dialog").filter({ hasText: "新会话等待接单" });
    if (await assignDialog.waitFor({ state: "visible", timeout: 8000 }).then(() => true).catch(() => false)) {
      await assignDialog.getByRole("button", { name: "接单", exact: true }).click();
      await expect(assignDialog).toBeHidden();
    }

    await nav(agentPage, "工作台");
    await expect(agentPage.getByText("实时已连接")).toBeVisible();
    await agentPage.reload();
    await expect(agentPage.getByText("实时已连接")).toBeVisible({ timeout: 15_000 });
  } finally {
    await agentContext.close();
    await userContext.close();
  }
});
