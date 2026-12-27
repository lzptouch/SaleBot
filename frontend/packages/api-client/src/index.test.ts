import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { ApiError, csrfCookieName, getClientApp, getCookie, request } from "./index";

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function stubWindow(port = "5273", dispatchEvent = vi.fn()) {
  vi.stubGlobal("window", { location: { port }, dispatchEvent });
}

function stubCookieJar(cookie: string) {
  // node 环境无 document：用普通对象模拟 cookie 读写（getCookie 只做字符串拆分）
  vi.stubGlobal("document", { cookie });
}

describe("api-client 契约", () => {
  beforeEach(() => {
    stubWindow();
  });
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("成功信封解包：{code, data} → data", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(200, { code: 1, message: "ok", data: { items: [1, 2] } })));
    const data = await request("/admin/service/efficiency");
    expect(data).toEqual({ items: [1, 2] });
  });

  it("错误信封归一化：429 信封 → ApiError(status, code, message)", async () => {
    stubCookieJar("salebot_csrf_user=tok123");
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(429, {
      code: "RATE_LIMITED",
      message: "请求过于频繁，请稍后再试",
      data: null,
      http_status: 429,
      path: "/api/v1/auth/login",
    })));
    const error = await request("/auth/login", { method: "POST", body: "{}" }).catch((e) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.status).toBe(429);
    expect(error.code).toBe("RATE_LIMITED");
    expect(error.message).toContain("请求过于频繁");
  });

  it("401 触发全局 unauthorized 事件", async () => {
    const dispatch = vi.fn();
    stubWindow("5273", dispatch);
    vi.stubGlobal("fetch", vi.fn(async () => jsonResponse(401, { code: "AUTH_REQUIRED", message: "请先登录", data: null })));
    await request("/user/profile").catch(() => {});
    expect(dispatch).toHaveBeenCalledTimes(1);
    expect(dispatch.mock.calls[0][0].type).toBe("salebot:unauthorized");
  });

  it("POST 自动带 CSRF 头，GET 不带", async () => {
    stubCookieJar("salebot_csrf_user=tok123");
    const calls: RequestInit[] = [];
    vi.stubGlobal("fetch", vi.fn(async (_url: string, init: RequestInit) => {
      calls.push(init);
      return jsonResponse(200, { code: 1, data: {} });
    }));
    await request("/auth/logout", { method: "POST", body: "{}" });
    await request("/mall/products");
    const postHeaders = new Headers(calls[0].headers);
    const getHeaders = new Headers(calls[1].headers);
    expect(postHeaders.get("X-CSRF-Token")).toBe("tok123");
    expect(getHeaders.get("X-CSRF-Token")).toBeNull();
  });

  it("非 JSON 响应按文本返回（x-ndjson 导出场景）", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response('{"a":1}\n{"a":2}\n', {
      status: 200,
      headers: { "content-type": "application/x-ndjson" },
    })));
    const body = await request("/admin/images/annotations/export");
    expect(typeof body).toBe("string");
    expect(body).toContain('"a":1');
  });
});

describe("cookie 与端解析", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("getClientApp 按端口映射", () => {
    stubWindow("5276");
    expect(getClientApp()).toBe("admin");
  });

  it("getCookie / csrfCookieName 多端隔离", () => {
    stubWindow("5274");
    stubCookieJar("salebot_csrf_agent=agenttok; other=1");
    expect(csrfCookieName()).toBe("salebot_csrf_agent");
    expect(getCookie("salebot_csrf_agent")).toBe("agenttok");
    expect(getCookie("missing")).toBe("");
  });
});
