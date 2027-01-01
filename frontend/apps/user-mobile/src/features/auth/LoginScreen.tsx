import { useState } from "react";
import { useLocalSearchParams, useRouter } from "expo-router";
import {
  KeyboardAvoidingView,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { ApiError } from "../../shared/api/client";
import { AppButton, ErrorBanner, SuccessBanner } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { authErrorMessage, useAuth } from "../../shared/auth/AuthProvider";

export function LoginScreen() {
  const { login } = useAuth();
  const router = useRouter();
  const params = useLocalSearchParams<{ notice?: string | string[] }>();
  const notice = Array.isArray(params.notice) ? params.notice[0] : params.notice ?? "";
  const [identifier, setIdentifier] = useState("");
  const [password, setPassword] = useState("");
  const [mfaCode, setMfaCode] = useState("");
  const [needMfa, setNeedMfa] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  async function onSubmit() {
    const account = identifier.trim();
    if (!account || !password) {
      setError("请输入账号和密码");
      return;
    }
    if (needMfa && !mfaCode.trim()) {
      setError("请输入 MFA 动态验证码");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      await login(account, password, mfaCode.trim());
    } catch (caught) {
      setError(authErrorMessage(caught));
      if (caught instanceof ApiError && caught.code === "AUTH_MFA_REQUIRED") {
        setNeedMfa(true);
        setMfaCode("");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe}>
      <KeyboardAvoidingView
        style={styles.flex}
        behavior={Platform.OS === "ios" ? "padding" : undefined}
      >
        <ScrollView
          contentContainerStyle={styles.content}
          keyboardShouldPersistTaps="handled"
        >
          <View style={styles.brandRow}>
            <View style={styles.brandMark}>
              <Text style={styles.brandMarkText}>S</Text>
            </View>
            <Text style={styles.brandName}>SaleBot</Text>
          </View>

          <View style={styles.hero}>
            <Text style={styles.title}>把服务带在身边</Text>
            <Text style={styles.subtitle}>咨询商品、处理订单、联系专属顾问，一部手机即可完成。</Text>
          </View>

          <View style={styles.form}>
            {notice ? <SuccessBanner message={notice} /> : null}
            {error ? <ErrorBanner message={error} /> : null}

            <View style={styles.field}>
              <Text style={styles.label}>账号</Text>
              <TextInput
                accessibilityLabel="账号"
                autoCapitalize="none"
                autoComplete="username"
                autoCorrect={false}
                editable={!submitting}
                onChangeText={setIdentifier}
                placeholder="账号、邮箱或手机号"
                placeholderTextColor="#98A2B3"
                returnKeyType="next"
                style={styles.input}
                textContentType="username"
                value={identifier}
              />
            </View>

            <View style={styles.field}>
              <Text style={styles.label}>密码</Text>
              <TextInput
                accessibilityLabel="密码"
                autoCapitalize="none"
                autoComplete="password"
                editable={!submitting}
                onChangeText={setPassword}
                onSubmitEditing={() => {
                  if (!needMfa) void onSubmit();
                }}
                placeholder="请输入登录密码"
                placeholderTextColor="#98A2B3"
                returnKeyType={needMfa ? "next" : "done"}
                secureTextEntry
                style={styles.input}
                textContentType="password"
                value={password}
              />
            </View>

            <Pressable
              accessibilityRole="button"
              accessibilityLabel="忘记密码"
              onPress={() => router.push("/forgot-password")}
              style={styles.forgotRow}
            >
              <Text style={styles.forgotLink}>忘记密码？</Text>
            </Pressable>

            {needMfa ? (
              <View style={styles.field}>
                <Text style={styles.label}>MFA 动态验证码</Text>
                <TextInput
                  accessibilityLabel="MFA 动态验证码"
                  autoComplete="one-time-code"
                  editable={!submitting}
                  keyboardType="number-pad"
                  maxLength={6}
                  onChangeText={setMfaCode}
                  onSubmitEditing={() => void onSubmit()}
                  placeholder="6 位数字"
                  placeholderTextColor="#98A2B3"
                  returnKeyType="done"
                  style={styles.input}
                  textContentType="oneTimeCode"
                  value={mfaCode}
                />
                <Text style={styles.hint}>账号已开启 MFA，请输入验证器中的动态码。</Text>
              </View>
            ) : null}

            <AppButton
              title="登录"
              loading={submitting}
              disabled={!identifier.trim() || !password || (needMfa && !mfaCode.trim())}
              onPress={() => void onSubmit()}
            />
          </View>

          <View style={styles.footerRow}>
            <Text style={styles.footer}>登录即表示你正在访问自己的 SaleBot 用户账号。</Text>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="隐私与权限说明"
              onPress={() => router.push("/account/privacy")}
            >
              <Text style={styles.footerLink}>隐私与权限说明</Text>
            </Pressable>
          </View>
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  flex: {
    flex: 1,
  },
  content: {
    flexGrow: 1,
    paddingHorizontal: spacing.xxl,
    paddingTop: spacing.xxl,
    paddingBottom: spacing.xxl,
  },
  brandRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
  },
  brandMark: {
    width: 40,
    height: 40,
    borderRadius: 13,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  brandMarkText: {
    color: colors.white,
    fontSize: 22,
    fontWeight: "800",
  },
  brandName: {
    color: colors.text,
    fontSize: 20,
    fontWeight: "800",
    letterSpacing: 0.2,
  },
  hero: {
    marginTop: spacing.xxl * 2,
    marginBottom: spacing.xxl,
  },
  title: {
    color: colors.text,
    fontSize: 32,
    fontWeight: "800",
    lineHeight: 40,
  },
  subtitle: {
    color: colors.muted,
    fontSize: 15,
    lineHeight: 24,
    marginTop: spacing.md,
    maxWidth: 340,
  },
  form: {
    gap: spacing.lg,
  },
  field: {
    gap: spacing.sm,
  },
  label: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  input: {
    minHeight: 52,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.md,
    backgroundColor: colors.surface,
    color: colors.text,
    fontSize: 16,
    paddingHorizontal: spacing.lg,
  },
  hint: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
  },
  forgotRow: {
    alignSelf: "flex-end",
    marginTop: -spacing.sm,
    paddingVertical: spacing.xs,
    paddingHorizontal: spacing.xs,
  },
  forgotLink: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  footerRow: {
    alignItems: "center",
    gap: spacing.xs,
    marginTop: spacing.xxl,
  },
  footer: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
    textAlign: "center",
  },
  footerLink: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "700",
  },
});
