export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public data?: unknown) {
    super(message);
  }
}

const PORT_APP: Record<string, string> = { "5273": "user", "5274": "agent", "5275": "reviewer", "5276": "admin" };

export function getClientApp(): string {
  return (import.meta as any).env?.VITE_CLIENT_APP || PORT_APP[window.location.port] || "user";
}

export function csrfCookieName(): string {
  return `salebot_csrf_${getClientApp()}`;
}

export function getCookie(name: string): string {
  return document.cookie.split("; ").find((item) => item.startsWith(`${name}=`))?.split("=").slice(1).join("=") ?? "";
}

export async function request<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const url = path.startsWith("/api/") || path.startsWith("/health") || path.startsWith("/internal") ? path : `/api/v1${path}`;
  const headers = new Headers(options.headers);
  headers.set("X-Client-App", getClientApp());
  if (options.body && !(options.body instanceof FormData) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  if (options.method && !["GET", "HEAD", "OPTIONS"].includes(options.method.toUpperCase())) {
    headers.set("X-CSRF-Token", getCookie(csrfCookieName()) || getCookie("salebot_csrf"));
  }
  const response = await fetch(url, { ...options, headers, credentials: "include" });
  const contentType = response.headers.get("content-type") ?? "";
  // 仅 application/json 走解析；application/x-ndjson 等含 "json" 子串的按文本返回
  const body = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new CustomEvent("salebot:unauthorized"));
    throw new ApiError(response.status, body?.code ?? "HTTP_ERROR", body?.message ?? `HTTP ${response.status}`, body?.data);
  }
  if (body && typeof body === "object" && "data" in body) return body.data as T;
  return body as T;
}

export async function downloadFile(path: string, filename: string): Promise<void> {
  const url = path.startsWith("/api/") ? path : `/api/v1${path}`;
  const response = await fetch(url, {
    headers: { "X-Client-App": getClientApp() },
    credentials: "include",
  });
  if (!response.ok) {
    if (response.status === 401) window.dispatchEvent(new CustomEvent("salebot:unauthorized"));
    throw new ApiError(response.status, "HTTP_ERROR", `下载失败 HTTP ${response.status}`);
  }
  const blob = await response.blob();
  const objectUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(objectUrl), 1000);
}

export const api = {
  get: <T = unknown>(path: string) => request<T>(path),
  post: <T = unknown>(path: string, body?: unknown) => request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) }),
  put: <T = unknown>(path: string, body?: unknown) => request<T>(path, { method: "PUT", body: JSON.stringify(body ?? {}) }),
  patch: <T = unknown>(path: string, body?: unknown) => request<T>(path, { method: "PATCH", body: JSON.stringify(body ?? {}) }),
  delete: <T = unknown>(path: string) => request<T>(path, { method: "DELETE" }),
  upload: <T = unknown>(path: string, file: File, fields: Record<string, string> = {}) => {
    const form = new FormData();
    form.append("file", file);
    for (const [key, value] of Object.entries(fields)) form.append(key, value);
    return request<T>(path, { method: "POST", body: form });
  },
  uploadMany: <T = unknown>(path: string, files: File[], fields: Record<string, string> = {}, fieldName = "files") => {
    const form = new FormData();
    for (const file of files) form.append(fieldName, file);
    for (const [key, value] of Object.entries(fields)) form.append(key, value);
    return request<T>(path, { method: "POST", body: form });
  },
};

export function installTelemetry(app: string) {
  const send = (path: string, body: Record<string, unknown>) => {
    void fetch(`/api/v1${path}`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Client-App": getClientApp() },
      body: JSON.stringify(body),
      keepalive: true,
    }).catch(() => undefined);
  };
  window.addEventListener("error", (event) => {
    send("/observability/client-errors", { app, message: event.message, stack: event.error?.stack ?? "", url: window.location.pathname });
  });
  window.addEventListener("unhandledrejection", (event) => {
    const reason = event.reason instanceof Error ? event.reason : new Error(String(event.reason));
    send("/observability/client-errors", { app, message: reason.message, stack: reason.stack ?? "", url: window.location.pathname });
  });
  if ("PerformanceObserver" in window) {
    const observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) {
        send("/observability/web-vitals", {
          app,
          metric: entry.name === "first-contentful-paint" ? "FCP" : "LCP",
          value: entry.startTime,
          url: window.location.pathname,
        });
      }
    });
    observer.observe({ type: "paint", buffered: true });
    observer.observe({ type: "largest-contentful-paint", buffered: true });
  }
}
