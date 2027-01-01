import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AppState, Platform } from "react-native";
import Constants from "expo-constants";
import { useRouter } from "expo-router";
import type { NotificationResponse } from "expo-notifications";

import { useAuth } from "../auth/AuthProvider";
import { apiClient } from "../auth/authClient";
import { isPublicPath, sanitizeInternalPath } from "../navigation/routePolicy";
import { getDeviceId } from "../storage/tokenStore";

export type PushPermission = "granted" | "denied" | "undetermined" | "unsupported";

type MobileDeviceResponse = {
  id: string;
  install_id: string;
  push_permission: PushPermission;
  push_enabled: boolean;
  push_token_registered: boolean;
  push_error?: string;
};

type PushContextValue = {
  supported: boolean;
  permission: PushPermission;
  registered: boolean;
  pushEnabled: boolean;
  busy: boolean;
  lastError: string;
  enablePush: () => Promise<void>;
  refreshDevice: () => Promise<void>;
};

type NativePermission = {
  permission: PushPermission;
  token: string;
  error: string;
};

const PushContext = createContext<PushContextValue | null>(null);

function projectId(): string {
  const extra = Constants.expoConfig?.extra as { eas?: { projectId?: string } } | undefined;
  return process.env.EXPO_PUBLIC_EAS_PROJECT_ID || extra?.eas?.projectId || "";
}

async function inspectNativePermission(requestPermission: boolean): Promise<NativePermission> {
  if (Platform.OS === "web") return { permission: "unsupported", token: "", error: "" };
  try {
    const Notifications = await import("expo-notifications");
    if (requestPermission) {
      const current = await Notifications.getPermissionsAsync();
      if (!current.granted) await Notifications.requestPermissionsAsync();
    }
    const current = await Notifications.getPermissionsAsync();
    if (!current.granted) {
      return {
        permission: current.canAskAgain ? "undetermined" : "denied",
        token: "",
        error: current.canAskAgain ? "" : "通知权限未开启，请在系统设置中允许",
      };
    }
    const id = projectId();
    if (!id) {
      return {
        permission: "granted",
        token: "",
        error: "未配置 EAS 项目 ID，无法获取系统推送令牌；仍可保存通知偏好",
      };
    }
    try {
      const result = await Notifications.getExpoPushTokenAsync({ projectId: id });
      return { permission: "granted", token: result.data, error: "" };
    } catch (caught) {
      return {
        permission: "granted",
        token: "",
        error: caught instanceof Error ? caught.message : "无法获取系统推送令牌",
      };
    }
  } catch (caught) {
    return {
      permission: "undetermined",
      token: "",
      error: caught instanceof Error ? caught.message : "系统通知模块不可用",
    };
  }
}

async function registerMobileDevice(info: NativePermission): Promise<MobileDeviceResponse> {
  const install_id = await getDeviceId();
  return apiClient.post<MobileDeviceResponse>("/api/v1/mobile/devices", {
    install_id,
    platform: Platform.OS,
    app_version: Constants.expoConfig?.version ?? "0.1.0",
    push_permission: info.permission,
    push_enabled: info.permission === "granted" && !!info.token,
    push_error: info.error,
    ...(info.token ? { push_provider: "expo", push_token: info.token } : {}),
  });
}

export function usePush(): PushContextValue {
  const context = useContext(PushContext);
  if (!context) throw new Error("usePush must be used inside PushProvider");
  return context;
}

/**
 * 在会话恢复之后注册当前设备与处理推送点击。
 * 通知权限只在用户主动点击「开启系统通知」时请求，不在首次登录时强弹。
 */
export function PushProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const { status } = useAuth();
  const statusRef = useRef(status);
  statusRef.current = status;
  const sequenceRef = useRef(0);
  const pendingLinkRef = useRef<string | null>(null);
  const [permission, setPermission] = useState<PushPermission>(
    Platform.OS === "web" ? "unsupported" : "undetermined",
  );
  const [registered, setRegistered] = useState(false);
  const [pushEnabled, setPushEnabled] = useState(false);
  const [busy, setBusy] = useState(false);
  const [lastError, setLastError] = useState("");

  const syncDevice = useCallback(async (requestPermission: boolean) => {
    if (statusRef.current !== "authenticated") return;
    const sequence = ++sequenceRef.current;
    setBusy(true);
    try {
      const info = await inspectNativePermission(requestPermission);
      if (sequence !== sequenceRef.current) return;
      setPermission(info.permission);
      setLastError(info.error);
      const device = await registerMobileDevice(info);
      if (sequence !== sequenceRef.current) return;
      setRegistered(true);
      setPushEnabled(Boolean(device.push_enabled));
    } catch (caught) {
      if (sequence !== sequenceRef.current) return;
      setRegistered(false);
      setPushEnabled(false);
      setLastError(caught instanceof Error ? caught.message : "设备推送注册失败");
    } finally {
      if (sequence === sequenceRef.current) setBusy(false);
    }
  }, []);

  const enablePush = useCallback(async () => {
    if (Platform.OS === "web") {
      setLastError("Web 预览不支持系统通知，请在 iOS/Android 安装包中开启");
      return;
    }
    await syncDevice(true);
  }, [syncDevice]);

  const refreshDevice = useCallback(async () => {
    await syncDevice(false);
  }, [syncDevice]);

  const navigateFromNotification = useCallback((link: string) => {
    if (statusRef.current === "authenticated") {
      router.push(link);
    } else if (statusRef.current === "anonymous") {
      if (isPublicPath(link)) router.push(link);
      else router.replace({ pathname: "/login", params: { next: link } });
    } else {
      pendingLinkRef.current = link;
    }
  }, [router]);

  useEffect(() => {
    if (status === "authenticated") {
      void syncDevice(false);
    } else {
      sequenceRef.current += 1;
      setRegistered(false);
      setPushEnabled(false);
      setBusy(false);
    }
  }, [status, syncDevice]);

  useEffect(() => {
    if (status === "authenticated" && pendingLinkRef.current) {
      const link = pendingLinkRef.current;
      pendingLinkRef.current = null;
      router.push(link);
    } else if (status === "anonymous" && pendingLinkRef.current) {
      const link = pendingLinkRef.current;
      pendingLinkRef.current = null;
      if (isPublicPath(link)) router.push(link);
      else router.replace({ pathname: "/login", params: { next: link } });
    }
  }, [router, status]);

  useEffect(() => {
    const subscription = AppState.addEventListener("change", (next) => {
      if (next === "active" && statusRef.current === "authenticated") {
        void syncDevice(false);
      }
    });
    return () => subscription.remove();
  }, [syncDevice]);

  useEffect(() => {
    if (Platform.OS === "web") return;
    let active = true;
    let responseSubscription: { remove: () => void } | undefined;
    (async () => {
      const Notifications = await import("expo-notifications");
      Notifications.setNotificationHandler({
        handleNotification: async () => ({
          shouldShowBanner: true,
          shouldShowList: true,
          shouldPlaySound: true,
          shouldSetBadge: false,
        }),
      });
      if (Platform.OS === "android") {
        await Notifications.setNotificationChannelAsync("default", {
          name: "一般通知",
          importance: Notifications.AndroidImportance.DEFAULT,
        });
      }
      const handleResponse = (response: NotificationResponse) => {
        const data = response.notification.request.content.data as { deep_link?: unknown } | undefined;
        const link = sanitizeInternalPath(data?.deep_link);
        if (link) navigateFromNotification(link);
      };
      responseSubscription = Notifications.addNotificationResponseReceivedListener(handleResponse);
      const initialResponse = await Notifications.getLastNotificationResponseAsync();
      if (initialResponse) {
        handleResponse(initialResponse);
        await Notifications.clearLastNotificationResponseAsync();
      }
    })().catch((caught) => {
      if (active) setLastError(caught instanceof Error ? caught.message : "通知监听初始化失败");
    });
    return () => {
      active = false;
      responseSubscription?.remove();
    };
  }, [navigateFromNotification]);

  const value = useMemo<PushContextValue>(
    () => ({
      supported: Platform.OS !== "web",
      permission,
      registered,
      pushEnabled,
      busy,
      lastError,
      enablePush,
      refreshDevice,
    }),
    [busy, enablePush, lastError, permission, pushEnabled, refreshDevice, registered],
  );

  return <PushContext.Provider value={value}>{children}</PushContext.Provider>;
}
