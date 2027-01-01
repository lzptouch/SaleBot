import { useState } from "react";
import { useRouter } from "expo-router";
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { authErrorMessage } from "../../shared/auth/AuthProvider";
import {
  AppButton,
  ErrorBanner,
  PageHeader,
  SuccessBanner,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type ResetRequestResponse = {
  sent: boolean;
  provider?: string;
  expires_in?: number;
  debug_code?: string;
};

export function ForgotPasswordScreen() {
  const router = useRouter();
  const [identifier, setIdentifier] = useState("");
  const [code, setCode] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [codeSent, setCodeSent] = useState(false);
  const [debugCode, setDebugCode] = useState("");
  const [sending, setSending] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/login");
  }

  async function sendCode() {
    if (sending) return;
    const account = identifier.trim();
    if (!account) {
      setError("请输入账号、手机号或邮箱");
      return;
    }
    setSending(true);
    setError("");
    setNotice("");
    try {
      const response = await apiClient.post<ResetRequestResponse>(
        "/api/v1/auth/mobile/password/request",
        { identifier: account },
        { auth: false },
      );
      setCodeSent(true);
      setNotice("如果该账号已绑定手机号或邮箱，验证码将发送到对应联系方式。");
      if (response.debug_code) setDebugCode(response.debug_code);
    } catch (caught) {
      setError(authErrorMessage(caught));
    } finally {
      setSending(false);
    }
  }

  async function resetPassword() {
    if (submitting) return;
    const account = identifier.trim();
    if (!account || !code.trim()) {
      setError("请输入账号和验证码");
      return;
    }
    if (newPassword.length < 10 || !/\d/.test(newPassword)) {
      setError("新密码至少 10 位且包含数字");
      return;
    }
    if (newPassword !== confirmPassword) {
      setError("两次输入的新密码不一致");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await apiClient.post(
        "/api/v1/auth/mobile/password/reset",
        {
          identifier: account,
          code: code.trim(),
          new_password: newPassword,
        },
        { auth: false },
      );
      router.replace({
        pathname: "/login",
        params: { notice: "密码已重置，请使用新密码登录" },
      });
    } catch (caught) {
      setError(authErrorMessage(caught));
      setSubmitting(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="找回密码" subtitle="通过绑定手机号或邮箱验证身份" onBack={back} />
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          <View style={styles.noteCard}>
            <Text style={styles.noteTitle}>支持已绑定手机号或邮箱的用户账号</Text>
            <Text style={styles.noteText}>
              使用账号、手机号或邮箱获取验证码；邮箱通道需后台配置 SMTP，未配置时非生产环境会显示联调验证码。验证码 5 分钟内有效且只能使用一次，重置成功后该账号在全部设备上的登录会话都会失效。
            </Text>
          </View>
          {notice ? <SuccessBanner message={notice} /> : null}
          {error ? <ErrorBanner message={error} /> : null}
          <View style={styles.formCard}>
            <TextField
              label="账号"
              placeholder="账号、邮箱或绑定手机号"
              autoCapitalize="none"
              autoCorrect={false}
              editable={!sending && !submitting}
              value={identifier}
              onChangeText={setIdentifier}
            />
            <AppButton
              title={codeSent ? "重新获取验证码" : "获取验证码"}
              variant="secondary"
              loading={sending}
              disabled={!identifier.trim() || submitting}
              onPress={() => void sendCode()}
            />
            {debugCode ? (
              <View style={styles.devCard}>
                <Text style={styles.devLabel}>联调验证码（仅非生产环境）</Text>
                <Text style={styles.devCode} selectable accessibilityLabel={`联调验证码 ${debugCode}`}>
                  {debugCode}
                </Text>
              </View>
            ) : null}
            {codeSent ? (
              <>
                <TextField
                  label="验证码"
                  placeholder="请输入 6 位验证码"
                  keyboardType="number-pad"
                  maxLength={6}
                  autoComplete="one-time-code"
                  editable={!submitting}
                  value={code}
                  onChangeText={setCode}
                />
                <TextField
                  label="新密码"
                  hint="至少 10 位且包含数字"
                  placeholder="请输入新密码"
                  secureTextEntry
                  autoComplete="new-password"
                  editable={!submitting}
                  value={newPassword}
                  onChangeText={setNewPassword}
                />
                <TextField
                  label="确认新密码"
                  placeholder="请再次输入新密码"
                  secureTextEntry
                  autoComplete="new-password"
                  editable={!submitting}
                  value={confirmPassword}
                  onChangeText={setConfirmPassword}
                />
                <AppButton
                  title="重置密码"
                  loading={submitting}
                  disabled={!code.trim() || !newPassword || !confirmPassword}
                  onPress={() => void resetPassword()}
                />
              </>
            ) : null}
          </View>
          <AppButton title="返回登录" variant="secondary" onPress={() => router.replace("/login")} />
          <Text style={styles.footer}>未绑定手机号/邮箱、邮箱通道未配置或无法接收验证码时，请通过客服或工单联系我们。</Text>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.lg },
  noteCard: {
    backgroundColor: colors.primarySoft,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  noteTitle: { color: colors.text, fontSize: 15, fontWeight: "800" },
  noteText: { color: colors.muted, fontSize: 13, lineHeight: 21 },
  formCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.lg,
  },
  devCard: {
    backgroundColor: colors.subtle,
    borderRadius: radii.md,
    padding: spacing.md,
    gap: spacing.xs,
  },
  devLabel: { color: colors.muted, fontSize: 11, fontWeight: "700" },
  devCode: { color: colors.text, fontSize: 22, fontWeight: "800", letterSpacing: 3 },
  footer: { color: colors.muted, fontSize: 12, lineHeight: 19, textAlign: "center" },
});
