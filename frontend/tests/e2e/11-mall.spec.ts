import { expect, test } from "@playwright/test";
import { clickButton, expectText, login, nav } from "./helpers";

const USER_BASE = "http://localhost:5273";
const ADMIN_BASE = "http://localhost:5276";

test("用户端商城即首页，销售与客服统一收口到消息中心", async ({ page }) => {
  await login(page, USER_BASE, "user01", "User@123456");
  await expect(page).toHaveURL(/\/mall$/);
  await expect(page.locator(".mall-carousel").first()).toBeVisible();
  await expect(page.getByRole("link", { name: "首页", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "商城", exact: true })).toHaveAttribute("aria-current", "page");

  await nav(page, "消息中心");
  await expect(page).toHaveURL(/\/messages/);
  await expectText(page, "专属销售顾问");
  await expectText(page, "售后客服消息");
});

test("用户端商城：浏览 → 加购 → 结算 → 支付 → 查看订单", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, USER_BASE, "user01", "User@123456");

  await nav(page, "商城");
  await expect(page).toHaveURL(/\/mall/);
  await expect(page.locator(".mall-carousel").first()).toBeVisible();
  await expect(page.locator(".mall-category-panel")).toBeVisible();
  const detailButtons = page.getByRole("button", { name: "详情", exact: true });
  await expect(detailButtons.first()).toBeVisible();
  expect(await detailButtons.count()).toBeGreaterThan(0);

  await page.getByLabel("搜索商品").fill("SaleBot 标准版");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  const stdCard = page.locator(".mall-product-card", { hasText: "SaleBot 标准版" }).first();
  await stdCard.getByRole("button", { name: "详情", exact: true }).click();
  await expect(page).toHaveURL(/\/mall\/products\//);
  await expectText(page, "选择规格");

  await clickButton(page, "加入购物车");
  await expectText(page, "已加入购物车");

  await page.goto(`${USER_BASE}/mall/cart`);
  await expectText(page, "购物车");
  await expect(page.locator(".mall-row-thumb").first()).toBeVisible();
  await clickButton(page, "去结算");
  await expect(page).toHaveURL(/\/mall\/checkout/);
  await expectText(page, "订单结算");

  const addAddr = page.getByRole("button", { name: "+ 新增地址" });
  if (await addAddr.isVisible().catch(() => false)) {
    await addAddr.click();
    const modal = page.locator(".sb-modal");
    await modal.locator(".sb-field").filter({ hasText: "收货人" }).locator("input").fill("验收收货人");
    await modal.locator(".sb-field").filter({ hasText: "手机号" }).locator("input").fill("13800000000");
    await modal.locator(".sb-field").filter({ hasText: "省市区" }).locator("input").fill("广东省深圳市南山区");
    await modal.locator(".sb-field").filter({ hasText: "详细地址" }).locator("input").fill("科技园 1 号");
    await modal.getByRole("button", { name: "保存地址" }).click();
  }
  await expect(page.locator(".mall-address-card").first()).toBeVisible();

  await page.locator('textarea[placeholder*="选填"]').fill("Playwright 商城验收");
  await page.locator(".sb-button", { hasText: /提交并支付/ }).click();
  await expect(page).toHaveURL(/\/mall\/orders\//, { timeout: 30_000 });
  await expectText(page, "订单详情");

  await page.goto(`${USER_BASE}/mall/orders`);
  await expectText(page, "我的订单");
  await expect(page.getByRole("button", { name: "查看详情" }).first()).toBeVisible();
});

test("管理端商城：商品上架 → 库存调整 → 订单履约 → 交易看板", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, ADMIN_BASE, "admin", "Admin@123456");

  await nav(page, "交易看板");
  await expectText(page, "商城交易看板");
  await expectText(page, "成交额");

  await nav(page, "商品与库存");
  await expectText(page, "商城商品管理");
  await expect(page.getByRole("button", { name: "新建商品" })).toBeVisible();

  const title = `验收商品 ${Date.now()}`;
  await clickButton(page, "新建商品");
  await page.locator(".sb-field").filter({ hasText: "商品标题" }).locator("input").fill(title);
  await page.locator(".sb-field").filter({ hasText: "基准价" }).locator("input").fill("12.50");
  await page.locator(".sb-field").filter({ hasText: "规格文案" }).locator("input").fill("验收规格");
  await page.locator(".sb-field").filter({ hasText: "单价" }).locator("input").fill("12.50");
  await page.locator(".sb-field").filter({ hasText: "库存" }).locator("input").fill("5");
  await clickButton(page, "创建商品");
  await expectText(page, `商品「${title}」已创建`);

  const row = page.locator("tr", { hasText: title });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: "规格与库存" }).click();
  await expectText(page, "规格与库存");
  await clickButton(page, "上架");
  await expectText(page, "已上架");

  await expectText(page, "验收规格");
  const plusOne = page.locator(".filters", { hasText: "验收规格" }).getByRole("button", { name: "+1", exact: true });
  await plusOne.click();
  await expectText(page, "库存已调整为 6");

  await nav(page, "订单履约");
  await expectText(page, "商城订单履约");
  await expect(page.getByRole("button", { name: "履约" }).first()).toBeVisible();
});

test("管理端商城：商品编辑 → 规格增删改 → 删除草稿商品", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, ADMIN_BASE, "admin", "Admin@123456");

  await nav(page, "商品与库存");
  await expectText(page, "商城商品管理");

  const title = `待删商品 ${Date.now()}`;
  await clickButton(page, "新建商品");
  await page.locator(".sb-field").filter({ hasText: "商品标题" }).locator("input").fill(title);
  await page.locator(".sb-field").filter({ hasText: "基准价" }).locator("input").fill("21.00");
  await page.locator(".sb-field").filter({ hasText: "规格文案" }).locator("input").fill("原规格");
  await page.locator(".sb-field").filter({ hasText: "规格编码" }).locator("input").fill(`DEL-SKU-${Date.now()}`);
  await page.locator(".sb-field").filter({ hasText: "单价" }).locator("input").fill("21.00");
  await page.locator(".sb-field").filter({ hasText: "库存" }).locator("input").fill("4");
  await clickButton(page, "创建商品");
  await expectText(page, `商品「${title}」已创建`);

  const row = page.locator("tr", { hasText: title });
  await expect(row).toBeVisible();
  await expectText(page, "浏览量");
  await expectText(page, "购买量");

  await row.getByRole("button", { name: "编辑", exact: true }).click();
  await expectText(page, `编辑商品 · ${title}`);
  const modal = page.locator(".sb-modal");
  await modal.locator(".sb-field").filter({ hasText: "商品标题" }).locator("input").fill(`${title}（改）`);
  await expect(modal.locator(".sb-field").filter({ hasText: "基准价" }).locator("input")).toBeDisabled();
  await clickButton(page, "保存修改");
  await expectText(page, `商品「${title}（改）」已更新`);
  await expect(page.locator("tr", { hasText: `${title}（改）` })).toBeVisible();

  await page.locator("tr", { hasText: `${title}（改）` }).getByRole("button", { name: "规格与库存" }).click();
  await expectText(page, `规格与库存 · ${title}（改）`);
  await expectText(page, "原规格");

  const skuCode = `ADD-SKU-${Date.now()}`;
  await page.locator(".sb-field").filter({ hasText: "规格文案" }).locator("input").last().fill("新规格");
  await page.locator(".sb-field").filter({ hasText: "规格编码" }).locator("input").last().fill(skuCode);
  await page.locator(".sb-field").filter({ hasText: "单价" }).locator("input").last().fill("45.00");
  await page.locator(".sb-field").filter({ hasText: "库存" }).locator("input").last().fill("2");
  await clickButton(page, "新增规格");
  await expectText(page, "已新增");
  await expectText(page, "新规格");

  await page.locator("tr", { hasText: "新规格" }).getByRole("button", { name: "编辑", exact: true }).click();
  await expectText(page, `编辑规格 · ${skuCode}`);
  const skuModal = page.locator(".sb-modal");
  await skuModal.locator(".sb-field").filter({ hasText: "单价" }).locator("input").fill("55.00");
  await clickButton(page, "保存修改");
  await expectText(page, "已更新");

  await page.locator("tr", { hasText: "新规格" }).getByRole("button", { name: "删除", exact: true }).click();
  await expectText(page, "已删除");

  await clickButton(page, "删除商品");
  await expectText(page, `商品「${title}（改）」已删除`);
  await expect(page.locator("tr", { hasText: title })).toHaveCount(0);
});

test("用户端商城：商品详情展示浏览量与购买量", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, USER_BASE, "user01", "User@123456");

  await nav(page, "商城");
  await page.getByLabel("搜索商品").fill("SaleBot 标准版");
  await page.getByRole("button", { name: "搜索", exact: true }).click();
  const stdCard = page.locator(".mall-product-card", { hasText: "SaleBot 标准版" }).first();
  await stdCard.getByRole("button", { name: "详情", exact: true }).click();
  await expect(page).toHaveURL(/\/mall\/products\//);
  const meta = page.locator(".mall-price-panel .app-muted");
  await expect(meta).toContainText("浏览");

  const before = await meta.textContent();
  await page.reload();
  await expect(page.locator(".mall-price-panel .app-muted")).toContainText("浏览");
  const after = await page.locator(".mall-price-panel .app-muted").textContent();
  const parseViews = (text: string | null) => Number(((text ?? "").match(/浏览\s*(\d+)/) ?? [])[1] ?? 0);
  expect(parseViews(after)).toBe(parseViews(before) + 1);
});

test("用户端商城与管理端：领券 → 优惠试算 → 下单抵扣 → 系统消息通知", async ({ page }) => {
  page.on("pageerror", (error) => console.log("PAGE ERROR", error.message));
  await login(page, ADMIN_BASE, "admin", "Admin@123456");
  await nav(page, "运营与营销");
  await expectText(page, "商城运营与营销");
  await page.getByRole("button", { name: "优惠券与推送" }).click();
  const couponTitle = `验收满200减30-${Date.now()}`;
  await page.locator(".sb-field").filter({ hasText: "券名称" }).locator("input").fill(couponTitle);
  await clickButton(page, "创建优惠券");
  await expectText(page, "创建成功");

  await login(page, USER_BASE, "user01", "User@123456");
  await page.goto(`${USER_BASE}/mall/coupons`);
  await expectText(page, "领券中心");
  const couponCard = page.locator(".mall-coupon-card", { hasText: couponTitle });
  await couponCard.getByRole("button", { name: "立即领取" }).click();
  await expectText(page, "领券成功");

  await page.goto(`${USER_BASE}/mall`);
  const proCard = page.locator(".mall-product-card", { hasText: "SaleBot 专业版" }).first();
  await proCard.getByRole("button", { name: "加购", exact: true }).click();
  await expectText(page, "已加入购物车");

  await page.goto(`${USER_BASE}/mall/checkout`);
  const couponSelect = page.locator(".sb-field").filter({ hasText: "优惠券" }).locator("select");
  await couponSelect.selectOption({ index: 1 });
  await expectText(page, "优惠券抵扣");
  await page.locator(".sb-button", { hasText: /提交并支付/ }).click();
  await expect(page).toHaveURL(/\/mall\/orders\//, { timeout: 30_000 });
  await expectText(page, "优惠抵扣");
  await expectText(page, "¥30.00");

  // 订单支付后，系统消息分类应出现「订单支付成功」
  await page.goto(`${USER_BASE}/messages?tab=system`);
  await expectText(page, "订单支付成功");
});
