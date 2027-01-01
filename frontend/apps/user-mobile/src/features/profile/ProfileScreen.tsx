import Constants from "expo-constants";
import { useState } from "react";
import { useRouter } from "expo-router";
import { Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { formatDateTime, roleLabel } from "../../shared/format";
import { AppButton, Card, LoadingView, SectionTitle } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { useAuth } from "../../shared/auth/AuthProvider";

export function ProfileScreen() {
  const { account, logout } = useAuth();
  const router = useRouter();
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  if (!account) return <LoadingView />;

  async function onLogout() {
    setBusy(true);
    try {
      await logout();
    } finally {
      setBusy(false);
    }
  }

  const initial = (account.display_name || account.username || "U").slice(0, 1).toUpperCase();
  const platformName = Platform.OS === "ios" ? "iOS" : Platform.OS === "android" ? "Android" : "Web";

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <ScrollView contentContainerStyle={styles.content}>
        <View style={styles.header}>
          <View style={styles.avatar}>
            <Text style={styles.avatarText}>{initial}</Text>
          </View>
          <View style={styles.identity}>
            <Text style={styles.name}>{account.display_name || account.username}</Text>
            <Text style={styles.username}>@{account.username}</Text>
          </View>
        </View>

        <View style={styles.section}>
          <SectionTitle title="账号资料" />
          <Card>
            <InfoRow label="账号" value={account.username} />
            <InfoRow label="邮箱" value={account.email || "未填写"} />
            <InfoRow label="手机号" value={account.phone || "未填写"} />
            <InfoRow label="身份" value={account.roles.map(roleLabel).join("、") || "用户"} />
            <InfoRow label="MFA" value={account.mfa_enabled ? "已开启" : "未开启"} />
            <InfoRow label="最近登录" value={formatDateTime(account.last_login_at) || "—"} />
          </Card>
        </View>

        <View style={styles.section}>
          <SectionTitle title="服务与支持" />
          <Card style={styles.supportCard}>
            <SupportLink
              title="我的订单"
              subtitle="查看订单状态、商品明细与物流信息"
              onPress={() => router.push("/orders")}
            />
            <SupportLink
              title="我的工单"
              subtitle="提交问题、补充信息、查看处理进度"
              onPress={() => router.push("/support/tickets")}
            />
            <SupportLink
              title="帮助中心"
              subtitle="物流、退换货、价格与使用指引"
              onPress={() => router.push("/support/help")}
            />
            <SupportLink
              title="通知设置"
              subtitle="系统通知权限、消息/订单/售后与营销偏好"
              onPress={() => router.push("/account/notifications")}
            />
          </Card>
        </View>

        <View style={styles.section}>
          <SectionTitle title="商城服务" />
          <Card style={styles.supportCard}>
            <SupportLink
              title="收货地址"
              subtitle="新增、编辑、删除与设置默认地址"
              onPress={() => router.push("/addresses")}
            />
            <SupportLink
              title="优惠券"
              subtitle="领取优惠券、查看待使用与历史券"
              onPress={() => router.push("/coupons")}
            />
            <SupportLink
              title="退款与售后"
              subtitle="查看售后进度、商家备注与退货物流"
              onPress={() => router.push("/after-sales")}
            />
            <SupportLink
              title="发现与内容"
              subtitle="文章资讯、活动专区、直播间与服务政策"
              onPress={() => router.push("/content")}
            />
            <SupportLink
              title="自提门店"
              subtitle="查看可用自提门店地址、电话与营业时间"
              onPress={() => router.push({ pathname: "/content", params: { tab: "shops" } })}
            />
          </Card>
        </View>

        <View style={styles.section}>
          <SectionTitle title="会员与福利" />
          <Card style={styles.supportCard}>
            <SupportLink
              title="会员中心"
              subtitle="会员等级、成长值进度与专享权益"
              onPress={() => router.push("/member")}
            />
            <SupportLink
              title="每日签到"
              subtitle="连续签到领取积分与成长值"
              onPress={() => router.push("/member/sign")}
            />
            <SupportLink
              title="积分抽奖"
              subtitle="消耗积分抽奖，查看奖品与中奖记录"
              onPress={() => router.push("/member/luckdraw")}
            />
            <SupportLink
              title="积分"
              subtitle="查看积分余额、当前等级与积分流水"
              onPress={() => router.push("/points")}
            />
          </Card>
        </View>

        <View style={styles.section}>
          <SectionTitle title="拼团与砍价" />
          <Card style={styles.supportCard}>
            <SupportLink
              title="拼团活动"
              subtitle="开团或加入好友拼团，人满成团"
              onPress={() => router.push("/team")}
            />
            <SupportLink
              title="砍价活动"
              subtitle="发起砍价、邀请好友助力，底价下单"
              onPress={() => router.push("/bargain")}
            />
          </Card>
        </View>

        <View style={styles.section}>
          <SectionTitle title="分销与提现" />
          <Card style={styles.supportCard}>
            <SupportLink
              title="分销中心"
              subtitle="开通分销、邀请好友、团队、佣金与月账单"
              onPress={() => router.push("/distribution")}
            />
            <SupportLink
              title="余额提现"
              subtitle="提现账户、支付密码、提现申请与记录"
              onPress={() => router.push("/withdraw")}
            />
          </Card>
        </View>

        <View style={styles.section}>
          <SectionTitle title="账号安全" />
          <Card style={styles.supportCard}>
            <SupportLink
              title="修改登录密码"
              subtitle="修改后全部设备会话失效，需要用新密码重新登录"
              onPress={() => router.push("/account/password")}
            />
            <SupportLink
              title="账号与安全"
              subtitle="注销申请、冷静期、退出全部设备与数据删除边界"
              onPress={() => router.push("/account/security")}
            />
            <SupportLink
              title="隐私与权限"
              subtitle="隐私政策、系统权限说明与第三方组件清单"
              onPress={() => router.push("/account/privacy")}
            />
          </Card>
        </View>

        <View style={styles.accountCard}>
          <Text style={styles.accountLabel}>账号编号</Text>
          <Text style={styles.accountId} selectable>{account.id}</Text>
        </View>

        {confirming ? (
          <Card>
            <Text style={styles.confirmTitle}>确认退出登录？</Text>
            <Text style={styles.confirmText}>退出后需要重新输入账号密码，本机的登录令牌会被清除。</Text>
            <View style={styles.confirmActions}>
              <AppButton
                title="确认退出"
                variant="secondary"
                loading={busy}
                onPress={() => void onLogout()}
              />
              <AppButton title="取消" disabled={busy} onPress={() => setConfirming(false)} />
            </View>
          </Card>
        ) : (
          <AppButton title="退出登录" variant="secondary" onPress={() => setConfirming(true)} />
        )}

        <Text style={styles.version}>
          SaleBot 用户 App {Constants.expoConfig?.version ?? "0.1.0"} · {platformName}
        </Text>
      </ScrollView>
    </SafeAreaView>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.infoRow}>
      <Text style={styles.infoLabel}>{label}</Text>
      <Text style={styles.infoValue} selectable>{value}</Text>
    </View>
  );
}

function SupportLink({ title, subtitle, onPress }: { title: string; subtitle: string; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={title}
      onPress={onPress}
      style={({ pressed }) => [styles.supportRow, pressed && styles.supportRowPressed]}
    >
      <View style={styles.supportText}>
        <Text style={styles.supportTitle}>{title}</Text>
        <Text style={styles.supportSubtitle}>{subtitle}</Text>
      </View>
      <Text style={styles.supportChevron}>›</Text>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  content: {
    paddingHorizontal: spacing.xl,
    paddingTop: spacing.lg,
    paddingBottom: spacing.xxl,
    gap: spacing.lg,
  },
  header: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.lg,
    marginBottom: spacing.sm,
  },
  avatar: {
    width: 64,
    height: 64,
    borderRadius: 22,
    backgroundColor: colors.primary,
    alignItems: "center",
    justifyContent: "center",
  },
  avatarText: {
    color: colors.white,
    fontSize: 28,
    fontWeight: "800",
  },
  identity: {
    flex: 1,
    gap: 4,
  },
  name: {
    color: colors.text,
    fontSize: 22,
    fontWeight: "800",
  },
  username: {
    color: colors.muted,
    fontSize: 14,
  },
  section: {
    gap: 0,
  },
  infoRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    alignItems: "flex-start",
    gap: spacing.lg,
    paddingVertical: spacing.sm,
  },
  infoLabel: {
    color: colors.muted,
    fontSize: 14,
  },
  infoValue: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
    flex: 1,
    textAlign: "right",
  },
  supportCard: {
    padding: 0,
    overflow: "hidden",
  },
  supportRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.lg,
  },
  supportRowPressed: {
    backgroundColor: colors.primarySoft,
  },
  supportText: {
    flex: 1,
    gap: 4,
  },
  supportTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  supportSubtitle: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  supportChevron: {
    color: colors.muted,
    fontSize: 22,
    lineHeight: 22,
  },
  accountCard: {
    borderRadius: radii.md,
    padding: spacing.md,
    backgroundColor: colors.subtle,
    gap: 4,
  },
  accountLabel: {
    color: colors.muted,
    fontSize: 12,
  },
  accountId: {
    color: colors.text,
    fontSize: 12,
  },
  confirmTitle: {
    color: colors.text,
    fontSize: 16,
    fontWeight: "700",
    marginBottom: spacing.xs,
  },
  confirmText: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 20,
    marginBottom: spacing.md,
  },
  confirmActions: {
    gap: spacing.sm,
  },
  version: {
    color: colors.muted,
    fontSize: 12,
    textAlign: "center",
    marginTop: spacing.sm,
  },
});
