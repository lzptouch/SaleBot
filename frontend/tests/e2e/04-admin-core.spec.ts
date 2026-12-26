import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

test("管理端：人员、角色、会话、候选与工单核心操作", async ({ page }) => {
  await login(page, "http://localhost:5276", "admin", "Admin@123456");
  await expectText(page, "运营总览");

  await nav(page, "人员管理");
  const username = `browser_${Date.now()}`;
  await page.getByLabel("登录名").fill(username);
  await page.getByLabel("显示名称").fill("浏览器测试用户");
  await page.getByLabel("初始密码").fill("Browser@123456");
  await page.getByLabel("邮箱").fill(`${username}@example.com`);
  await page.getByRole("combobox", { name: "角色", exact: true }).selectOption("user");
  await clickButton(page, "创建");
  await expectText(page, "操作成功");
  await page.getByRole("button", { name: "详情", exact: true }).first().click();
  await clickButton(page, "保存资料与角色");
  await expectText(page, "账号操作已完成");
  await clickButton(page, "停用");
  await expectText(page, "账号操作已完成");
  await clickButton(page, "启用");
  await clickButton(page, "重置密码");
  await expectText(page, "临时密码");
  await clickButton(page, "注销全部会话");

  await nav(page, "角色权限");
  const roleCode = `qa_${Date.now()}`;
  await page.getByLabel("角色编码").fill(roleCode);
  await page.getByLabel("角色名称").fill("浏览器质检角色");
  await page.getByLabel("角色说明").fill("用于浏览器验收");
  await clickButton(page, "提交");
  await expectText(page, "操作成功");
  await page.getByRole("button", { name: "配置权限", exact: true }).last().click();
  await page.locator('input[type="checkbox"]').first().click();
  await clickButton(page, "保存权限");
  await expect(page.getByRole("button", { name: "保存权限" })).toHaveCount(0);

  const agentsResponse = await page.request.get("http://localhost:5276/api/v1/admin/accounts?role=agent", { headers: { "X-Client-App": "admin" } });
  const agentsBody = await agentsResponse.json();
  const agentId = agentsBody.data.items[0].id;

  await nav(page, "客服会话");
  await expect(page.getByRole("heading", { name: "客服会话管理" })).toBeVisible();
  await expect(page.locator("tbody tr").filter({ hasText: "customer:" })).toHaveCount(0);
  await page.locator("tbody tr").filter({ hasText: "sess_" }).first().getByRole("button", { name: "详情", exact: true }).click();
  await page.locator('textarea[placeholder="输入将真实发送到当前会话的内容"]').fill("管理员浏览器代发消息");
  await clickButton(page, "发送消息");
  await expectText(page, "消息已发送");
  await page.locator('input[placeholder="acc_..."]').fill(agentId);
  await clickButton(page, "转接会话");
  await expectText(page, "会话已转接");
  await clickButton(page, "强制结束会话");
  await expectText(page, "会话已强制结束");

  const deliveredResponse = await page.request.get("http://localhost:5276/api/v1/admin/candidates?status=delivered", { headers: { "X-Client-App": "admin" } });
  const deliveredBody = await deliveredResponse.json();
  const deliveredId = deliveredBody.data[0].candidate_id;
  await nav(page, "候选审核");
  await page.locator("tbody tr").filter({ hasText: deliveredId }).getByRole("button", { name: "详情", exact: true }).click();
  await expectText(page, `候选详情 · ${deliveredId}`);
  await page.locator('textarea[placeholder="说明撤回已投递内容的原因"]').fill("浏览器验收撤回");
  await clickButton(page, "撤回已投递消息");
  await expectText(page, "候选消息已撤回");

  await nav(page, "工单管理");
  const ticketTitle = `浏览器管理员工单 ${Date.now()}`;
  await page.getByLabel("标题", { exact: true }).fill(ticketTitle);
  await page.getByLabel("问题描述").fill("由管理员在浏览器中创建并分派");
  await clickButton(page, "提交");
  await expectText(page, "操作成功");
  await page.locator("tbody tr").filter({ hasText: ticketTitle }).first().getByRole("button", { name: "详情", exact: true }).click();
  await page.getByLabel("分派给账号 ID").fill(agentId);
  await clickButton(page, "分派工单");
  await expectText(page, "工单已分派");
  await page.getByLabel("新增评论").fill("管理员浏览器验收评论");
  await clickButton(page, "添加评论");
  await expectText(page, "评论已添加");

  await nav(page, "个人资料");
  await expectText(page, "维护管理员联系方式与登录密码");
});

test("管理端：排队分配与记忆查询页面可达", async ({ page }) => {
  await login(page, "http://localhost:5276", "admin", "Admin@123456");
  await nav(page, "排队分配");
  await expect(page.getByRole("heading", { name: "分配管理" })).toBeVisible();
  await nav(page, "记忆查询");
  await expect(page.getByRole("heading", { name: "记忆查询" })).toBeVisible();
});
