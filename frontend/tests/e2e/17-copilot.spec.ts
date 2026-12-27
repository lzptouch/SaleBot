import { expect, test } from "@playwright/test";
import { execSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { login } from "./helpers";

// W2-5/W6-6 坐席 Copilot 浏览器验收：真实点击「生成智能建议」→ 建议条展示 →
// 展开引用 → 插入输入框。GET 轮询经 page.route 打桩（本机 LLM 上游欠费，
// 打桩保证 happy-path 确定性；错误路径由后端 pytest 覆盖）。

const AGENT = "http://localhost:5274";

test.describe("坐席 Copilot 智能建议（W2-5/W6-6）", () => {
  test.beforeAll(() => {
    // 前置数据：归属 agent01 的已接入客服会话 + 转人工任务（幂等）
    execSync("cd ../backend && PYTHONPATH=. .venv/bin/python ../frontend/tests/e2e/fixtures/copilot_fixture.py", { stdio: "pipe" });
  });

  test("生成建议 → 展示 → 展开引用 → 插入输入框", async ({ page }) => {
    const sessionId = readFileSync("/tmp/copilot_session_id.txt", "utf-8").trim();

    // 打桩 GET 轮询：POST 真实触发后台生成（将失败），首次轮询返回 ok 建议
    let getCalls = 0;
    await page.route("**/agent/sessions/*/suggest", async (route) => {
      if (route.request().method() === "GET") {
        getCalls += 1;
        await route.fulfill({
          status: 200,
          contentType: "application/json",
          body: JSON.stringify({
            code: 1,
            message: "ok",
            data: {
              status: "ok",
              session_id: sessionId,
              suggestion_id: "sug-browser-ut",
              text: "您好，您的订单已在加急出库，预计今天傍晚发出，单号生成后第一时间同步给您。",
              citations: [{ title: "发货时效说明", url: "" }, { title: "物流政策", url: "" }],
              model: "stub",
              created_at: new Date().toISOString(),
            },
          }),
        });
        return;
      }
      await route.continue();
    });

    await login(page, AGENT, "agent01", "Agent@123456");
    await page.goto(`${AGENT}/inbox`);
    // 切到「进行中」页签并选中预置任务
    await page.getByRole("button", { name: "进行中", exact: true }).click();
    const taskRow = page.locator(".task-item", { hasText: "browser_test" }).first();
    await expect(taskRow).toBeVisible();
    await taskRow.click();
    await expect(page.getByRole("heading", { name: /客服会话/ })).toBeVisible();

    // 点击「生成智能建议」
    await page.getByRole("button", { name: "生成智能建议", exact: true }).click();

    // 建议条渲染（打桩返回）
    const bar = page.locator(".copilot-bar");
    await expect(bar).toContainText("智能建议");
    await expect(bar).toContainText("加急出库");
    await expect(getCalls).toBeGreaterThan(0);

    // 展开引用来源
    await page.getByRole("button", { name: /引用来源（2）/ }).click();
    await expect(bar).toContainText("发货时效说明");
    await expect(bar).toContainText("物流政策");

    // 插入输入框：textarea 获得建议文本
    await page.getByRole("button", { name: "插入输入框", exact: true }).click();
    const textarea = page.locator("textarea").first();
    await expect(textarea).toHaveValue(/加急出库/);

    // 编辑后可发送（发送是真实点击，走真实后端；发送后草稿清空）
    await page.getByRole("button", { name: "发送回复", exact: true }).click();
    await expect(textarea).toHaveValue("");
  });
});
