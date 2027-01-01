import { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { AppButton, ErrorBanner } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { PrivacySectionsView } from "./PrivacySectionsView";
import { PRIVACY_INTRO } from "./policyContent";

export function PrivacyConsentScreen({ onAccept }: { onAccept: () => Promise<void> }) {
  const [agreed, setAgreed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  async function accept() {
    if (!agreed || saving) return;
    setSaving(true);
    setError("");
    try {
      await onAccept();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "无法保存同意记录，请重试");
    } finally {
      setSaving(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe}>
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.brandRow}>
          <View style={styles.brandMark}>
            <Text style={styles.brandMarkText}>S</Text>
          </View>
          <Text style={styles.brandName}>SaleBot</Text>
        </View>

        <View style={styles.hero}>
          <Text style={styles.title}>隐私与权限说明</Text>
          <Text style={styles.subtitle}>{PRIVACY_INTRO}</Text>
        </View>

        {error ? <ErrorBanner message={error} /> : null}

        <PrivacySectionsView />

        <Pressable
          accessibilityRole="checkbox"
          accessibilityLabel="我已阅读并同意隐私与权限说明"
          accessibilityState={{ checked: agreed }}
          disabled={saving}
          onPress={() => setAgreed((value) => !value)}
          style={styles.agreeRow}
        >
          <View style={[styles.checkbox, agreed && styles.checkboxChecked]}>
            {agreed ? <Text style={styles.checkmark}>✓</Text> : null}
          </View>
          <Text style={styles.agreeText}>我已阅读并同意上述隐私与权限说明</Text>
        </Pressable>

        <AppButton
          title="同意并继续"
          loading={saving}
          disabled={!agreed}
          onPress={() => void accept()}
        />
        <Text style={styles.footer}>
          不同意将无法使用咨询、下单与售后服务；当前还未读取登录凭证或请求业务数据。
        </Text>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { paddingHorizontal: spacing.xl, paddingTop: spacing.lg, paddingBottom: spacing.xxl, gap: spacing.lg },
  brandRow: { flexDirection: "row", alignItems: "center", gap: spacing.md },
  brandMark: {
    width: 38,
    height: 38,
    borderRadius: 12,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  brandMarkText: { color: colors.white, fontSize: 21, fontWeight: "800" },
  brandName: { color: colors.text, fontSize: 19, fontWeight: "800" },
  hero: { gap: spacing.sm, marginTop: spacing.sm, marginBottom: spacing.sm },
  title: { color: colors.text, fontSize: 28, fontWeight: "800", lineHeight: 36 },
  subtitle: { color: colors.muted, fontSize: 14, lineHeight: 22 },
  agreeRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
  },
  checkbox: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: colors.muted,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
    marginTop: 1,
  },
  checkboxChecked: { borderColor: colors.primary, backgroundColor: colors.primary },
  checkmark: { color: colors.white, fontSize: 14, fontWeight: "800" },
  agreeText: { color: colors.text, fontSize: 14, lineHeight: 22, flex: 1 },
  footer: { color: colors.muted, fontSize: 12, lineHeight: 19 },
});
