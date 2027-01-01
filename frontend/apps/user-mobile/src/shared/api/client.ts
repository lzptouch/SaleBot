import type { SessionResponse, StoredSession, TokenStore } from "../auth/types";

type HttpMethod = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

export type RequestOptions = {
  method?: HttpMethod;
  body?: unknown;
  auth?: boolean;
  headers?: Record<string, string>;
  timeoutMs?: number;
};

type ApiClientOptions = {
  baseUrl: string;
  tokenStore: TokenStore;
  getDeviceId: () => Promise<string>;
  platform: string;
  appVersion: string;
  fetcher?: (input: string, init?: RequestInit) => Promise<Response>;
  now?: () => number;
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

const ACCESS_REFRESH_EARLY_MS = 30_000;
const DEFAULT_TIMEOUT_MS = 20_000;

function isSessionRejected(error: unknown): boolean {
  return error instanceof ApiError && (error.status === 401 || error.status === 403);
}

export class ApiClient {
  private readonly baseUrl: string;
  private readonly tokenStore: TokenStore;
  private readonly getDeviceId: () => Promise<string>;
  private readonly platform: string;
  private readonly appVersion: string;
  private readonly fetcher: (input: string, init?: RequestInit) => Promise<Response>;
  private readonly now: () => number;
  private readonly expiredListeners = new Set<() => void>();
  private refreshPromise: Promise<SessionResponse> | null = null;

  constructor(options: ApiClientOptions) {
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.tokenStore = options.tokenStore;
    this.getDeviceId = options.getDeviceId;
    this.platform = options.platform;
    this.appVersion = options.appVersion;
    this.fetcher = options.fetcher ?? ((input, init) => globalThis.fetch(input, init));
    this.now = options.now ?? Date.now;
  }

  onSessionExpired(listener: () => void): () => void {
    this.expiredListeners.add(listener);
    return () => this.expiredListeners.delete(listener);
  }

  async login(identifier: string, password: string, mfaCode = ""): Promise<SessionResponse> {
    const deviceId = await this.getDeviceId();
    const data = await this.request<SessionResponse>("/api/v1/auth/mobile/login", {
      method: "POST",
      auth: false,
      body: {
        identifier,
        password,
        device_id: deviceId,
        ...(mfaCode ? { mfa_code: mfaCode } : {}),
      },
    });
    await this.saveSession(data);
    return data;
  }

  async restoreSession(): Promise<SessionResponse | null> {
    const stored = await this.tokenStore.get();
    if (!stored) return null;
    if (stored.refreshExpiresAt <= this.now()) {
      await this.expireSession();
      return null;
    }
    try {
      return await this.refreshSessionSingleFlight();
    } catch (error) {
      if (isSessionRejected(error)) {
        await this.expireSession();
        return null;
      }
      throw error;
    }
  }

  async logout(): Promise<void> {
    try {
      await this.request("/api/v1/auth/mobile/logout", { method: "POST" });
    } catch {
      // 本地退出必须可用；服务端会话会在 access 过期或下次刷新时失效。
    } finally {
      await this.expireSession();
    }
  }

  async clearLocalSession(): Promise<void> {
    await this.expireSession();
  }

  get<T>(path: string, options: Omit<RequestOptions, "method" | "body"> = {}): Promise<T> {
    return this.request<T>(path, { ...options, method: "GET" });
  }

  post<T>(path: string, body?: unknown, options: Omit<RequestOptions, "method" | "body"> = {}): Promise<T> {
    return this.request<T>(path, { ...options, method: "POST", body });
  }

  patch<T>(path: string, body?: unknown, options: Omit<RequestOptions, "method" | "body"> = {}): Promise<T> {
    return this.request<T>(path, { ...options, method: "PATCH", body });
  }

  postForm<T>(path: string, form: FormData, options: Omit<RequestOptions, "method" | "body"> = {}): Promise<T> {
    return this.request<T>(path, { ...options, method: "POST", body: form });
  }

  delete<T>(path: string, options: Omit<RequestOptions, "method" | "body"> = {}): Promise<T> {
    return this.request<T>(path, { ...options, method: "DELETE" });
  }

  async request<T>(path: string, options: RequestOptions = {}): Promise<T> {
    const useAuth = options.auth !== false;
    let accessToken: string | null = useAuth ? await this.ensureAccessToken() : null;
    let response = await this.send(path, options, accessToken);

    // 服务端撤销/轮换导致 access 失效时，单飞刷新并只重试一次。
    if (useAuth && response.status === 401) {
      try {
        const refreshed = await this.refreshSessionSingleFlight();
        accessToken = refreshed.access_token;
      } catch (error) {
        if (isSessionRejected(error)) await this.expireSession();
        throw error;
      }
      response = await this.send(path, options, accessToken);
      if (response.status === 401) await this.expireSession();
    }

    return this.parse<T>(response);
  }

  private async ensureAccessToken(): Promise<string | null> {
    const stored = await this.tokenStore.get();
    if (!stored) return null;
    if (stored.refreshExpiresAt <= this.now()) {
      await this.expireSession();
      return null;
    }
    if (!stored.accessToken || stored.accessExpiresAt - this.now() <= ACCESS_REFRESH_EARLY_MS) {
      try {
        const refreshed = await this.refreshSessionSingleFlight();
        return refreshed.access_token;
      } catch (error) {
        if (isSessionRejected(error)) await this.expireSession();
        throw error;
      }
    }
    return stored.accessToken;
  }

  private refreshSessionSingleFlight(): Promise<SessionResponse> {
    if (!this.refreshPromise) {
      this.refreshPromise = this.performRefresh().finally(() => {
        this.refreshPromise = null;
      });
    }
    return this.refreshPromise;
  }

  private async performRefresh(): Promise<SessionResponse> {
    const stored = await this.tokenStore.get();
    if (!stored || stored.refreshExpiresAt <= this.now()) {
      throw new ApiError(401, "AUTH_REQUIRED", "登录状态已过期，请重新登录");
    }
    const deviceId = await this.getDeviceId();
    const data = await this.request<SessionResponse>("/api/v1/auth/mobile/refresh", {
      method: "POST",
      auth: false,
      body: { refresh_token: stored.refreshToken, device_id: deviceId },
    });
    await this.saveSession(data);
    return data;
  }

  private async saveSession(data: SessionResponse): Promise<void> {
    const now = this.now();
    const stored: StoredSession = {
      accessToken: data.access_token,
      refreshToken: data.refresh_token,
      accessExpiresAt: now + data.expires_in * 1000,
      refreshExpiresAt: now + data.refresh_expires_in * 1000,
    };
    await this.tokenStore.set(stored);
  }

  private async expireSession(): Promise<void> {
    await this.tokenStore.clear();
    this.expiredListeners.forEach((listener) => listener());
  }

  private async send(path: string, options: RequestOptions, accessToken: string | null): Promise<Response> {
    const headers: Record<string, string> = {
      Accept: "application/json",
      "X-Client-App": "user",
      "X-Client-Platform": this.platform,
      "X-App-Version": this.appVersion,
      ...(options.headers ?? {}),
    };
    if (accessToken) headers.Authorization = `Bearer ${accessToken}`;
    const isFormData = typeof FormData !== "undefined" && options.body instanceof FormData;
    if (options.body !== undefined && !isFormData) headers["Content-Type"] = "application/json";

    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), options.timeoutMs ?? DEFAULT_TIMEOUT_MS);
    const requestBody = options.body === undefined
      ? undefined
      : isFormData
        ? (options.body as FormData)
        : JSON.stringify(options.body);
    try {
      return await this.fetcher(`${this.baseUrl}${path}`, {
        method: options.method ?? "GET",
        headers,
        body: requestBody,
        signal: controller.signal,
        credentials: "omit",
      });
    } catch (error) {
      if (error instanceof Error && error.name === "AbortError") {
        throw new ApiError(0, "NETWORK_TIMEOUT", "请求超时，请稍后重试");
      }
      throw new ApiError(0, "NETWORK_ERROR", "网络连接失败，请检查网络后重试");
    } finally {
      clearTimeout(timeout);
    }
  }

  private async parse<T>(response: Response): Promise<T> {
    const contentType = response.headers.get("content-type") ?? "";
    const body = response.status === 204
      ? null
      : contentType.includes("application/json")
        ? await response.json()
        : await response.text();

    if (!response.ok) {
      const code = typeof body === "object" && body && "code" in body ? String(body.code) : "HTTP_ERROR";
      const message = typeof body === "object" && body && "message" in body
        ? String(body.message)
        : `请求失败（HTTP ${response.status}）`;
      const data = typeof body === "object" && body && "data" in body ? body.data : undefined;
      throw new ApiError(response.status, code, message, data);
    }
    if (body && typeof body === "object" && "data" in body) return body.data as T;
    return body as T;
  }
}
