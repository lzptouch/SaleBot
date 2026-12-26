import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

test("管理端：公告、知识、评测、合规、审计、隐私、配置、监控、报表、工具与运行态", async ({ page }) => {
  page.on("dialog", (dialog) => void dialog.accept());
  await login(page, "http://localhost:5276", "admin", "Admin@123456");

  await nav(page, "满意度");
  await expectText(page, "满意度汇总");
  await nav(page, "系统公告");
  await page.getByLabel("公告标题").fill(`浏览器公告 ${Date.now()}`);
  await page.getByLabel("公告内容").fill("四端浏览器联调验收公告");
  await clickButton(page, "提交");
  await expectText(page, "操作成功");
  await page.getByRole("button", { name: "撤回", exact: true }).first().click();

  await nav(page, "知识库");
  await page.getByLabel("文档标题").fill(`浏览器知识 ${Date.now()}`);
  await page.getByLabel("文档正文").fill("商品签收后 7 天内支持无理由退货。");
  await clickButton(page, "提交");
  await expectText(page, "操作成功");
  await page.getByLabel("查询内容").fill("退货");
  await clickButton(page, "搜索");
  await expectText(page, "检索完成");
  await page.getByRole("button", { name: "删除", exact: true }).last().click();
  // 外部 Kquery 未启动 Milvus 时删除会返回 502；SaleBot 应透传明确错误而非白屏。
  await expect(page.locator("body")).toContainText(/文档已删除|external RAG delete failed with HTTP 500/);

  await nav(page, "模型评测");
  await page.getByLabel("待评测答案").fill("商品支持 7 天无理由退货，具体以页面规则为准。");
  await clickButton(page, "提交评测");
  await expectText(page, "本次裁判结果");

  await nav(page, "合规复核");
  await page.getByLabel("待审查文本").fill("本方案只做需求分析，不承诺任何收益。");
  await clickButton(page, "立即审查");
  await expectText(page, "审查结果");

  await nav(page, "操作审计");
  await page.getByLabel("操作 action").fill("account.update");
  await clickButton(page, "刷新");
  await expectText(page, "审计统计");

  const csrf = (await page.context().cookies()).find((cookie) => cookie.name.startsWith("salebot_csrf"))?.value ?? "";
  const accountResponse = await page.request.post("http://localhost:5276/api/v1/admin/accounts", {
    headers: { "X-CSRF-Token": csrf, "X-Client-App": "admin" },
    data: { username: `privacy_${Date.now()}`, password: "Privacy@123456", roles: ["user"], primary_role: "user", display_name: "隐私验收用户" },
  });
  const accountBody = await accountResponse.json();
  const accountId = accountBody.data.id;
  await nav(page, "隐私请求");
  await page.getByLabel("账号 ID").fill(accountId);
  await clickButton(page, "导出隐私数据");
  await expectText(page, "隐私数据导出完成");
  await page.locator('input[autocomplete="off"]').fill(`ERASE:${accountId}`);
  await clickButton(page, "二次确认并清除");
  await expectText(page, "账号隐私数据已清除");

  await nav(page, "动态配置");
  await page.getByRole("button", { name: "编辑", exact: true }).first().click();
  await page.getByLabel("配置值").fill("dev");
  await clickButton(page, "保存配置");
  await expectText(page, "已更新");

  await nav(page, "实时监控");
  await expectText(page, "实时监控");
  const viewMessages = page.getByRole("button", { name: "查看消息", exact: true }).first();
  if (await viewMessages.count()) {
    await viewMessages.click();
    await expectText(page, "会话消息");
  }

  await nav(page, "运营报表");
  await clickButton(page, "导出 CSV");
  await expectText(page, "CSV 报表");

  await nav(page, "工具调试");
  await page.getByRole("button", { name: "调用", exact: true }).first().click();
  await clickButton(page, "执行工具");
  await expectText(page, "工具返回结果");
  await page.locator("tr").filter({ hasText: "text_stats" }).getByRole("button", { name: "调用" }).click();
  await clickButton(page, "执行工具");
  await expectText(page, "工具 text_stats 调用完成");
  await page.locator("tr").filter({ hasText: "product_search" }).getByRole("button", { name: "调用" }).click();
  await page.getByLabel("搜索关键词 q").fill("SaleBot");
  await clickButton(page, "执行工具");
  await expectText(page, "工具 product_search 调用完成");

  await nav(page, "系统运行态");
  await expectText(page, "系统运行态");
  await expectText(page, "队列状态");
});
