import { describe, expect, it, vi } from "vitest";

import type { SessionResponse, StoredSession, TokenStore } from "../auth/types";
import { ApiClient, ApiError } from "./client";

const NOW = 1_700_000_000_000;
const DEVICE_ID = "device-test-0001";

class MemoryTokenStore implements TokenStore {
  session: StoredSession | null = null;
  writes = 0;
  clears = 0;

  async get() {
    return this.session;
  }

  async set(session: StoredSession) {
    this.session = session;
    this.writes += 1;
  }

  async clear() {
    this.session = null;
    this.clears += 1;
  }
}

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

function ok<T>(data: T): Response {
  return jsonResponse(200, { code: 1, message: "ok", data });
}

function failure(status: number, code: string, message: string): Response {
  return jsonResponse(status, { code, message, data: null });
}

function sessionPayload(index = 1): SessionResponse {
  return {
    access_token: `mba_access_${index}`,
    refresh_token: `mbr_refresh_${index}`,
    token_type: "Bearer",
    expires_in: 900,
    refresh_expires_in: 2_592_000,
    account: {
      id: "acc_test",
      username: "mobile_user",
      display_name: "移动端用户",
      roles: ["user"],
      primary_role: "user",
      status: 1,
    },
    permissions: ["sales:chat"],
    restricted: false,
  };
}

function createClient(
  store: MemoryTokenStore,
  fetcher: (input: string, init?: RequestInit) => Promise<Response>,
  now = () => NOW,
) {
  return new ApiClient({
    baseUrl: "https://api.salebot.test",
    tokenStore: store,
    getDeviceId: async () => DEVICE_ID,
    platform: "ios",
    appVersion: "0.1.0",
    fetcher,
    now,
  });
}

function validStoredSession(): StoredSession {
  return {
    accessToken: "mba_old",
    refreshToken: "mbr_old",
    accessExpiresAt: NOW + 600_000,
    refreshExpiresAt: NOW + 2_592_000_000,
  };
}

describe("ApiClient", () => {
  it("登录不发送旧 Bearer，保存令牌并把 device_id 交给服务端", async () => {
    const store = new MemoryTokenStore();
    const calls: Array<{ url: string; init?: RequestInit }> = [];
    const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      return ok(sessionPayload());
    });
    const client = createClient(store, fetcher);

    const result = await client.login("mobile_user", "password", "123456");

    expect(result.account.id).toBe("acc_test");
    expect(fetcher).toHaveBeenCalledTimes(1);
    expect(calls[0].url).toBe("https://api.salebot.test/api/v1/auth/mobile/login");
    const headers = calls[0].init?.headers as Record<string, string>;
    expect(headers.Authorization).toBeUndefined();
    expect(headers["X-Client-App"]).toBe("user");
    expect(headers["X-Client-Platform"]).toBe("ios");
    expect(JSON.parse(String(calls[0].init?.body))).toMatchObject({
      identifier: "mobile_user",
      device_id: DEVICE_ID,
      mfa_code: "123456",
    });
    expect(store.session).toMatchObject({
      accessToken: "mba_access_1",
      refreshToken: "mbr_refresh_1",
      accessExpiresAt: NOW + 900_000,
      refreshExpiresAt: NOW + 2_592_000_000,
    });
  });

  it("并发请求遇到过期 access 时只触发一次 refresh", async () => {
    const store = new MemoryTokenStore();
    store.session = {
      ...validStoredSession(),
      accessExpiresAt: NOW - 1,
    };
    let refreshCalls = 0;
    let resourceCalls = 0;
    let releaseRefresh!: () => void;
    const refreshGate = new Promise<void>((resolve) => {
      releaseRefresh = resolve;
    });
    const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/mobile/refresh")) {
        refreshCalls += 1;
        await refreshGate;
        return ok(sessionPayload(2));
      }
      resourceCalls += 1;
      const headers = init?.headers as Record<string, string>;
      expect(headers.Authorization).toBe("Bearer mba_access_2");
      return ok({ items: [] });
    });
    const client = createClient(store, fetcher);

    const first = client.get("/api/v1/user/overview");
    const second = client.get("/api/v1/user/overview");
    await new Promise<void>((resolve) => setTimeout(resolve, 0));
    expect(refreshCalls).toBe(1);
    releaseRefresh();
    await Promise.all([first, second]);

    expect(fetcher).toHaveBeenCalledTimes(3);
    expect(resourceCalls).toBe(2);
    expect(store.session?.accessToken).toBe("mba_access_2");
  });

  it("服务端 401 后用新 access 重试一次原请求", async () => {
    const store = new MemoryTokenStore();
    store.session = validStoredSession();
    let resourceCalls = 0;
    let refreshCalls = 0;
    const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
      if (url.endsWith("/auth/mobile/refresh")) {
        refreshCalls += 1;
        return ok(sessionPayload(3));
      }
      resourceCalls += 1;
      if (resourceCalls === 1) return failure(401, "AUTH_REQUIRED", "会话已失效");
      const headers = init?.headers as Record<string, string>;
      expect(headers.Authorization).toBe("Bearer mba_access_3");
      return ok({ recovered: true });
    });
    const client = createClient(store, fetcher);

    await expect(client.get<{ recovered: boolean }>("/api/v1/user/overview")).resolves.toEqual({ recovered: true });
    expect(refreshCalls).toBe(1);
    expect(resourceCalls).toBe(2);
  });

  it("refresh 失效时清空本地会话并通知上层退出", async () => {
    const store = new MemoryTokenStore();
    store.session = validStoredSession();
    const expired = vi.fn();
    const fetcher = vi.fn(async (url: string) => {
      if (url.endsWith("/auth/mobile/refresh")) {
        return failure(401, "AUTH_REFRESH_REUSED", "登录状态异常");
      }
      return failure(401, "AUTH_REQUIRED", "会话已失效");
    });
    const client = createClient(store, fetcher);
    client.onSessionExpired(expired);

    await expect(client.get("/api/v1/user/overview")).rejects.toMatchObject({
      code: "AUTH_REFRESH_REUSED",
    });
    expect(store.session).toBeNull();
    expect(expired).toHaveBeenCalledTimes(1);
  });

  it("refresh 遇网络故障不清空会话，保留重试机会", async () => {
    const store = new MemoryTokenStore();
    store.session = {
      ...validStoredSession(),
      accessExpiresAt: NOW - 1,
    };
    const expired = vi.fn();
    const fetcher = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const client = createClient(store, fetcher);
    client.onSessionExpired(expired);

    const error = await client.get("/api/v1/user/overview").catch((err: unknown) => err);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).code).toBe("NETWORK_ERROR");
    expect(store.session).not.toBeNull();
    expect(expired).not.toHaveBeenCalled();
  });

  it("登录 MFA 挑战只返回错误，不触发退出或自动重试", async () => {
    const store = new MemoryTokenStore();
    const expired = vi.fn();
    let calls = 0;
    const fetcher = vi.fn(async () => {
      calls += 1;
      return failure(401, "AUTH_MFA_REQUIRED", "请输入 MFA 动态验证码");
    });
    const client = createClient(store, fetcher);
    client.onSessionExpired(expired);

    await expect(client.login("mobile_user", "password")).rejects.toMatchObject({
      code: "AUTH_MFA_REQUIRED",
      status: 401,
    });
    expect(calls).toBe(1);
    expect(store.session).toBeNull();
    expect(expired).not.toHaveBeenCalled();
  });

  it("multipart 上传保留 FormData 且不手工设置 Content-Type", async () => {
    const store = new MemoryTokenStore();
    store.session = validStoredSession();
    const form = new FormData();
    form.append("text", "带图片的咨询");
    const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
      expect(url).toBe("https://api.salebot.test/api/v1/user/service/sessions/s1/images");
      expect(init?.body).toBeInstanceOf(FormData);
      const headers = init?.headers as Record<string, string>;
      expect(headers.Authorization).toBe("Bearer mba_old");
      expect(headers["Content-Type"]).toBeUndefined();
      return ok({ uploaded: true });
    });
    const client = createClient(store, fetcher);

    await expect(client.postForm("/api/v1/user/service/sessions/s1/images", form)).resolves.toEqual({ uploaded: true });
  });

  it("DELETE 请求显式使用 DELETE 方法并携带当前令牌", async () => {
    const store = new MemoryTokenStore();
    store.session = validStoredSession();
    const fetcher = vi.fn(async (url: string, init?: RequestInit) => {
      expect(url).toBe("https://api.salebot.test/api/v1/mall/addresses/addr_1");
      expect(init?.method).toBe("DELETE");
      const headers = init?.headers as Record<string, string>;
      expect(headers.Authorization).toBe("Bearer mba_old");
      return ok({ id: "addr_1", deleted: true });
    });
    const client = createClient(store, fetcher);

    await expect(client.delete("/api/v1/mall/addresses/addr_1")).resolves.toEqual({
      id: "addr_1",
      deleted: true,
    });
  });

  it("退出时即使网络失败也清空本地令牌", async () => {
    const store = new MemoryTokenStore();
    store.session = validStoredSession();
    const expired = vi.fn();
    const fetcher = vi.fn(async () => {
      throw new TypeError("offline");
    });
    const client = createClient(store, fetcher);
    client.onSessionExpired(expired);

    await expect(client.logout()).resolves.toBeUndefined();
    expect(store.session).toBeNull();
    expect(expired).toHaveBeenCalledTimes(1);
  });
});
