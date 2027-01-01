import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { KeyboardAvoidingView, Platform, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { authErrorMessage, useAuth } from "../../shared/auth/AuthProvider";
import { unregisterCurrentInstall } from "../../shared/push/device";
import {
  AppButton,
  Badge,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type DeletionBlocker = {
  code: string;
  label: string;
  count: number;
  message: string;
};

type DeletionStatus = {
  status: "none" | "pending" | "cancelled" | "completed";
  can_request: boolean;
  blockers: DeletionBlocker[];
  requested_at?: string | null;
  scheduled_for?: string | null;
  cancelled_at?: string | null;
  completed_at?: string | null;
  reason?: string;
  blocked_reason?: string;
  last_error?: string;
};

function formatLongDateTime(value?: string | null): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

function blockerAction(code: string): string {
  if (code === "active_orders") return "查看订单";
  if (code === "active_refunds") return "查看售后";
  if (code === "open_tickets") return "查看工单";
  return "联系客服";
}

export function AccountSecurityScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { account, clearLocalSession } = useAuth();
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [reason, setReason] = useState("");
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [confirmRevokeAll, setConfirmRevokeAll] = useState(false);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const statusQuery = useQuery({
    queryKey: ["account", "deletion"],
    queryFn: () => apiClient.get<DeletionStatus>("/api/v1/auth/account/deletion"),
  });
  const status = statusQuery.data;
  const pending = status?.status === "pending";
  const blockers = status?.blockers ?? [];
  const canRequest = !!status && status.can_request && !pending && blockers.length === 0;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  function openBlocker(code: string) {
    if (code === "active_orders") router.push("/orders");
    else if (code === "active_refunds") router.push("/after-sales");
    else if (code === "open_tickets") router.push("/support/tickets");
    else router.push("/messages/service");
  }

  function prepareDelete() {
    if (busy) return;
    setError("");
    if (!password) {
      setError("请输入当前登录密码");
      return;
    }
    if (account?.mfa_enabled && !mfaCode.trim()) {
      setError("请输入 MFA 动态验证码");
      return;
    }
    setConfirmDelete(true);
  }

  async function submitDelete() {
    if (busy) return;
    setBusy("delete");
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<DeletionStatus>("/api/v1/auth/account/deletion", {
        password,
        reason: reason.trim(),
        ...(account?.mfa_enabled ? { mfa_code: mfaCode.trim() } : {}),
      });
      queryClient.setQueryData(["account", "deletion"], result);
      setPassword("");
      setMfaCode("");
      setReason("");
      setConfirmDelete(false);
      setNotice("注销申请已提交，进入 7 天冷静期；期内可随时撤销");
    } catch (caught) {
      setError(authErrorMessage(caught));
    } finally {
      setBusy("");
    }
  }

  async function cancelDelete() {
    if (busy) return;
    setBusy("cancel");
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<DeletionStatus>("/api/v1/auth/account/deletion/cancel", {});
      queryClient.setQueryData(["account", "deletion"], result);
      setNotice("注销申请已撤销，账号可继续使用");
    } catch (caught) {
      setError(authErrorMessage(caught));
    } finally {
      setBusy("");
    }
  }

  async function revokeAllDevices() {
    if (busy) return;
    setBusy("revoke");
    setError("");
    try {
      await unregisterCurrentInstall();
      await apiClient.post("/api/v1/auth/mobile/revoke-all", {});
      await clearLocalSession();
      router.replace({
        pathname: "/login",
        params: { notice: "已退出全部设备，请重新登录" },
      });
    } catch (caught) {
      setError(authErrorMessage(caught));
      setBusy("");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="账号与安全" subtitle="登录凭证、设备会话与账号注销" onBack={back} />
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <ScrollView
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
          refreshControl={
            <RefreshControl
              refreshing={statusQuery.isRefetching}
              onRefresh={() => void statusQuery.refetch()}
              tintColor={colors.primary}
              colors={[colors.primary]}
            />
          }
        >
          {error ? <ErrorBanner message={error} /> : null}
          {notice ? <SuccessBanner message={notice} /> : null}

          <View style={styles.detailCard}>
            <Text style={styles.cardTitle}>当前账号</Text>
            <Text style={styles.accountName}>{account?.display_name || account?.username || "—"}</Text>
            <Text style={styles.muted}>@{account?.username ?? "—"}</Text>
            <Text style={styles.muted}>
              手机号：{account?.phone || "未绑定"} · 邮箱：{account?.email || "未绑定"}
            </Text>
            {account?.mfa_enabled ? <Badge label="已开启 MFA" tone="success" /> : null}
          </View>

          <View style={styles.linksRow}>
            <View style={styles.flex}>
              <AppButton
                title="修改登录密码"
                variant="secondary"
                onPress={() => router.push("/account/password")}
              />
            </View>
            <View style={styles.flex}>
              <AppButton
                title="隐私与权限"
                variant="secondary"
                onPress={() => router.push("/account/privacy")}
              />
            </View>
          </View>

          {statusQuery.isLoading ? (
            <LoadingView message="正在检查注销状态…" />
          ) : statusQuery.isError || !status ? (
            <ErrorBanner
              message={statusQuery.error instanceof Error ? statusQuery.error.message : "账号安全状态加载失败"}
              onRetry={() => void statusQuery.refetch()}
            />
          ) : pending ? (
            <>
              <View style={styles.pendingCard}>
                <View style={styles.titleRow}>
                  <Text style={styles.cardTitle}>注销申请已提交</Text>
                  <Badge label="冷静期" tone="warning" />
                </View>
                <Text style={styles.bodyText}>
                  冷静期内仍可登录和使用服务。到期后若没有阻断事项，将退出全部设备并执行个人数据清理。
                </Text>
                <View style={styles.infoRow}>
                  <Text style={styles.infoLabel}>申请时间</Text>
                  <Text style={styles.infoValue}>{formatLongDateTime(status.requested_at)}</Text>
                </View>
                <View style={styles.infoRow}>
                  <Text style={styles.infoLabel}>计划执行</Text>
                  <Text style={styles.infoValue}>{formatLongDateTime(status.scheduled_for)}</Text>
                </View>
                {status.reason ? (
                  <View style={styles.infoRow}>
                    <Text style={styles.infoLabel}>注销原因</Text>
                    <Text style={styles.infoValue}>{status.reason}</Text>
                  </View>
                ) : null}
                {status.blocked_reason ? (
                  <Text style={styles.warningText}>到期检查发现阻断项：{status.blocked_reason}，暂未执行。</Text>
                ) : null}
                {status.last_error ? (
                  <Text style={styles.warningText}>上次执行失败：{status.last_error}</Text>
                ) : null}
                <AppButton
                  title="撤销注销申请"
                  variant="secondary"
                  loading={busy === "cancel"}
                  disabled={!!busy}
                  onPress={() => void cancelDelete()}
                />
              </View>
              {blockers.length ? (
                <View style={styles.blockerCard}>
                  <Text style={styles.cardTitle}>当前存在阻断事项</Text>
                  <Text style={styles.bodyText}>
                    这些事项处理完之前，到期任务不会删除账号。你仍可撤销申请或先处理它们。
                  </Text>
                  {blockers.map((blocker) => (
                    <View key={blocker.code} style={styles.blockerRow}>
                      <View style={styles.flex}>
                        <Text style={styles.blockerTitle}>{blocker.label} · {blocker.count} 项</Text>
                        <Text style={styles.muted}>{blocker.message}</Text>
                      </View>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`处理阻断项 ${blocker.label}`}
                        onPress={() => openBlocker(blocker.code)}
                        style={styles.blockerAction}
                      >
                        <Text style={styles.linkText}>{blockerAction(blocker.code)} ›</Text>
                      </Pressable>
                    </View>
                  ))}
                </View>
              ) : null}
            </>
          ) : (
            <>
              {blockers.length ? (
                <View style={styles.blockerCard}>
                  <View style={styles.titleRow}>
                    <Text style={styles.cardTitle}>暂不能注销账号</Text>
                    <Badge label={`${blockers.length} 项待处理`} tone="danger" />
                  </View>
                  <Text style={styles.bodyText}>请先处理以下事项，完成后刷新本页再提交注销申请。</Text>
                  {blockers.map((blocker) => (
                    <View key={blocker.code} style={styles.blockerRow}>
                      <View style={styles.flex}>
                        <Text style={styles.blockerTitle}>{blocker.label} · {blocker.count} 项</Text>
                        <Text style={styles.muted}>{blocker.message}</Text>
                      </View>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`处理阻断项 ${blocker.label}`}
                        onPress={() => openBlocker(blocker.code)}
                        style={styles.blockerAction}
                      >
                        <Text style={styles.linkText}>{blockerAction(blocker.code)} ›</Text>
                      </Pressable>
                    </View>
                  ))}
                </View>
              ) : null}

              <View style={styles.detailCard}>
                <Text style={styles.cardTitle}>注销账号</Text>
                <Text style={styles.bodyText}>
                  提交后进入 7 天冷静期，期间可登录并撤销。到期后将退出全部设备，删除或匿名化你的账号资料、地址、优惠券、消息、聊天、评价和积分等个人数据。
                </Text>
                <Text style={styles.bodyText}>
                  订单、支付和退款等财务记录按法定义务保留，但收货人、联系方式和支付渠道明细会被清除或替换。存在未完成订单、退款/售后、提现或未关闭工单时不会执行注销。
                </Text>
                {status.status === "cancelled" ? (
                  <Text style={styles.muted}>上次注销申请已撤销，可以重新申请。</Text>
                ) : null}
                {blockers.length === 0 ? (
                  <View style={styles.form}>
                    <TextField
                      label="当前登录密码"
                      placeholder="请输入当前密码以再次验证身份"
                      secureTextEntry
                      autoComplete="current-password"
                      editable={!busy}
                      value={password}
                      onChangeText={setPassword}
                    />
                    {account?.mfa_enabled ? (
                      <TextField
                        label="MFA 动态验证码"
                        placeholder="请输入 6 位动态码"
                        keyboardType="number-pad"
                        maxLength={6}
                        autoComplete="one-time-code"
                        editable={!busy}
                        value={mfaCode}
                        onChangeText={setMfaCode}
                      />
                    ) : null}
                    <TextField
                      label="注销原因（选填）"
                      placeholder="帮助我们了解你注销的原因"
                      maxLength={200}
                      editable={!busy}
                      value={reason}
                      onChangeText={setReason}
                    />
                    {confirmDelete ? (
                      <View style={styles.confirmBox}>
                        <Text style={styles.confirmTitle}>确认提交注销申请？</Text>
                        <Text style={styles.confirmText}>账号会进入 7 天冷静期。到期执行前会再次检查阻断事项；执行后不可恢复。</Text>
                        <View style={styles.formActions}>
                          <View style={styles.flex}>
                            <AppButton
                              title="确认提交注销"
                              loading={busy === "delete"}
                              disabled={!!busy}
                              onPress={() => void submitDelete()}
                            />
                          </View>
                          <View style={styles.flex}>
                            <AppButton
                              title="再想想"
                              variant="secondary"
                              disabled={!!busy}
                              onPress={() => setConfirmDelete(false)}
                            />
                          </View>
                        </View>
                      </View>
                    ) : (
                      <AppButton
                        title="申请注销账号"
                        disabled={!canRequest || !password || (!!account?.mfa_enabled && !mfaCode.trim()) || !!busy}
                        onPress={prepareDelete}
                      />
                    )}
                  </View>
                ) : (
                  <AppButton
                    title="刷新阻断事项"
                    variant="secondary"
                    loading={statusQuery.isRefetching}
                    onPress={() => void statusQuery.refetch()}
                  />
                )}
              </View>
            </>
          )}

          <View style={styles.detailCard}>
            <Text style={styles.cardTitle}>退出全部设备</Text>
            <Text style={styles.bodyText}>撤销该账号在所有设备上的登录会话，包括当前设备，之后需要重新输入密码登录。</Text>
            {confirmRevokeAll ? (
              <View style={styles.confirmBox}>
                <Text style={styles.confirmTitle}>确认退出全部设备？</Text>
                <Text style={styles.confirmText}>当前设备会立即退出，未完成的表单内容不会保留。</Text>
                <View style={styles.formActions}>
                  <View style={styles.flex}>
                    <AppButton
                      title="确认退出全部设备"
                      loading={busy === "revoke"}
                      disabled={!!busy}
                      onPress={() => void revokeAllDevices()}
                    />
                  </View>
                  <View style={styles.flex}>
                    <AppButton
                      title="取消"
                      variant="secondary"
                      disabled={!!busy}
                      onPress={() => setConfirmRevokeAll(false)}
                    />
                  </View>
                </View>
              </View>
            ) : (
              <AppButton
                title="退出全部设备"
                variant="secondary"
                disabled={!!busy}
                onPress={() => setConfirmRevokeAll(true)}
              />
            )}
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  detailCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  pendingCard: {
    backgroundColor: "#FFFAEB",
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: "#FEDF89",
    padding: spacing.lg,
    gap: spacing.sm,
  },
  blockerCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  titleRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.md },
  cardTitle: { color: colors.text, fontSize: 16, fontWeight: "800", flex: 1 },
  accountName: { color: colors.text, fontSize: 20, fontWeight: "800" },
  muted: { color: colors.muted, fontSize: 13, lineHeight: 20 },
  bodyText: { color: colors.muted, fontSize: 13, lineHeight: 21 },
  infoRow: { flexDirection: "row", justifyContent: "space-between", gap: spacing.lg },
  infoLabel: { color: colors.muted, fontSize: 13 },
  infoValue: { color: colors.text, fontSize: 13, fontWeight: "600", flex: 1, textAlign: "right" },
  warningText: { color: colors.danger, fontSize: 13, lineHeight: 20 },
  linksRow: { flexDirection: "row", gap: spacing.md },
  blockerRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  blockerTitle: { color: colors.text, fontSize: 14, fontWeight: "700" },
  blockerAction: { paddingVertical: spacing.sm, paddingLeft: spacing.sm },
  linkText: { color: colors.primary, fontSize: 13, fontWeight: "700" },
  form: { gap: spacing.md, marginTop: spacing.xs },
  confirmBox: { gap: spacing.sm, borderRadius: radii.md, backgroundColor: colors.subtle, padding: spacing.md },
  confirmTitle: { color: colors.text, fontSize: 14, fontWeight: "800" },
  confirmText: { color: colors.muted, fontSize: 13, lineHeight: 20 },
  formActions: { flexDirection: "row", gap: spacing.md },
});
