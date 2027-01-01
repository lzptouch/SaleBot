const PUBLIC_PATHS = new Set(["/", "/login", "/forgot-password", "/account/privacy"]);

/**
 * 只接受 App 内站内路由或 salebot:// 深链，拒绝外链、协议相对地址与控制字符。
 * 该函数只决定导航目标；真正数据仍由目标页面用当前会话重新鉴权获取。
 */
export function sanitizeInternalPath(value: unknown): string | null {
  let raw = typeof value === "string" ? value.trim() : "";
  if (!raw) return null;
  if (/^salebot:\/\//i.test(raw)) {
    raw = `/${raw.slice("salebot://".length).replace(/^\/+/, "")}`;
  } else if (/^[a-z][a-z0-9+.-]*:/i.test(raw)) {
    return null;
  }
  if (!raw.startsWith("/") || raw.startsWith("//")) return null;
  if (/[\r\n\\]/.test(raw)) return null;
  return raw;
}

export function isPublicPath(pathname: string): boolean {
  return PUBLIC_PATHS.has(pathname);
}

/** 登录成功后的回跳目标；避免把登录/找回密码本身作为 next 造成循环。 */
export function safeNextPath(value: unknown): string | null {
  const path = sanitizeInternalPath(value);
  if (!path || path === "/login" || path === "/forgot-password") return null;
  return path;
}
