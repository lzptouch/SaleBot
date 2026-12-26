import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

const USER_BASE = "http://localhost:5273";
const ADMIN_BASE = "http://localhost:5276";

async function authHeaders(page: import("@playwright/test").Page, client = "user") {
  const state = await page.context().storageState();
  const cookie = state.cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  const csrf = state.cookies.find((c) => c.name === `salebot_csrf_${client}`)?.value ?? "";
  return { headers: { Cookie: cookie, "X-CSRF-Token": csrf, "X-Client-App": client } };
}

async function findVirtualProduct(page: import("@playwright/test").Page, keyword: string, client = "user") {
  const res = await page.request.get(`${USER_BASE}/api/v1/mall/products?q=${encodeURIComponent(keyword)}&page_size=10`, await authHeaders(page, client));
  const body = await res.json();
  return (body.data?.items ?? []).find(
    (p: { delivery_type: string; stock: number; status: string }) => p.delivery_type === "virtual" && p.status === "on" && p.stock > 0,
  );
}

test("P1 商品收藏：详情页收藏 → 我的收藏 → 取消收藏", async ({ page }) => {
  await login(page, USER_BASE, "user01", "User@123456");
  await nav(page, "商城");
  await page.getByLabel("搜索商品").fill("专业版");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await page.locator(".mall-product-card", { hasText: "专业版" }).first().getByRole("button", { name: "详情", exact: true }).click();
  await expect(page).toHaveURL(/\/mall\/products\//);

  // 工具栏也有「我的收藏」，必须作用在商品信息卡内的收藏按钮
  const favButton = page.locator(".sb-card", { hasText: "商品信息" }).getByRole("button", { name: /收藏/ }).first();
  await expect(favButton).toBeVisible();
  await favButton.click();
  await expect(page.getByRole("button", { name: /已收藏/ })).toBeVisible({ timeout: 10_000 });

  await page.goto(`${USER_BASE}/mall/favorites`);
  await expectText(page, "我的收藏");
  await expect(page.locator(".mall-favorite-cell", { hasText: "专业版" }).first()).toBeVisible({ timeout: 10_000 });

  await page.getByRole("button", { name: "取消收藏" }).first().click();
  await expectText(page, "已取消收藏");
});

test("P1 秒杀：管理端建场次 → 用户端首页抢购 → 生成订单", async ({ page }) => {
  // 管理端通过 API 准备场次与商品（UI 表单已由管理端用例覆盖可见性）
  await login(page, ADMIN_BASE, "admin", "Admin@123456");
  const target = await findVirtualProduct(page, "标准版", "admin");
  expect(target, "需要至少一个在售虚拟商品").toBeTruthy();
  const detail = await (await page.request.get(`${USER_BASE}/api/v1/mall/products/${target.id}`, await authHeaders(page, "admin"))).json();
  const skuId = detail.data?.skus?.[0]?.id ?? "";
  expect(skuId).toBeTruthy();

  const now = Date.now();
  const session = await (
    await page.request.post(`${ADMIN_BASE}/api/v1/admin/mall/seckill/sessions`, {
      data: {
        title: `E2E 秒杀 ${now}`,
        starts_at: new Date(now - 60_000).toISOString(),
        ends_at: new Date(now + 3_600_000).toISOString(),
      },
      ...(await authHeaders(page, "admin")),
    })
  ).json();
  const sessionId = session.data?.id ?? "";
  expect(sessionId).toBeTruthy();
  const item = await (
    await page.request.post(`${ADMIN_BASE}/api/v1/admin/mall/seckill/sessions/${sessionId}/items`, {
      data: { sku_id: skuId, seckill_price: 0.99, activity_stock: 5 },
      ...(await authHeaders(page, "admin")),
    })
  ).json();
  expect(item.data?.id).toBeTruthy();

  // 用户端首页秒杀专区可见并可下单
  await login(page, USER_BASE, "user02", "User@123456");
  await nav(page, "商城");
    const section = page.locator(".mall-seckill-session", { hasText: `E2E 秒杀 ${now}` }).first();
    await expect(section).toBeVisible({ timeout: 15_000 });
    await expect(section).toContainText("距结束");
  await section.getByRole("button", { name: "立即抢购" }).first().click();
  const modal = page.locator(".modal-card");
  await expect(modal).toBeVisible();
  await expectText(page, "确认秒杀订单");
  await clickButton(page, "确认抢购");
  await expect(page).toHaveURL(/\/mall\/orders\//, { timeout: 15_000 });
  await expectText(page, "已创建");
});

test("P1 管理端秒杀场次页签", async ({ page }) => {
  await login(page, ADMIN_BASE, "admin", "Admin@123456");
  await nav(page, "运营与营销");
  await expect(page).toHaveURL(/\/mall\/operations/);
  await clickButton(page, "秒杀场次");
  await expectText(page, "秒杀场次管理");
  await expectText(page, "创建场次");
});
