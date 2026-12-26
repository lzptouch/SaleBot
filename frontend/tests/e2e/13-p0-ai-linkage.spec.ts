import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

const USER_BASE = "http://localhost:5273";
const ADMIN_BASE = "http://localhost:5276";

/** Playwright request 不自动携带浏览器 Cookie，从 storageState 组装鉴权头（含 CSRF）。 */
async function authHeaders(page: import("@playwright/test").Page, client = "user") {
  const state = await page.context().storageState();
  const cookie = state.cookies.map((c) => `${c.name}=${c.value}`).join("; ");
  const csrf = state.cookies.find((c) => c.name === `salebot_csrf_${client}`)?.value ?? "";
  return { headers: { Cookie: cookie, "X-CSRF-Token": csrf, "X-Client-App": client } };
}

/** 通过 API 找一个在售虚拟商品（搜索接口不受分页截断影响）。 */
async function findVirtualProduct(page: import("@playwright/test").Page, keyword: string) {
  const res = await page.request.get(`${USER_BASE}/api/v1/mall/products?q=${encodeURIComponent(keyword)}&page_size=10`, await authHeaders(page));
  const body = await res.json();
  return (body.data?.items ?? []).find((p: { delivery_type: string; stock: number }) => p.delivery_type === "virtual" && p.stock > 0);
}

test("P0 对话式下单：销售会话订单卡渲染与去支付链接", async ({ page }) => {
  await login(page, USER_BASE, "user01", "User@123456");
  await nav(page, "消息中心");
  await expect(page).toHaveURL(/\/messages/);
  await page.getByText("专属销售顾问", { exact: true }).first().click();
  await expect(page.locator("textarea").first()).toBeVisible();

  // 本环境上游 LLM 不可用时销售候选不会自动投递，因此下单动作直接调 quick-order 接口
  // （携带浏览器会话 Cookie），验证的是后端下单编排 + 前端订单卡渲染链路。
  const me = await (await page.request.get(`${USER_BASE}/api/v1/auth/me`, await authHeaders(page))).json();
  const userId = me.data?.account?.id ?? me.data?.id ?? "";
  const target = await findVirtualProduct(page, "专业版");
  expect(target, "需要至少一个在售虚拟商品").toBeTruthy();

  const response = await page.request.post(`${USER_BASE}/api/v1/user/sales/threads/customer:${userId}/quick-order`, {
    data: { product_id: target.id, quantity: 1, request_id: `e2e-p0-${Date.now()}` },
    ...(await authHeaders(page)),
  } as Parameters<typeof page.request.post>[1]);
  expect(response.status()).toBe(200);
  const body = await response.json();
  const orderNo = body.data?.order?.order_no ?? "";
  expect(orderNo).toBeTruthy();

  // 订单卡作为 system 消息回写销售会话并实时渲染
  const orderCard = page.locator(".message-order-card", { hasText: orderNo }).first();
  await expect(orderCard).toBeVisible({ timeout: 15_000 });
  await expect(orderCard).toContainText("去支付");
});

test("P0 商品评价：订单完成后评价并在详情页展示", async ({ page }) => {
  await login(page, USER_BASE, "user02", "User@123456");

  // 评价链路要求「已完成」订单；先走 API 创建并支付一个虚拟商品订单（UI 结算流程由 11-mall 用例覆盖）。
  const target = await findVirtualProduct(page, "标准版");
  expect(target, "需要至少一个在售虚拟商品").toBeTruthy();
  const created = await page.request.post(`${USER_BASE}/api/v1/mall/orders`, {
    data: { items: [{ product_id: target.id, quantity: 1 }], request_id: `e2e-review-${Date.now()}` },
    ...(await authHeaders(page)),
  } as Parameters<typeof page.request.post>[1]);
  expect(created.status()).toBe(200);
  const orderId = (await created.json()).data?.order?.id ?? "";
  const paid = await page.request.post(`${USER_BASE}/api/v1/mall/orders/${orderId}/pay`, { data: { method: "mock" }, ...(await authHeaders(page)) } as Parameters<typeof page.request.post>[1]);
  expect(paid.status()).toBe(200);

  // 订单详情页：已完成订单的评价表单
  await page.goto(`${USER_BASE}/mall/orders/${orderId}`);
  await expectText(page, "订单详情");
  const reviewButton = page.getByRole("button", { name: "评价", exact: true }).first();
  await expect(reviewButton).toBeVisible({ timeout: 15_000 });
  await reviewButton.click();
  await page.locator("textarea").first().fill("E2E 验收评价：值得购买");
  await clickButton(page, "提交评价");
  await expectText(page, /评价发布成功|审核通过后展示/);

  // 商品详情页评价区展示新评价
  await page.goto(`${USER_BASE}/mall/products/${target.id}`);
  await expectText(page, "商品评价");
  await expectText(page, "E2E 验收评价");
});

test("P0 管理端评价审核", async ({ page }) => {
  await login(page, ADMIN_BASE, "admin", "Admin@123456");
  await nav(page, "运营与营销");
  await expect(page).toHaveURL(/\/mall\/operations/);
  await clickButton(page, "评价审核");
  await expectText(page, "商品评价管理");
  await expect(page.locator("select.sb-input").first()).toBeVisible();
});
