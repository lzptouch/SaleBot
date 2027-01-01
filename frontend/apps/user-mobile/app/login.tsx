import { Redirect, useLocalSearchParams } from "expo-router";

import { useAuth } from "../src/shared/auth/AuthProvider";
import { LoginScreen } from "../src/features/auth/LoginScreen";
import { safeNextPath } from "../src/shared/navigation/routePolicy";
import { LoadingScreen } from "../src/shared/ui/components";

export default function LoginRoute() {
  const { status } = useAuth();
  const params = useLocalSearchParams<{ next?: string | string[] }>();
  const rawNext = Array.isArray(params.next) ? params.next[0] : params.next;
  const next = safeNextPath(rawNext);

  if (status === "loading") return <LoadingScreen message="正在检查登录状态…" />;
  if (status === "authenticated") return <Redirect href={next ?? "/(tabs)"} />;
  return <LoginScreen />;
}
