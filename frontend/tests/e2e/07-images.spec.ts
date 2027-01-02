import { test, expect } from "@playwright/test";
import { login, nav } from "./helpers";

const USER = "http://localhost:5273";
const ADMIN = "http://localhost:5276";

test("用户端：图像分析已整合进会话，侧栏无独立入口且 /images 回退商城首页", async ({ page }) => {
  await login(page, USER, "user01", "User@123456");
  await expect(page.getByRole("link", { name: "图像分析", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "消息中心", exact: true })).toBeVisible();
  await page.goto(`${USER}/images`);
  await expect(page).toHaveURL(`${USER}/mall`);
  await expect(page.locator(".mall-carousel").first()).toBeVisible();
});

test("管理端：图像记录、图像日志、图像监控三页可达", async ({ page }) => {
  await login(page, ADMIN, "admin", "Admin@123456");
  for (const [label, heading] of [
    ["分析记录", "图像分析记录"],
    ["审计日志", "图像审计日志"],
    ["运行监控", "图像运行监控"],
  ] as const) {
    await nav(page, label);
    await expect(page.getByRole("heading", { name: heading, exact: true })).toBeVisible();
    await expect(page.locator(".notice.error")).toHaveCount(0);
    await expect(page.getByText("加载失败")).toHaveCount(0);
  }
  await page.getByRole("button", { name: "执行探针" }).click();
  await expect(page.getByText("探针执行完成")).toBeVisible();
});
