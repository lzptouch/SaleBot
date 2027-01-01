import { Redirect } from "expo-router";

import { BootErrorScreen } from "../src/features/auth/BootErrorScreen";
import { useAuth } from "../src/shared/auth/AuthProvider";
import { LoadingScreen } from "../src/shared/ui/components";

export default function IndexRoute() {
  const { status } = useAuth();

  if (status === "loading") return <LoadingScreen message="正在恢复登录状态…" />;
  if (status === "authenticated") return <Redirect href="/(tabs)" />;
  if (status === "error") return <BootErrorScreen />;
  return <Redirect href="/login" />;
}
