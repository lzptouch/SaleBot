import { describe, expect, it } from "vitest";

import { isPublicPath, safeNextPath, sanitizeInternalPath } from "./routePolicy";

describe("深链路由安全", () => {
  it("接受站内路径与 salebot scheme", () => {
    expect(sanitizeInternalPath("/orders/ord_1")).toBe("/orders/ord_1");
    expect(sanitizeInternalPath("salebot://after-sales/refd_1")).toBe("/after-sales/refd_1");
    expect(sanitizeInternalPath("salebot:///chat/service/s_1")).toBe("/chat/service/s_1");
  });

  it("拒绝外链、协议相对地址和控制字符", () => {
    expect(sanitizeInternalPath("https://evil.example/orders")).toBeNull();
    expect(sanitizeInternalPath("//evil.example/orders")).toBeNull();
    expect(sanitizeInternalPath("orders/ord_1")).toBeNull();
    expect(sanitizeInternalPath("/orders/1\\evil")).toBeNull();
    expect(sanitizeInternalPath("/orders/1\njavascript:alert(1)")).toBeNull();
  });

  it("登录回跳不接受登录或找回密码自身", () => {
    expect(safeNextPath("/orders/ord_1?from=push")).toBe("/orders/ord_1?from=push");
    expect(safeNextPath("/login")).toBeNull();
    expect(safeNextPath("/forgot-password")).toBeNull();
    expect(isPublicPath("/login")).toBe(true);
    expect(isPublicPath("/orders/ord_1")).toBe(false);
    expect(isPublicPath("/account/privacy")).toBe(true);
  });
});
