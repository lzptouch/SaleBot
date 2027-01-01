import { QueryClientProvider } from "@tanstack/react-query";
import { Stack } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { AuthProvider, useAuth } from "../src/shared/auth/AuthProvider";
import { AuthGuard } from "../src/shared/navigation/AuthGuard";
import { PrivacyGate } from "../src/shared/privacy/PrivacyGate";
import { PushProvider } from "../src/shared/push/PushProvider";
import { queryClient } from "../src/shared/query/client";
import { RealtimeProvider } from "../src/shared/realtime/RealtimeProvider";
import { LoadingScreen } from "../src/shared/ui/components";
import { colors } from "../src/shared/ui/theme";

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <QueryClientProvider client={queryClient}>
        <StatusBar style="dark" />
        <PrivacyGate>
          <AuthProvider>
            <RealtimeProvider>
              <RootNavigator />
            </RealtimeProvider>
          </AuthProvider>
        </PrivacyGate>
      </QueryClientProvider>
    </SafeAreaProvider>
  );
}

function RootNavigator() {
  const { status } = useAuth();
  if (status === "loading") {
    return <LoadingScreen message="正在恢复登录状态…" />;
  }
  return (
    <>
      <AuthGuard />
      <PushProvider>
        <Stack
          screenOptions={{
            headerShown: false,
            contentStyle: { backgroundColor: colors.background },
          }}
        />
      </PushProvider>
    </>
  );
}
