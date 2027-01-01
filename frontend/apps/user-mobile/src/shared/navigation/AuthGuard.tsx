import { useEffect } from "react";
import { usePathname, useRouter } from "expo-router";

import { useAuth } from "../auth/AuthProvider";
import { isPublicPath, sanitizeInternalPath } from "./routePolicy";

/**
 * 全局登录守卫：匿名访问受保护深链时带着 next 去登录，登录后回跳。
 * 冷启动时 RootNavigator 会等会话恢复完再挂载页面，避免未授权请求闪报。
 */
export function AuthGuard() {
  const { status } = useAuth();
  const pathname = usePathname();
  const router = useRouter();

  useEffect(() => {
    if (status === "anonymous" && !isPublicPath(pathname)) {
      const next = sanitizeInternalPath(pathname);
      if (next) router.replace({ pathname: "/login", params: { next } });
      else router.replace("/login");
    } else if (status === "error" && !isPublicPath(pathname)) {
      router.replace("/");
    }
  }, [pathname, router, status]);

  return null;
}
