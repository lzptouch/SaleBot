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

async function findProduct(page: import("@playwright/test").Page, keyword: string, delivery: string, client = "user") {
  const res = await page.request.get(`${USER_BASE}/api/v1/mall/products?q=${encodeURIComponent(keyword)}&page_size=10`, await authHeaders(page, client));
  const body = await res.json();
  return (body.data?.items ?? []).find(
    (p: { delivery_type: string; stock: number; status: string }) => p.delivery_type === delivery && p.status === "on" && p.stock > 0,
  );
}

test("P2 积分抵扣：支付返积分 → 结算页勾选积分下单", async ({ page }) => {
  await login(page, USER_BASE, "user02", "User@123456");
  // 先通过 API 支付一单赚积分（UI 结算流程的输入准备）
  const target = await findProduct(page, "标准版", "virtual");
  expect(target, "需要至少一个在售虚拟商品").toBeTruthy();
  const detail = await (await page.request.get(`${USER_BASE}/api/v1/mall/products/${target.id}`, await authHeaders(page))).json();
  const skuId = detail.data?.skus?.[0]?.id ?? "";
  const created = await page.request.post(`${USER_BASE}/api/v1/mall/orders`, {
    data: { items: [{ sku_id: skuId, quantity: 1 }], request_id: `e2e-pt-${Date.now()}` },
    ...(await authHeaders(page)),
  });
  const orderId = (await created.json()).data?.order?.id ?? "";
  await page.request.post(`${USER_BASE}/api/v1/mall/orders/${orderId}/pay`, { data: { method: "mock" }, ...(await authHeaders(page)) });
  const points = await (await page.request.get(`${USER_BASE}/api/v1/mall/points`, await authHeaders(page))).json();
  expect(points.data?.balance ?? 0).toBeGreaterThan(0);

  // 结算页：勾选积分抵扣后实付减少
  await nav(page, "商城");
  await page.getByLabel("搜索商品").fill(target.title);
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  await page.locator(".mall-product-card", { hasText: target.title }).first().getByRole("button", { name: "详情", exact: true }).click();
  await clickButton(page, "立即购买");
  await expect(page).toHaveURL(/\/mall\/checkout/);
  await page.locator(".app-list-item", { hasText: "积分抵扣" }).locator("input[type=checkbox]").first().click();
  await expect(page.locator(".mall-price-breakdown")).toContainText("积分抵扣", { timeout: 10_000 });
});

test("P2 售后与物流：申请退款 UI + 发货后物流轨迹", async ({ page }) => {
  await login(page, USER_BASE, "user02", "User@123456");
  // 准备：虚拟商品订单（售后用）+ 实物商品订单（物流用，管理端发货）
  const virtual = await findProduct(page, "标准版", "virtual");
  const vDetail = await (await page.request.get(`${USER_BASE}/api/v1/mall/products/${virtual.id}`, await authHeaders(page))).json();
  const vCreated = await page.request.post(`${USER_BASE}/api/v1/mall/orders`, {
    data: { items: [{ sku_id: vDetail.data?.skus?.[0]?.id, quantity: 1 }], request_id: `e2e-rf-${Date.now()}` },
    ...(await authHeaders(page)),
  });
  const vOrderId = (await vCreated.json()).data?.order?.id ?? "";
  const payRes = await page.request.post(`${USER_BASE}/api/v1/mall/orders/${vOrderId}/pay`, { data: { method: "mock" }, ...(await authHeaders(page)) });

  // 售后 UI：订单详情 → 申请退款 → 提交 → 售后记录待审核
  await page.goto(`${USER_BASE}/mall/orders/${vOrderId}`);
  await expectText(page, "订单详情");
  const refundButton = page.getByRole("button", { name: "申请退款", exact: true }).first();
  await expect(refundButton).toBeVisible({ timeout: 10_000 });
  await refundButton.click();
  await page.locator("textarea").first().fill("E2E 验收退款");
  await clickButton(page, "提交申请");
  await expectText(page, /售后申请已提交/);
  await expectText(page, "待审核");

  // 物流 UI：实物商品下单（带地址）→ 管理端发货 → 用户看轨迹
  let addresses = await (await page.request.get(`${USER_BASE}/api/v1/mall/addresses`, await authHeaders(page))).json();
  if (!(addresses.data?.items?.length ?? 0)) {
    await page.request.post(`${USER_BASE}/api/v1/mall/addresses`, {
      data: { receiver_name: "E2E收货人", receiver_phone: "13800000000", region: "上海市浦东新区", detail: "张江高科技园区 1 号", is_default: true },
      ...(await authHeaders(page)),
    });
    addresses = await (await page.request.get(`${USER_BASE}/api/v1/mall/addresses`, await authHeaders(page))).json();
  }
  expect(addresses.data?.items?.length ?? 0).toBeGreaterThan(0);
  const physical = await findProduct(page, "键盘", "physical");
  if (physical) {
    const pDetail = await (await page.request.get(`${USER_BASE}/api/v1/mall/products/${physical.id}`, await authHeaders(page))).json();
    const pSku = (pDetail.data?.skus ?? []).find((s: { stock: number }) => s.stock > 0);
    if (pSku) {
      const pCreated = await page.request.post(`${USER_BASE}/api/v1/mall/orders`, {
        data: { items: [{ sku_id: pSku.id, quantity: 1 }], request_id: `e2e-lg-${Date.now()}`, address_id: addresses.data.items[0].id },
        ...(await authHeaders(page)),
      });
      const pOrderId = (await pCreated.json()).data?.order?.id ?? "";
      await page.request.post(`${USER_BASE}/api/v1/mall/orders/${pOrderId}/pay`, { data: { method: "mock" }, ...(await authHeaders(page)) });

      await login(page, ADMIN_BASE, "admin", "Admin@123456");
      const shipRes = await page.request.post(`${ADMIN_BASE}/api/v1/admin/mall/orders/${pOrderId}/ship`, {
        data: { logistics_no: "SF6655443322" },
        ...(await authHeaders(page, "admin")),
      });

      await login(page, USER_BASE, "user02", "User@123456");
      await page.goto(`${USER_BASE}/mall/orders/${pOrderId}`);
      await expectText(page, "物流轨迹");
      await expectText(page, "顺丰速运");
      await expectText(page, "已发货");
    }
  }
});
