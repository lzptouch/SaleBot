import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useFocusEffect, useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";
import type { MallBalance } from "@salebot/types";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import {
  AppButton,
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "../mall/format";
import {
  WITHDRAW_CHANNEL_LABELS,
  WITHDRAW_STATUS_LABELS,
  withdrawStatusTone,
  type WithdrawAccount,
  type WithdrawConfig,
  type WithdrawMemberProfile,
  type WithdrawRequest,
} from "./types";

type WithdrawData = {
  config: WithdrawConfig;
  accounts: WithdrawAccount[];
  requests: WithdrawRequest[];
  profile: WithdrawMemberProfile;
  balance: MallBalance;
};

function channelLabel(value: string): string {
  return WITHDRAW_CHANNEL_LABELS[value] ?? value;
}

function requestId(): string {
  return `withdraw-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

export function WithdrawScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [accountChannel, setAccountChannel] = useState("");
  const [accountInfo, setAccountInfo] = useState("");
  const [isDefault, setIsDefault] = useState(false);
  const [showAccountForm, setShowAccountForm] = useState(false);
  const [newPayPassword, setNewPayPassword] = useState("");
  const [currentPayPassword, setCurrentPayPassword] = useState("");
  const [showPayPasswordForm, setShowPayPasswordForm] = useState(false);
  const [amount, setAmount] = useState("");
  const [withdrawPassword, setWithdrawPassword] = useState("");
  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [manualAccount, setManualAccount] = useState(false);
  const [manualChannel, setManualChannel] = useState("");
  const [manualAccountInfo, setManualAccountInfo] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  const withdrawQuery = useQuery({
    queryKey: ["withdraw", "overview"],
    queryFn: async (): Promise<WithdrawData> => {
      const [config, accounts, requests, profile, balance] = await Promise.all([
        apiClient.get<WithdrawConfig>("/api/v1/mall/withdraw/config"),
        apiClient.get<{ items: WithdrawAccount[] }>("/api/v1/mall/withdraw/accounts"),
        apiClient.get<{ items: WithdrawRequest[] }>("/api/v1/mall/withdrawals?page=1&page_size=50"),
        apiClient.get<WithdrawMemberProfile>("/api/v1/mall/member/profile"),
        apiClient.get<MallBalance>("/api/v1/mall/balance"),
      ]);
      return {
        config,
        accounts: accounts.items ?? [],
        requests: requests.items ?? [],
        profile,
        balance,
      };
    },
  });
  const data = withdrawQuery.data;
  const config = data?.config;
  const accounts = useMemo(() => data?.accounts ?? [], [data]);
  const requests = data?.requests ?? [];
  const profile = data?.profile;
  const balance = data?.balance;
  const available = balance ? Math.max(0, Number(balance.balance) - Number(balance.frozen)) : 0;
  const channels = config?.channels ?? ["manual"];
  const effectiveManual = manualAccount || accounts.length === 0;

  useEffect(() => {
    if (!config) return;
    setAccountChannel((current) => current || config.channels[0] || "manual");
    setManualChannel((current) => current || config.channels[0] || "manual");
  }, [config]);

  useEffect(() => {
    if (!accounts.length) {
      setSelectedAccountId("");
      setManualAccount(true);
      return;
    }
    if (selectedAccountId && accounts.some((account) => account.id === selectedAccountId)) return;
    const preferred = accounts.find((account) => account.is_default) ?? accounts[0];
    setSelectedAccountId(preferred.id);
    setManualAccount(false);
  }, [accounts, selectedAccountId]);

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["withdraw", "overview"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  async function refresh() {
    setRefreshing(true);
    try {
      await queryClient.invalidateQueries({ queryKey: ["withdraw", "overview"] });
    } finally {
      setRefreshing(false);
    }
  }

  async function reload(message: string) {
    setError("");
    setNotice(message);
    await queryClient.invalidateQueries({ queryKey: ["withdraw", "overview"] });
  }

  async function savePayPassword() {
    if (busy) return;
    setError("");
    setNotice("");
    if (!/^\d{6}$/.test(newPayPassword)) {
      setError("支付密码必须为 6 位数字");
      return;
    }
    if (profile?.pay_password_set && !currentPayPassword) {
      setError("请输入原支付密码");
      return;
    }
    setBusy("pay-password");
    try {
      await apiClient.post("/api/v1/mall/member/pay-password", {
        password: newPayPassword,
        current_password: currentPayPassword,
      });
      setNewPayPassword("");
      setCurrentPayPassword("");
      setShowPayPasswordForm(false);
      await reload("支付密码已保存");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存支付密码失败");
    } finally {
      setBusy("");
    }
  }

  async function saveAccount() {
    if (busy) return;
    setError("");
    setNotice("");
    if (!accountInfo.trim()) {
      setError("请填写收款账户信息");
      return;
    }
    setBusy("account");
    try {
      await apiClient.post("/api/v1/mall/withdraw/accounts", {
        channel: accountChannel || "manual",
        account_info: accountInfo.trim(),
        is_default: isDefault,
      });
      setAccountInfo("");
      setIsDefault(false);
      setShowAccountForm(false);
      await reload("提现账户已保存");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存提现账户失败");
    } finally {
      setBusy("");
    }
  }

  async function removeAccount(accountId: string) {
    if (busy) return;
    setBusy(`account:${accountId}`);
    setError("");
    setNotice("");
    try {
      await apiClient.delete(`/api/v1/mall/withdraw/accounts/${encodeURIComponent(accountId)}`);
      setSelectedAccountId((current) => (current === accountId ? "" : current));
      await reload("提现账户已删除");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "删除提现账户失败");
    } finally {
      setBusy("");
    }
  }

  async function submitWithdrawal() {
    if (!config || !data || busy) return;
    setError("");
    setNotice("");
    if (!config.enabled) {
      setError("提现功能暂未开启");
      return;
    }
    if (!profile?.pay_password_set) {
      setError("请先设置支付密码");
      return;
    }
    const numeric = Number(amount);
    if (!Number.isFinite(numeric) || numeric <= 0) {
      setError("请输入正确的提现金额");
      return;
    }
    if (numeric < Number(config.min_amount)) {
      setError(`提现金额不能低于 ¥${formatMoney(config.min_amount)}`);
      return;
    }
    if (numeric > Number(config.max_amount)) {
      setError(`提现金额不能超过 ¥${formatMoney(config.max_amount)}`);
      return;
    }
    if (numeric > available) {
      setError(`提现金额不能超过可提现余额 ¥${formatMoney(available)}`);
      return;
    }
    if (!/^\d{6}$/.test(withdrawPassword)) {
      setError("请输入 6 位数字支付密码");
      return;
    }
    if (!effectiveManual && !selectedAccountId) {
      setError("请选择收款账户");
      return;
    }
    if (effectiveManual && !manualAccountInfo.trim()) {
      setError("请填写收款账户信息");
      return;
    }
    setBusy("apply");
    try {
      await apiClient.post("/api/v1/mall/withdrawals", {
        amount: numeric,
        pay_password: withdrawPassword,
        channel: effectiveManual ? manualChannel || channels[0] || "manual" : "",
        account_info: effectiveManual ? manualAccountInfo.trim() : "",
        request_id: requestId(),
        ...(!effectiveManual && selectedAccountId ? { withdraw_account_id: selectedAccountId } : {}),
      });
      setAmount("");
      setWithdrawPassword("");
      await reload("提现申请已提交，金额已冻结，等待审核");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "提现申请失败");
    } finally {
      setBusy("");
    }
  }

  async function cancelWithdrawal(requestId: string) {
    if (busy) return;
    setBusy(`cancel:${requestId}`);
    setError("");
    setNotice("");
    try {
      await apiClient.post(`/api/v1/mall/withdrawals/${encodeURIComponent(requestId)}/cancel`, {});
      await reload("已取消提现申请，冻结金额已解冻");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "取消提现申请失败");
    } finally {
      setBusy("");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="余额提现" subtitle="提现审核通过并出款后到账" onBack={back} />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={refreshing}
            onRefresh={() => void refresh()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}
        {withdrawQuery.isLoading ? (
          <LoadingView message="正在加载提现信息…" />
        ) : withdrawQuery.isError || !data || !config || !profile ? (
          <ErrorBanner
            message={withdrawQuery.error instanceof Error ? withdrawQuery.error.message : "提现信息加载失败"}
            onRetry={() => void withdrawQuery.refetch()}
          />
        ) : (
          <>
            <View style={styles.card}>
              <View style={styles.rowBetween}>
                <Text style={styles.cardTitle}>提现说明</Text>
                <Badge label={config.enabled ? "已开启" : "暂未开启"} tone={config.enabled ? "success" : "danger"} />
              </View>
              <Text style={styles.available}>可提现余额 ¥{formatMoney(available)}</Text>
              <Text style={styles.muted}>
                单笔限额 ¥{formatMoney(config.min_amount)} ~ ¥{formatMoney(config.max_amount)} · 手续费率{" "}
                {(Number(config.fee_rate) * 100).toFixed(2)}%
                {config.daily_limit ? ` · 每日最多 ${config.daily_limit} 次` : " · 每日不限次数"}
              </Text>
              <Text style={styles.muted}>
                支持渠道：{channels.map(channelLabel).join("、")}
              </Text>
              {balance ? (
                <Text style={styles.muted}>
                  钱包余额 ¥{formatMoney(balance.balance)} · 冻结 ¥{formatMoney(balance.frozen)}
                </Text>
              ) : null}
              {!config.enabled ? <Text style={styles.warning}>提现功能暂未开启。</Text> : null}
            </View>

            <View style={styles.card}>
              <View style={styles.rowBetween}>
                <Text style={styles.cardTitle}>支付密码</Text>
                <Badge
                  label={profile.pay_password_set ? "已设置" : "未设置"}
                  tone={profile.pay_password_set ? "success" : "warning"}
                />
              </View>
              {profile.pay_password_locked ? (
                <Text style={styles.warning}>支付密码校验失败次数过多，已临时锁定。</Text>
              ) : null}
              {profile.pay_password_set && !showPayPasswordForm ? (
                <>
                  <Text style={styles.muted}>提现、余额充值等资金操作需要使用 6 位数字支付密码。</Text>
                  <AppButton
                    title="修改支付密码"
                    variant="secondary"
                    onPress={() => setShowPayPasswordForm(true)}
                  />
                </>
              ) : (
                <>
                  {profile.pay_password_set ? (
                    <TextField
                      label="当前支付密码"
                      placeholder="请输入当前支付密码"
                      keyboardType="number-pad"
                      maxLength={6}
                      secureTextEntry
                      value={currentPayPassword}
                      onChangeText={setCurrentPayPassword}
                    />
                  ) : null}
                  <TextField
                    label={profile.pay_password_set ? "新支付密码" : "设置支付密码"}
                    hint="必须为 6 位数字"
                    placeholder="请输入 6 位数字支付密码"
                    keyboardType="number-pad"
                    maxLength={6}
                    secureTextEntry
                    value={newPayPassword}
                    onChangeText={setNewPayPassword}
                  />
                  <View style={styles.formActions}>
                    <View style={styles.flex}>
                      <AppButton
                        title="保存支付密码"
                        loading={busy === "pay-password"}
                        disabled={!!busy || !newPayPassword}
                        onPress={() => void savePayPassword()}
                      />
                    </View>
                    {profile.pay_password_set ? (
                      <View style={styles.flex}>
                        <AppButton
                          title="取消"
                          variant="secondary"
                          disabled={!!busy}
                          onPress={() => {
                            setShowPayPasswordForm(false);
                            setCurrentPayPassword("");
                            setNewPayPassword("");
                          }}
                        />
                      </View>
                    ) : null}
                  </View>
                </>
              )}
            </View>

            <View style={styles.card}>
              <View style={styles.rowBetween}>
                <Text style={styles.cardTitle}>我的提现账户</Text>
                {accounts.length ? <Badge label={`${accounts.length} 个`} /> : null}
              </View>
              {accounts.length ? (
                accounts.map((account) => (
                  <View key={account.id} style={styles.accountRow}>
                    <View style={styles.flex}>
                      <Text style={styles.accountTitle}>
                        {channelLabel(account.channel)} · {account.account_info}
                      </Text>
                      <Text style={styles.muted}>
                        保存时间 {formatDateTime(account.created_at) || "—"}
                        {account.is_default ? " · 默认账户" : ""}
                      </Text>
                    </View>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`删除提现账户 ${account.id}`}
                      disabled={!!busy}
                      onPress={() => void removeAccount(account.id)}
                      style={styles.smallButton}
                    >
                      <Text style={styles.dangerText}>{busy === `account:${account.id}` ? "删除中…" : "删除"}</Text>
                    </Pressable>
                  </View>
                ))
              ) : (
                <Text style={styles.muted}>还没有保存提现账户，可手工填写或新增账户。</Text>
              )}

              {showAccountForm ? (
                <View style={styles.subForm}>
                  <Text style={styles.subTitle}>新增提现账户</Text>
                  <View style={styles.chips}>
                    {channels.map((channel) => (
                      <Pressable
                        key={channel}
                        accessibilityRole="radio"
                        accessibilityLabel={`提现账户渠道 ${channelLabel(channel)}`}
                        accessibilityState={{ selected: accountChannel === channel }}
                        onPress={() => setAccountChannel(channel)}
                        style={[styles.chip, accountChannel === channel && styles.chipActive]}
                      >
                        <Text style={[styles.chipText, accountChannel === channel && styles.chipTextActive]}>
                          {channelLabel(channel)}
                        </Text>
                      </Pressable>
                    ))}
                  </View>
                  <TextField
                    label="收款账户"
                    hint="平台加密保存，列表中仅显示脱敏值"
                    placeholder="姓名 / 账号 / 手机号 / 开户行"
                    value={accountInfo}
                    onChangeText={setAccountInfo}
                  />
                  <Pressable
                    accessibilityRole="checkbox"
                    accessibilityLabel="设为默认提现账户"
                    accessibilityState={{ checked: isDefault }}
                    onPress={() => setIsDefault((value) => !value)}
                    style={styles.checkRow}
                  >
                    <View style={[styles.checkbox, isDefault && styles.checkboxChecked]}>
                      {isDefault ? <Text style={styles.checkmark}>✓</Text> : null}
                    </View>
                    <Text style={styles.bodyText}>设为默认提现账户</Text>
                  </Pressable>
                  <View style={styles.formActions}>
                    <View style={styles.flex}>
                      <AppButton
                        title="保存提现账户"
                        loading={busy === "account"}
                        disabled={!!busy || !accountInfo.trim()}
                        onPress={() => void saveAccount()}
                      />
                    </View>
                    <View style={styles.flex}>
                      <AppButton
                        title="取消"
                        variant="secondary"
                        disabled={!!busy}
                        onPress={() => setShowAccountForm(false)}
                      />
                    </View>
                  </View>
                </View>
              ) : (
                <AppButton
                  title="新增提现账户"
                  variant="secondary"
                  onPress={() => setShowAccountForm(true)}
                />
              )}
            </View>

            <View style={styles.card}>
              <Text style={styles.cardTitle}>申请提现</Text>
              {accounts.length ? (
                <>
                  {manualAccount ? (
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="使用已保存的提现账户"
                      onPress={() => setManualAccount(false)}
                      style={styles.smallLink}
                    >
                      <Text style={styles.primaryText}>使用已保存的提现账户</Text>
                    </Pressable>
                  ) : (
                    <View style={styles.chips}>
                      {accounts.map((account) => (
                        <Pressable
                          key={account.id}
                          accessibilityRole="radio"
                          accessibilityLabel={`选择提现账户 ${account.id}`}
                          accessibilityState={{ selected: selectedAccountId === account.id }}
                          onPress={() => {
                            setSelectedAccountId(account.id);
                            setManualAccount(false);
                          }}
                          style={[styles.accountOption, selectedAccountId === account.id && styles.chipActive]}
                        >
                          <Text style={[styles.accountOptionTitle, selectedAccountId === account.id && styles.chipTextActive]}>
                            {channelLabel(account.channel)}
                          </Text>
                          <Text style={[styles.accountOptionMeta, selectedAccountId === account.id && styles.chipTextActive]}>
                            {account.account_info}
                            {account.is_default ? " · 默认" : ""}
                          </Text>
                        </Pressable>
                      ))}
                    </View>
                  )}
                  {!manualAccount ? (
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel="改用手动填写提现账户"
                      onPress={() => setManualAccount(true)}
                      style={styles.smallLink}
                    >
                      <Text style={styles.primaryText}>改用手动填写</Text>
                    </Pressable>
                  ) : null}
                </>
              ) : null}

              {effectiveManual ? (
                <>
                  <View style={styles.chips}>
                    {channels.map((channel) => (
                      <Pressable
                        key={channel}
                        accessibilityRole="radio"
                        accessibilityLabel={`提现渠道 ${channelLabel(channel)}`}
                        accessibilityState={{ selected: manualChannel === channel }}
                        onPress={() => setManualChannel(channel)}
                        style={[styles.chip, manualChannel === channel && styles.chipActive]}
                      >
                        <Text style={[styles.chipText, manualChannel === channel && styles.chipTextActive]}>
                          {channelLabel(channel)}
                        </Text>
                      </Pressable>
                    ))}
                  </View>
                  <TextField
                    label="收款账户信息"
                    placeholder="姓名 / 账号 / 开户行"
                    value={manualAccountInfo}
                    onChangeText={setManualAccountInfo}
                  />
                </>
              ) : null}

              <TextField
                label="提现金额"
                placeholder={`最低 ${formatMoney(config.min_amount)} 元`}
                keyboardType="numeric"
                value={amount}
                onChangeText={setAmount}
              />
              <TextField
                label="提现支付密码"
                placeholder="请输入 6 位数字支付密码"
                keyboardType="number-pad"
                maxLength={6}
                secureTextEntry
                value={withdrawPassword}
                onChangeText={setWithdrawPassword}
              />
              {!profile.pay_password_set ? (
                <Text style={styles.muted}>请先在上方设置支付密码，再提交提现申请。</Text>
              ) : null}
              <AppButton
                title="提交提现申请"
                loading={busy === "apply"}
                disabled={
                  !!busy ||
                  !config.enabled ||
                  !profile.pay_password_set ||
                  !amount.trim() ||
                  !withdrawPassword ||
                  (effectiveManual ? !manualAccountInfo.trim() : !selectedAccountId)
                }
                onPress={() => void submitWithdrawal()}
              />
            </View>

            <Text style={styles.sectionTitle}>提现记录</Text>
            {requests.length ? (
              requests.map((request) => (
                <View key={request.id} style={styles.card}>
                  <View style={styles.rowBetween}>
                    <Text style={styles.requestTitle}>
                      {request.withdraw_no} · ¥{formatMoney(request.amount)}
                    </Text>
                    <Badge
                      label={WITHDRAW_STATUS_LABELS[request.status] ?? request.status}
                      tone={withdrawStatusTone(request.status)}
                    />
                  </View>
                  <Text style={styles.muted}>
                    渠道 {channelLabel(request.channel)} · 手续费 ¥{formatMoney(request.fee_amount)} · 实际到账 ¥{formatMoney(request.actual_amount)}
                  </Text>
                  <Text style={styles.muted}>收款账户 {request.account_info}</Text>
                  <Text style={styles.muted}>
                    申请时间 {formatDateTime(request.created_at) || "—"}
                    {request.paid_at ? ` · 到账时间 ${formatDateTime(request.paid_at)}` : ""}
                    {request.payment_no ? ` · 出款流水 ${request.payment_no}` : ""}
                  </Text>
                  {request.reviewer_note ? <Text style={styles.muted}>备注：{request.reviewer_note}</Text> : null}
                  {request.last_error ? <Text style={styles.warning}>{request.last_error}</Text> : null}
                  {request.status === "pending" ? (
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`撤销提现申请 ${request.withdraw_no}`}
                      disabled={!!busy}
                      onPress={() => void cancelWithdrawal(request.id)}
                      style={styles.smallLink}
                    >
                      <Text style={styles.dangerText}>
                        {busy === `cancel:${request.id}` ? "取消中…" : "取消申请"}
                      </Text>
                    </Pressable>
                  ) : null}
                </View>
              ))
            ) : (
              <EmptyHint>暂无提现记录。</EmptyHint>
            )}
          </>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.md,
  },
  subForm: {
    gap: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  rowBetween: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: spacing.md },
  cardTitle: { color: colors.text, fontSize: 16, fontWeight: "800", flex: 1 },
  available: { color: colors.primary, fontSize: 24, fontWeight: "800" },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  bodyText: { color: colors.text, fontSize: 13 },
  warning: { color: colors.danger, fontSize: 12, lineHeight: 18 },
  accountRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
  },
  accountTitle: { color: colors.text, fontSize: 13, fontWeight: "700", marginBottom: 3 },
  smallButton: { paddingVertical: spacing.sm, paddingHorizontal: spacing.xs },
  dangerText: { color: colors.danger, fontSize: 13, fontWeight: "700" },
  primaryText: { color: colors.primary, fontSize: 13, fontWeight: "700" },
  smallLink: { alignSelf: "flex-start", paddingVertical: spacing.xs },
  subTitle: { color: colors.text, fontSize: 14, fontWeight: "700" },
  chips: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  chip: {
    minHeight: 34,
    paddingHorizontal: spacing.md,
    justifyContent: "center",
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  chipActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  chipText: { color: colors.muted, fontSize: 12, fontWeight: "600" },
  chipTextActive: { color: colors.white },
  accountOption: {
    minWidth: "46%",
    flexGrow: 1,
    gap: 3,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    padding: spacing.md,
    backgroundColor: colors.surface,
  },
  accountOptionTitle: { color: colors.text, fontSize: 13, fontWeight: "700" },
  accountOptionMeta: { color: colors.muted, fontSize: 11 },
  checkRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm, minHeight: 40 },
  checkbox: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: colors.muted,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
  },
  checkboxChecked: { borderColor: colors.primary, backgroundColor: colors.primary },
  checkmark: { color: colors.white, fontSize: 14, fontWeight: "800" },
  formActions: { flexDirection: "row", gap: spacing.md },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800", marginTop: spacing.xs },
  requestTitle: { color: colors.text, fontSize: 14, fontWeight: "700", flex: 1 },
});
