import Taro from "@tarojs/taro";

import { API_BASE_URL } from "../config";
import { getDeviceId } from "../auth/device";
import { clearSession, readSession, saveSession } from "../auth/session";
import type { SessionPayload, StoredSession } from "./types";
import { createSingleFlight } from "./singleFlight";

export type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

type RequestOptions = {
  method?: HttpMethod;
  data?: unknown;
  auth?: boolean;
  headers?: Record<string, string>;
};

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    public readonly code: string,
    message: string,
    public readonly data?: unknown,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const refreshFlight = createSingleFlight<StoredSession>();

async function rawRequest<T>(
  path: string,
  options: RequestOptions,
  session: StoredSession | null,
): Promise<T> {
  let response;
  try {
    response = await Taro.request({
      url: `${API_BASE_URL}${path}`,
      method: options.method ?? "GET",
      data: options.data as Record<string, unknown> | undefined,
      timeout: 20000,
      header: {
        Accept: "application/json",
        "Content-Type": "application/json",
        ...(session ? { Authorization: `Bearer ${session.accessToken}` } : {}),
        ...(options.headers || {}),
      },
    });
  } catch {
    throw new ApiError(0, "NETWORK_ERROR", "网络连接失败，请检查网络后重试");
  }
  const body = response.data as { code?: string | number; message?: string; data?: T } | string;
  if (typeof body === "string") {
    throw new ApiError(response.statusCode, "RESPONSE_INVALID", "服务返回格式异常，请稍后重试");
  }
  const success = body?.code === 1 || body?.code === "1";
  if (response.statusCode < 200 || response.statusCode >= 300 || !success) {
    throw new ApiError(
      response.statusCode,
      String(body?.code ?? "REQUEST_FAILED"),
      String(body?.message ?? "请求失败，请稍后重试"),
      body?.data,
    );
  }
  return body.data as T;
}

async function refreshSession(): Promise<StoredSession> {
  return refreshFlight(async () => {
    const current = readSession();
    if (!current) {
      throw new ApiError(401, "AUTH_REQUIRED", "登录状态已过期，请重新登录");
    }
    const payload = await rawRequest<SessionPayload>(
      "/api/v1/auth/mobile/refresh",
      {
        method: "POST",
        data: {
          refresh_token: current.refreshToken,
          device_id: getDeviceId(),
        },
        auth: false,
      },
      null,
    );
    return saveSession(payload);
  });
}

export async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  if (options.auth === false) {
    return rawRequest<T>(path, options, null);
  }
  const session = readSession();
  if (!session) {
    throw new ApiError(401, "AUTH_REQUIRED", "请先登录");
  }
  try {
    return await rawRequest<T>(path, options, session);
  } catch (error) {
    if (!(error instanceof ApiError) || error.status !== 401) {
      throw error;
    }
    try {
      const refreshed = await refreshSession();
      return await rawRequest<T>(path, options, refreshed);
    } catch {
      clearSession();
      try {
        Taro.reLaunch({ url: "/pages/login/index" });
      } catch {
        // 页面正在卸载时跳转可能失败，错误仍会返回给调用方。
      }
      throw error;
    }
  }
}

export async function publicRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  return rawRequest<T>(path, options, null);
}

export async function loginWithPassword(
  identifier: string,
  password: string,
  mfaCode = "",
): Promise<StoredSession> {
  const payload = await publicRequest<SessionPayload>("/api/v1/auth/mobile/login", {
    method: "POST",
    data: {
      identifier,
      password,
      device_id: getDeviceId(),
      ...(mfaCode ? { mfa_code: mfaCode } : {}),
    },
  });
  return saveSession(payload);
}

export async function logout(): Promise<void> {
  try {
    await request("/api/v1/auth/mobile/logout", { method: "POST" });
  } finally {
    clearSession();
  }
}
