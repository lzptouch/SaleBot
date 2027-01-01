import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { RefreshControl, ScrollView, StyleSheet, Switch, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { usePush, type PushPermission } from "../../shared/push/PushProvider";
import {
  AppButton,
  Badge,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type NotificationPreferences = {
  message: boolean;
  order: boolean;
  after_sale: boolean;
  system: boolean;
  marketing: boolean;
};

const PERMISSION_LABELS: Record<PushPermission, string> = {
  granted: "系统通知已授权",
  denied: "系统通知已拒绝",
  undetermined: "尚未请求通知权限",
  unsupported: "当前环境不支持系统通知",
};

const PREFERENCE_ROWS: Array<{
  key: keyof NotificationPreferences;
  title: string;
  subtitle: string;
  locked?: boolean;
}> = [
  { key: "message", title: "会话消息", subtitle: "销售顾问、售后客服或智能客服的新回复" },
  { key: "order", title: "订单状态", subtitle: "支付、发货、取消和退款完成等重要进展" },
  { key: "after_sale", title: "退款与售后", subtitle: "审核、退货签收和退款结果变化" },
  { key: "system", title: "系统与安全通知", subtitle: "账号与交易安全类通知，始终开启", locked: true },
  { key: "marketing", title: "营销活动", subtitle: "优惠活动、优惠券和运营推荐，默认关闭，可随时关闭" },
];

export function NotificationPreferencesScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const push = usePush();
  const [preferences, setPreferences] = useState<NotificationPreferences | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const preferencesQuery = useQuery({
    queryKey: ["mobile", "notification-preferences"],
    queryFn: () => apiClient.get<NotificationPreferences>("/api/v1/mobile/notification-preferences"),
  });

  useEffect(() => {
    if (preferencesQuery.data) setPreferences(preferencesQuery.data);
  }, [preferencesQuery.data]);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  async function save() {
    if (!preferences || saving) return;
    setSaving(true);
    setError("");
    setNotice("");
    try {
      const updated = await apiClient.patch<NotificationPreferences>(
        "/api/v1/mobile/notification-preferences",
        { ...preferences, system: true },
      );
      setPreferences(updated);
      queryClient.setQueryData(["mobile", "notification-preferences"], updated);
      setNotice("通知偏好已保存");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存通知偏好失败");
    } finally {
      setSaving(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="通知设置" subtitle="系统推送与通知类别偏好" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={preferencesQuery.isRefetching || push.busy}
            onRefresh={() => {
              void preferencesQuery.refetch();
              void push.refreshDevice();
            }}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {push.lastError ? <ErrorBanner message={push.lastError} /> : null}

        <View style={styles.card}>
          <View style={styles.titleRow}>
            <Text style={styles.cardTitle}>本机系统通知</Text>
            <Badge
              label={push.pushEnabled ? "推送已就绪" : "未启用推送"}
              tone={push.pushEnabled ? "success" : "warning"}
            />
          </View>
          {push.supported ? (
            <>
              <Text style={styles.bodyText}>
                {PERMISSION_LABELS[push.permission]}。只有系统通知权限已授权且成功获取推送令牌时，后台才能向这台设备发送提醒。
              </Text>
              <Text style={styles.bodyText}>
                设备注册状态：{push.registered ? "已注册" : "未注册"}。拒绝通知权限后仍可登录和使用全部功能，随时可回到本页重新授权。
              </Text>
              <AppButton
                title={push.permission === "granted" ? "刷新推送令牌" : "开启系统通知"}
                variant="secondary"
                loading={push.busy}
                onPress={() => void push.enablePush()}
              />
              <Text style={styles.hint}>
                推送通道：Expo / APNs / FCM。中国大陆 Android 厂商通道需要对应原生构建与厂商资质，当前未配置真实通道时不会伪造推送成功。
              </Text>
            </>
          ) : (
            <>
              <Text style={styles.bodyText}>
                Web 预览环境不支持系统通知推送。你仍可保存服务端通知偏好；iOS/Android 安装包在用户主动授权并配置推送凭据后可接收提醒。
              </Text>
              <Text style={styles.hint}>当前安装记录：{push.registered ? "已登记" : "未登记"}。原生安装包授权后可用于接收推送。</Text>
            </>
          )}
        </View>

        <View style={styles.card}>
          <Text style={styles.cardTitle}>接收哪些通知</Text>
          {preferencesQuery.isLoading ? (
            <LoadingView message="正在加载通知偏好…" />
          ) : preferencesQuery.isError ? (
            <ErrorBanner
              message={preferencesQuery.error instanceof Error ? preferencesQuery.error.message : "通知偏好加载失败"}
              onRetry={() => void preferencesQuery.refetch()}
            />
          ) : preferences ? (
            <>
              {PREFERENCE_ROWS.map((row) => (
                <View key={row.key} style={styles.preferenceRow}>
                  <View style={styles.preferenceText}>
                    <Text style={styles.preferenceTitle}>{row.title}</Text>
                    <Text style={styles.preferenceSubtitle}>{row.subtitle}</Text>
                  </View>
                  <Switch
                    accessibilityLabel={row.title}
                    accessibilityRole="switch"
                    disabled={!!row.locked || saving}
                    value={row.locked ? true : preferences[row.key]}
                    onValueChange={(value) => {
                      if (row.locked) return;
                      setPreferences((current) => (current ? { ...current, [row.key]: value } : current));
                      setNotice("");
                    }}
                    trackColor={{ false: colors.border, true: colors.primary }}
                    thumbColor={colors.white}
                  />
                </View>
              ))}
              <Text style={styles.hint}>
                营销活动默认关闭；打开并保存即表示同意接收营销推送，之后关闭开关并保存即可撤回。系统与安全通知不能关闭。
              </Text>
              <AppButton
                title="保存通知偏好"
                loading={saving}
                disabled={!preferences}
                onPress={() => void save()}
              />
            </>
          ) : null}
        </View>

        <View style={styles.noteCard}>
          <Text style={styles.noteTitle}>隐私与锁屏</Text>
          <Text style={styles.noteText}>
            推送标题和正文使用通用提示，不包含聊天全文、收货地址、手机号或支付明细；点击后进入对应页面再重新获取最新状态。
          </Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  titleRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.md },
  cardTitle: { color: colors.text, fontSize: 16, fontWeight: "800", flex: 1 },
  bodyText: { color: colors.muted, fontSize: 13, lineHeight: 21 },
  hint: { color: colors.muted, fontSize: 12, lineHeight: 19 },
  preferenceRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  preferenceText: { flex: 1, gap: 3 },
  preferenceTitle: { color: colors.text, fontSize: 14, fontWeight: "700" },
  preferenceSubtitle: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  noteCard: {
    backgroundColor: colors.primarySoft,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.xs,
  },
  noteTitle: { color: colors.text, fontSize: 14, fontWeight: "800" },
  noteText: { color: colors.muted, fontSize: 13, lineHeight: 21 },
});
