import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

const USER = "http://localhost:5273";
const ADMIN = "http://localhost:5276";

test("商品销售对话阶段可推进，且管理端 CSV 导出可真实下载", async ({ page }) => {
  await login(page, USER, "user02", "User@123456");
  await nav(page, "消息中心");
  await page.goto(`${USER}/messages?tab=promotion&view=sales`);
  await expect(page.locator(".message-composer textarea").first()).toBeVisible();
  const question = `我们 20 人团队预算 2000 元，专业版多少钱？${Date.now()}`;
  await page.locator(".message-composer textarea").first().fill(question);
  await clickButton(page, "发送");
  await expect(page.locator(".message-list")).toContainText("我们 20 人团队预算 2000 元");
  const state = await page.evaluate(async () => {
    const me = await fetch("/api/v1/auth/me", { headers: { "X-Client-App": "user" } }).then((r) => r.json());
    const threadId = `customer:${me.data.account.id}`;
    return fetch(`/api/v1/user/sales/threads/${encodeURIComponent(threadId)}/state`, { headers: { "X-Client-App": "user" } }).then((r) => r.json());
  });
  expect(["TRUST_BUILDING", "INITIAL_CONVERSION", "VALUE_EXPANSION", "HIGH_STAKES"]).toContain(state.data.phase);

  await login(page, ADMIN, "admin", "Admin@123456");
  await nav(page, "运营报表");
  const downloadPromise = page.waitForEvent("download");
  await clickButton(page, "导出 CSV");
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toBe("salebot-report.csv");
  await expectText(page, "CSV 报表已下载");
});

test("管理端补操作入口可用，普通用户 WS 越权与图像 SSRF 被拦截", async ({ page }) => {
  await login(page, USER, "user01", "User@123456");
  const wsResult = await page.evaluate(() => new Promise<string[]>((resolve) => {
    const messages: string[] = [];
    const ws = new WebSocket(`ws://${window.location.host}/ws?app=user`);
    ws.onmessage = (event) => {
      const frame = JSON.parse(event.data);
      if (frame.type === "ready") {
        ws.send(JSON.stringify({ type: "agent.accept", domain: "service", data: {}, ref: { task_id: "ho_fake" } }));
        ws.send(JSON.stringify({ type: "review.claim", domain: "review", data: {}, ref: { candidate_id: "cand_fake" } }));
      } else if (frame.type === "error") {
        messages.push(frame.data?.code ?? "");
        if (messages.length === 2) {
          ws.close();
          resolve(messages);
        }
      }
    };
    ws.onclose = () => resolve(messages);
  }));
  expect(wsResult).toEqual(["FORBIDDEN", "FORBIDDEN"]);

  const csrf = await page.evaluate(() => document.cookie.split("; ").find((c) => c.startsWith("salebot_csrf_user="))?.split("=")[1] ?? "");
  const ssrf = await page.request.post(`${USER}/api/v1/user/images/analyze-url`, {
    headers: { "X-Client-App": "user", "X-CSRF-Token": csrf },
    data: { image_urls: ["http://127.0.0.1:8100/health"] },
  });
  expect(ssrf.status()).toBe(422);
  expect((await ssrf.json()).code).toBe("IMAGE_URL_FORBIDDEN");

  await login(page, ADMIN, "admin", "Admin@123456");
  await nav(page, "运行监控");
  await page.getByLabel("缓存前缀").fill("smoke");
  await clickButton(page, "清理结果缓存");
  await expectText(page, "图像缓存已清理");

  await nav(page, "客服会话");
  const detailButton = page.locator("tbody tr").filter({ hasText: "sess_" }).first().getByRole("button", { name: "详情", exact: true });
  if (await detailButton.count()) {
    await detailButton.click();
    await expect(page.getByRole("button", { name: "交还 AI", exact: true })).toBeVisible();
  }
});
