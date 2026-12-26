import { expect, type Page } from "@playwright/test";
import { generateSync } from "otplib";
import { readFileSync, writeFileSync, existsSync } from "node:fs";
import { resolve } from "node:path";

const SECRETS_FILE = resolve(__dirname, ".mfa-secrets.json");

function readSecrets(): Record<string, string> {
  return existsSync(SECRETS_FILE) ? JSON.parse(readFileSync(SECRETS_FILE, "utf8")) : {};
}

function saveSecret(identifier: string, secret: string) {
  writeFileSync(SECRETS_FILE, JSON.stringify({ ...readSecrets(), [identifier]: secret }, null, 2));
}

export async function login(page: Page, base: string, identifier: string, password: string) {
  await page.goto(`${base}/login`);
  await page.locator("input").first().fill(identifier);
  await page.locator('input[type="password"]').fill(password);
  await page.getByRole("button", { name: "登录", exact: true }).click();
  const mfaInput = page.locator('input[placeholder="6 位数字"]');
  const mfaVisible = await mfaInput.waitFor({ state: "visible", timeout: 3000 }).then(() => true).catch(() => false);
  if (mfaVisible) {
    const secret = readSecrets()[identifier];
    expect(secret, `缺少 ${identifier} 的 MFA 测试密钥`).toBeTruthy();
    await mfaInput.fill(generateSync({ secret }));
    await page.getByRole("button", { name: "登录", exact: true }).click();
  }
  await page.waitForURL((url) => !url.pathname.endsWith("/login"), { timeout: 20_000 });
  if (new URL(page.url()).pathname === "/mfa") {
    await expect(page.getByText("绑定并验证 MFA")).toBeVisible();
    const secret = await page.locator("code").first().textContent();
    expect(secret).toBeTruthy();
    saveSecret(identifier, secret!.trim());
    await page.locator("input").last().fill(generateSync({ secret: secret!.trim() }));
    await page.getByRole("button", { name: "完成验证" }).click();
    await page.waitForURL((url) => url.pathname !== "/mfa", { timeout: 20_000 });
  }
  await expect(page.locator("body")).not.toContainText("账号或密码错误");
}

export async function nav(page: Page, label: string) {
  const link = page.getByRole("link", { name: label, exact: true });
  if (!(await link.isVisible().catch(() => false))) {
    const toggles = page.locator(".sb-nav-group-toggle[aria-expanded='false']");
    for (let i = 0; i < await toggles.count(); i += 1) {
      await toggles.nth(i).click();
    }
  }
  await link.click();
}

export async function expectText(page: Page, text: string) {
  await expect(page.locator("body")).toContainText(text);
}

export async function clickButton(page: Page, name: string) {
  await page.getByRole("button", { name, exact: true }).click();
}
