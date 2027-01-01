import { useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { AppButton, Card } from "../../shared/ui/components";
import { colors, spacing } from "../../shared/ui/theme";
import { useAuth } from "../../shared/auth/AuthProvider";

export function BootErrorScreen() {
  const { restoreError, retryRestore, clearLocalSession } = useAuth();
  const [retrying, setRetrying] = useState(false);

  async function retry() {
    setRetrying(true);
    try {
      await retryRestore();
    } finally {
      setRetrying(false);
    }
  }

  return (
    <View style={styles.screen}>
      <View style={styles.brandMark}>
        <Text style={styles.brandMarkText}>S</Text>
      </View>
      <Text style={styles.title}>暂时无法连接</Text>
      <Text style={styles.subtitle}>{restoreError || "会话恢复失败，请检查网络后重试。"}</Text>
      <Card style={styles.card}>
        <Text style={styles.cardText}>你的登录信息仍保存在本机的安全存储中。网络恢复后重试即可继续。</Text>
        <View style={styles.actions}>
          <AppButton title="重试" loading={retrying} onPress={() => void retry()} />
          <AppButton title="重新登录" variant="secondary" onPress={() => void clearLocalSession()} />
        </View>
      </Card>
    </View>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.background,
    paddingHorizontal: spacing.xxl,
    justifyContent: "center",
    alignItems: "center",
  },
  brandMark: {
    width: 54,
    height: 54,
    borderRadius: 18,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  brandMarkText: {
    color: colors.white,
    fontSize: 28,
    fontWeight: "800",
  },
  title: {
    color: colors.text,
    fontSize: 24,
    fontWeight: "800",
    marginTop: spacing.lg,
  },
  subtitle: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 22,
    textAlign: "center",
    marginTop: spacing.sm,
  },
  card: {
    width: "100%",
    marginTop: spacing.xxl,
    gap: spacing.lg,
  },
  cardText: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 22,
  },
  actions: {
    gap: spacing.md,
  },
});
