import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { useAuth } from "../../shared/auth/AuthProvider";
import { formatDateTime } from "../../shared/format";
import { getPrivacyConsent, PRIVACY_CONSENT_VERSION, type PrivacyConsent } from "../../shared/privacy/consent";
import {
  Badge,
  ErrorBanner,
  LoadingView,
  PageHeader,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { PrivacySectionsView } from "./PrivacySectionsView";
import { PRIVACY_INTRO } from "./policyContent";

type ContentPolicy = { type?: string; title?: string; content?: string };

export function PrivacyPolicyScreen() {
  const router = useRouter();
  const { status } = useAuth();
  const [consent, setConsent] = useState<PrivacyConsent | null>(null);
  const [consentLoading, setConsentLoading] = useState(true);
  useEffect(() => {
    let active = true;
    getPrivacyConsent()
      .then((value) => {
        if (active) setConsent(value);
      })
      .catch(() => {
        if (active) setConsent(null);
      })
      .finally(() => {
        if (active) setConsentLoading(false);
      });
    return () => {
      active = false;
    };
  }, []);

  const policyQuery = useQuery({
    queryKey: ["mall", "policy", "privacy"],
    queryFn: () => apiClient.get<ContentPolicy>("/api/v1/mall/policies/privacy"),
    enabled: status === "authenticated",
  });

  function back() {
    if (router.canGoBack()) router.back();
    else if (status === "authenticated") router.replace("/(tabs)/profile");
    else router.replace("/login");
  }

  const policy = policyQuery.data;
  const consentCurrent = consent?.version === PRIVACY_CONSENT_VERSION;

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="隐私与权限" subtitle="数据收集、权限、SDK 与删除边界" onBack={back} />
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.introCard}>
          <View style={styles.introTop}>
            <Text style={styles.introTitle}>SaleBot 用户 App</Text>
            <Badge label={consentCurrent ? "已同意当前版本" : "尚未同意"} tone={consentCurrent ? "success" : "warning"} />
          </View>
          <Text style={styles.introText}>{PRIVACY_INTRO}</Text>
          {consentLoading ? (
            <LoadingView message="正在读取同意记录…" />
          ) : consent ? (
            <Text style={styles.consentText}>
              同意版本：{consent.version} · 同意时间：{formatDateTime(consent.acceptedAt) || "—"}
            </Text>
          ) : (
            <Text style={styles.consentText}>当前设备没有隐私同意记录。</Text>
          )}
          {!consentCurrent ? (
            <Text style={styles.noticeText}>隐私说明有更新，下次启动时会再次要求阅读并同意。</Text>
          ) : null}
        </View>

        <PrivacySectionsView />

        {status === "authenticated" && policyQuery.isLoading ? (
          <LoadingView message="正在加载平台隐私政策…" />
        ) : null}
        {status === "authenticated" && policyQuery.isError && !policy ? (
          <ErrorBanner message="平台隐私政策暂时无法加载，以上说明仍可查看。" onRetry={() => void policyQuery.refetch()} />
        ) : null}
        {policy?.content ? (
          <View style={styles.policyCard}>
            <Text style={styles.policyTitle}>{policy.title || "平台隐私政策"}</Text>
            <Text style={styles.policyContent} selectable>{policy.content}</Text>
          </View>
        ) : null}

        <View style={styles.bottomNote}>
          <Text style={styles.bottomTitle}>如何撤回或删除</Text>
          <Text style={styles.bottomText}>
            可通过「我的 → 账号与安全」申请注销账号。系统通知需你主动开启权限，营销推送默认关闭并可随时关闭；接入新的非必要 SDK 或改变数据处理目的前会更新本说明并重新征得同意。
          </Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.lg },
  introCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  introTop: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.md },
  introTitle: { color: colors.text, fontSize: 17, fontWeight: "800", flex: 1 },
  introText: { color: colors.muted, fontSize: 13, lineHeight: 21 },
  consentText: { color: colors.text, fontSize: 12, lineHeight: 18 },
  noticeText: { color: colors.danger, fontSize: 12, lineHeight: 18 },
  policyCard: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  policyTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  policyContent: { color: colors.muted, fontSize: 13, lineHeight: 21 },
  bottomNote: {
    backgroundColor: colors.primarySoft,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  bottomTitle: { color: colors.text, fontSize: 14, fontWeight: "800" },
  bottomText: { color: colors.muted, fontSize: 13, lineHeight: 21 },
});
