import { useState } from "react";
import { useRouter } from "expo-router";
import { KeyboardAvoidingView, Platform, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { authErrorMessage, useAuth } from "../../shared/auth/AuthProvider";
import {
  AppButton,
  ErrorBanner,
  PageHeader,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

export function ChangePasswordScreen() {
  const router = useRouter();
  const { clearLocalSession } = useAuth();
  const [oldPassword, setOldPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  async function submit() {
    if (submitting) return;
    setError("");
    if (!oldPassword) {
      setError("请输入当前密码");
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
    if (newPassword === oldPassword) {
      setError("新密码不能与当前密码相同");
      return;
    }
    setSubmitting(true);
    try {
      await apiClient.post("/api/v1/auth/password", {
        old_password: oldPassword,
        new_password: newPassword,
      });
      await clearLocalSession();
      router.replace({
        pathname: "/login",
        params: { notice: "密码已修改，请使用新密码重新登录" },
      });
    } catch (caught) {
      setError(authErrorMessage(caught));
      setSubmitting(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="修改登录密码" subtitle="修改后会退出全部设备" onBack={back} />
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          <View style={styles.noteCard}>
            <Text style={styles.noteTitle}>修改成功后需要重新登录</Text>
            <Text style={styles.noteText}>
              其他设备上的登录会话也会同步失效。新密码至少 10 位，并且必须包含数字。
            </Text>
          </View>
          {error ? <ErrorBanner message={error} /> : null}
          <View style={styles.formCard}>
            <TextField
              label="当前密码"
              placeholder="请输入当前登录密码"
              secureTextEntry
              textContentType="password"
              autoComplete="current-password"
              editable={!submitting}
              value={oldPassword}
              onChangeText={setOldPassword}
            />
            <TextField
              label="新密码"
              hint="至少 10 位且包含数字"
              placeholder="请输入新密码"
              secureTextEntry
              textContentType="newPassword"
              autoComplete="new-password"
              editable={!submitting}
              value={newPassword}
              onChangeText={setNewPassword}
            />
            <TextField
              label="确认新密码"
              placeholder="请再次输入新密码"
              secureTextEntry
              textContentType="newPassword"
              autoComplete="new-password"
              editable={!submitting}
              value={confirmPassword}
              onChangeText={setConfirmPassword}
            />
            <AppButton
              title="确认修改密码"
              loading={submitting}
              disabled={!oldPassword || !newPassword || !confirmPassword}
              onPress={() => void submit()}
            />
          </View>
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
});
