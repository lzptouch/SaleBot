import { useCallback, useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import * as Linking from "expo-linking";
import { useFocusEffect, useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, Share, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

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
  COMMISSION_STATUS_LABELS,
  commissionStatusTone,
  distributionLevelCondition,
  type DistributionCommission,
  type DistributionGoods,
  type DistributionLevel,
  type DistributionMonthBill,
  type DistributionMonthBillDetail,
  type DistributionOverview,
  type DistributionPoster,
  type DistributionStatus,
  type DistributionTeamItem,
} from "./types";

type TabKey = "overview" | "team" | "commissions" | "bills" | "poster";

const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "overview", label: "分销中心" },
  { key: "team", label: "我的团队" },
  { key: "commissions", label: "佣金明细" },
  { key: "bills", label: "月账单" },
  { key: "poster", label: "推广邀请" },
];

const COMMISSION_FILTERS = [
  { value: "", label: "全部" },
  { value: "pending", label: "待结算" },
  { value: "settled", label: "已结算" },
  { value: "invalid", label: "已失效" },
];

type OverviewData = {
  overview: DistributionOverview;
  status: DistributionStatus;
  levels: DistributionLevel[];
};
type TeamData = { items: DistributionTeamItem[]; counts: Record<string, number> };
type PagedCommissions = { items: DistributionCommission[]; total: number };
type PosterData = { poster: DistributionPoster; goods: DistributionGoods[] };

function percent(value: number): string {
  return `${(Number(value ?? 0) * 100).toFixed(1).replace(/\.0$/, "")}%`;
}

function commissionLine(item: DistributionCommission) {
  return (
    <View key={item.id} style={styles.listCard}>
      <View style={styles.flex}>
        <View style={styles.rowBetween}>
          <Text style={styles.itemTitle}>{item.item?.title ?? "订单商品"}</Text>
          <Badge
            label={COMMISSION_STATUS_LABELS[item.status] ?? item.status}
            tone={commissionStatusTone(item.status)}
          />
        </View>
        <Text style={styles.amount}>佣金 ¥{formatMoney(item.commission_amount)}</Text>
        <Text style={styles.muted}>
          订单 {item.order?.order_no ?? item.order_id} · 第 {item.level} 级 · 基数 ¥{formatMoney(item.base_amount)} · 比例 {percent(item.ratio)}
        </Text>
        <Text style={styles.muted}>
          {item.settle_at ? `结算 ${formatDateTime(item.settle_at)}` : `创建 ${formatDateTime(item.created_at) || "—"}`}
        </Text>
        {item.invalid_reason ? <Text style={styles.warning}>{item.invalid_reason}</Text> : null}
      </View>
    </View>
  );
}

export function DistributionScreen({ initialInviteCode = "" }: { initialInviteCode?: string }) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<TabKey>("overview");
  const [commissionStatus, setCommissionStatus] = useState("");
  const [billMonth, setBillMonth] = useState("");
  const [bindCode, setBindCode] = useState(initialInviteCode);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (initialInviteCode) setBindCode(initialInviteCode);
  }, [initialInviteCode]);

  const overviewQuery = useQuery({
    queryKey: ["distribution", "overview"],
    queryFn: async (): Promise<OverviewData> => {
      const [overview, status, levels] = await Promise.all([
        apiClient.get<DistributionOverview>("/api/v1/mall/distribution/overview"),
        apiClient.get<DistributionStatus>("/api/v1/mall/distribution/status"),
        apiClient.get<{ items: DistributionLevel[] }>("/api/v1/mall/distribution/levels"),
      ]);
      return { overview, status, levels: levels.items ?? [] };
    },
  });
  const teamQuery = useQuery({
    queryKey: ["distribution", "team"],
    queryFn: () => apiClient.get<TeamData>("/api/v1/mall/distribution/team?depth=0&page=1&page_size=20"),
    enabled: tab === "team",
  });
  const commissionQuery = useQuery({
    queryKey: ["distribution", "commissions", commissionStatus],
    queryFn: () =>
      apiClient.get<PagedCommissions>(
        `/api/v1/mall/distribution/commissions?page=1&page_size=50${
          commissionStatus ? `&status=${encodeURIComponent(commissionStatus)}` : ""
        }`,
      ),
    enabled: tab === "commissions",
  });
  const billsQuery = useQuery({
    queryKey: ["distribution", "bills"],
    queryFn: () => apiClient.get<{ items: DistributionMonthBill[] }>("/api/v1/mall/distribution/month-bill"),
    enabled: tab === "bills",
  });
  const billDetailQuery = useQuery({
    queryKey: ["distribution", "bill", billMonth],
    queryFn: () =>
      apiClient.get<DistributionMonthBillDetail>(
        `/api/v1/mall/distribution/month-bill/${encodeURIComponent(billMonth)}`,
      ),
    enabled: tab === "bills" && !!billMonth,
  });
  const posterQuery = useQuery({
    queryKey: ["distribution", "poster"],
    queryFn: async (): Promise<PosterData> => {
      const [poster, goods] = await Promise.all([
        apiClient.get<DistributionPoster>("/api/v1/mall/distribution/poster"),
        apiClient.get<{ items: DistributionGoods[] }>("/api/v1/mall/distribution/goods"),
      ]);
      return { poster, goods: goods.items ?? [] };
    },
    enabled: tab === "poster",
  });

  const overviewData = overviewQuery.data;
  const overview = overviewData?.overview;
  const status = overviewData?.status;
  const member = overview?.member ?? status?.member ?? null;
  const approved = !!member?.is_distribution;
  const frozen = !!member?.is_frozen;
  const pendingApply = status?.latest_application?.status === "pending";
  const parentAccountId = member?.parent_account_id || overview?.parent_account_id || "";
  const inviteCode = posterQuery.data?.poster?.invite_code ?? "";
  const mobileInviteLink = useMemo(
    () => (inviteCode ? Linking.createURL(`/distribution/invite/${inviteCode}`) : ""),
    [inviteCode],
  );

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["distribution"] });
    }, [queryClient]),
  );

  async function refresh() {
    setRefreshing(true);
    try {
      await queryClient.invalidateQueries({ queryKey: ["distribution"] });
    } finally {
      setRefreshing(false);
    }
  }

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/(tabs)/profile");
  }

  async function apply() {
    if (busy) return;
    setBusy("apply");
    setError("");
    setNotice("");
    try {
      const result = await apiClient.post<{ status: string }>("/api/v1/mall/distribution/apply", {
        note: "移动端申请分销资格",
      });
      setNotice(result.status === "approved" ? "已开通分销资格" : "申请已提交，请等待审核");
      await queryClient.invalidateQueries({ queryKey: ["distribution"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "申请分销失败");
    } finally {
      setBusy("");
    }
  }

  async function bind() {
    const code = bindCode.trim();
    if (!code || busy) {
      if (!code) setError("请输入邀请码");
      return;
    }
    setBusy("bind");
    setError("");
    setNotice("");
    try {
      await apiClient.post("/api/v1/mall/distribution/bind", { invite_code: code });
      setNotice("邀请关系绑定成功");
      setBindCode("");
      await queryClient.invalidateQueries({ queryKey: ["distribution"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "绑定邀请关系失败");
    } finally {
      setBusy("");
    }
  }

  async function shareInvite() {
    const poster = posterQuery.data?.poster;
    if (!poster?.invite_code || !mobileInviteLink) return;
    setError("");
    setNotice("");
    try {
      await Share.share({
        message: `我在 SaleBot 商城开通了分销，使用邀请码 ${poster.invite_code} 或打开 ${mobileInviteLink} 绑定邀请关系。`,
      });
      setNotice("已打开系统分享");
    } catch {
      setError("无法调起系统分享，可复制邀请码和链接发送给好友");
    }
  }

  function goToProduct(productId: string) {
    router.push({ pathname: "/mall/product/[productId]", params: { productId } });
  }

  function renderOverview(data: OverviewData) {
    const item = data.overview;
    const currentMember = item.member ?? data.status.member ?? null;
    const currentApproved = !!currentMember?.is_distribution;
    const currentPending = data.status.latest_application?.status === "pending";
    const rejectedNote =
      data.status.latest_application?.status === "rejected"
        ? data.status.latest_application.reviewer_note
        : "";
    const qualificationLabel = currentApproved
      ? currentMember?.is_frozen
        ? "已冻结"
        : "已开通"
      : currentPending
        ? "待审核"
        : "未开通";
    return (
      <>
        {!item.enabled ? (
          <View style={styles.noticeBox}>
            <Text style={styles.noticeTitle}>分销功能暂未开启</Text>
            <Text style={styles.muted}>
              {currentApproved
                ? "你的历史资格、团队与佣金数据仍可查看；新申请与新佣金暂不可用。"
                : "请在后台开启分销功能后再申请。"}
            </Text>
          </View>
        ) : null}

        <View style={styles.card}>
          <View style={styles.rowBetween}>
            <Text style={styles.cardTitle}>我的分销资格</Text>
            <Badge
              label={qualificationLabel}
              tone={
                currentApproved
                  ? currentMember?.is_frozen
                    ? "danger"
                    : "success"
                  : currentPending
                    ? "warning"
                    : "default"
              }
            />
          </View>
          {currentApproved ? (
            <>
              <Text style={styles.bodyText}>
                当前等级：{item.level?.name ?? "未定级"} · 佣金比例 {percent(item.level?.ratio ?? 0)}
              </Text>
              <Text style={styles.bodyText}>
                邀请码：<Text style={styles.code}>{item.invite_code || "—"}</Text>
              </Text>
              {currentMember?.is_frozen ? <Text style={styles.warning}>分销资格已冻结，暂不能获得新佣金。</Text> : null}
            </>
          ) : (
            <>
              <Text style={styles.bodyText}>
                {currentPending
                  ? "申请正在审核中，请耐心等待。"
                  : "开通后邀请好友下单可获得佣金，佣金结算后进入余额并可提现。"}
              </Text>
              {rejectedNote ? <Text style={styles.warning}>驳回原因：{rejectedNote}</Text> : null}
              {!currentPending ? (
                <AppButton
                  title="申请分销资格"
                  loading={busy === "apply"}
                  disabled={!!busy || !item.enabled || !!currentMember?.is_frozen}
                  onPress={() => void apply()}
                />
              ) : null}
            </>
          )}
        </View>

        {currentMember?.is_frozen ? null : (
          <View style={styles.card}>
            <Text style={styles.cardTitle}>邀请关系</Text>
            {parentAccountId ? (
              <Text style={styles.bodyText}>我的上级：{parentAccountId}</Text>
            ) : (
              <>
                <Text style={styles.muted}>
                  如果好友邀请你加入分销，请填写好友的邀请码绑定上下级关系；绑定后不可修改。
                </Text>
                <TextField
                  label="邀请码"
                  placeholder="请输入好友邀请码"
                  autoCapitalize="characters"
                  value={bindCode}
                  onChangeText={setBindCode}
                />
                <AppButton
                  title="绑定邀请关系"
                  variant="secondary"
                  loading={busy === "bind"}
                  disabled={!!busy || !bindCode.trim() || !item.enabled}
                  onPress={() => void bind()}
                />
              </>
            )}
          </View>
        )}

        <View style={styles.metricGrid}>
          <View style={styles.metricCard}>
            <Text style={styles.metricValue}>¥{formatMoney(item.commission.settled)}</Text>
            <Text style={styles.metricLabel}>已结算佣金</Text>
          </View>
          <View style={styles.metricCard}>
            <Text style={styles.metricValue}>¥{formatMoney(item.commission.pending)}</Text>
            <Text style={styles.metricLabel}>待结算佣金</Text>
          </View>
          <View style={styles.metricCard}>
            <Text style={styles.metricValue}>¥{formatMoney(item.wallet.available)}</Text>
            <Text style={styles.metricLabel}>可提现余额</Text>
          </View>
          <View style={styles.metricCard}>
            <Text style={styles.metricValue}>{item.fans.total}</Text>
            <Text style={styles.metricLabel}>团队人数</Text>
          </View>
          <View style={styles.metricCard}>
            <Text style={styles.metricValue}>{item.order_count}</Text>
            <Text style={styles.metricLabel}>分销订单数</Text>
          </View>
          <View style={styles.metricCard}>
            <Text style={styles.metricValue}>{item.invite_count}</Text>
            <Text style={styles.metricLabel}>直接邀请人数</Text>
          </View>
        </View>
        <Text style={styles.muted}>
          钱包余额 ¥{formatMoney(item.wallet.balance)} · 冻结 ¥{formatMoney(item.wallet.frozen)} · 最高 {item.config.max_depth} 级 · 佣金结算等待 {item.config.settle_days} 天
        </Text>
        <AppButton title="余额提现" variant="secondary" onPress={() => router.push("/withdraw")} />

        <Text style={styles.sectionTitle}>当前等级与升级条件</Text>
        {data.levels.length ? (
          data.levels.map((level) => (
            <View key={level.id} style={[styles.listCard, item.level?.id === level.id && styles.currentCard]}>
              <View style={styles.flex}>
                <View style={styles.rowBetween}>
                  <Text style={styles.itemTitle}>
                    L{level.level} · {level.name}
                  </Text>
                  {item.level?.id === level.id ? <Badge label="当前等级" tone="success" /> : null}
                </View>
                <Text style={styles.muted}>
                  佣金比例 {percent(level.ratio)} · 升级条件：{distributionLevelCondition(level)}
                </Text>
              </View>
            </View>
          ))
        ) : (
          <EmptyHint>暂未配置分销等级。</EmptyHint>
        )}
      </>
    );
  }

  function renderTeam() {
    if (teamQuery.isLoading) return <LoadingView message="正在加载团队…" />;
    if (teamQuery.isError || !teamQuery.data) {
      return (
        <ErrorBanner
          message={teamQuery.error instanceof Error ? teamQuery.error.message : "团队加载失败"}
          onRetry={() => void teamQuery.refetch()}
        />
      );
    }
    const team = teamQuery.data;
    const items = team.items ?? [];
    return (
      <>
        <View style={styles.card}>
          <Text style={styles.bodyText}>
            一级 {team.counts?.["1"] ?? 0} 人 · 二级 {team.counts?.["2"] ?? 0} 人 · 三级 {team.counts?.["3"] ?? 0} 人
          </Text>
          <Text style={styles.muted}>好友通过你的邀请码或链接绑定后进入团队。</Text>
        </View>
        {items.length ? (
          items.map((item) => (
            <View key={`${item.account_id}-${item.depth}`} style={styles.listCard}>
              <View style={styles.flex}>
                <Text style={styles.itemTitle}>
                  {item.display_name || item.username || item.account_id.slice(-6)}
                </Text>
                <Text style={styles.muted}>
                  第 {item.depth} 级粉丝 · 绑定时间 {formatDateTime(item.bound_at) || "—"}
                </Text>
              </View>
              <Badge label={`${item.depth} 级粉丝`} tone={item.depth === 1 ? "primary" : "default"} />
            </View>
          ))
        ) : (
          <EmptyHint>暂无团队成员。</EmptyHint>
        )}
      </>
    );
  }

  function renderCommissions() {
    return (
      <>
        <View style={styles.filterRow}>
          {COMMISSION_FILTERS.map((filter) => (
            <Pressable
              key={filter.value}
              accessibilityRole="button"
              accessibilityLabel={`佣金筛选 ${filter.label}`}
              onPress={() => setCommissionStatus(filter.value)}
              style={[styles.filter, commissionStatus === filter.value && styles.filterActive]}
            >
              <Text style={[styles.filterText, commissionStatus === filter.value && styles.filterTextActive]}>
                {filter.label}
              </Text>
            </Pressable>
          ))}
        </View>
        {commissionQuery.isLoading ? (
          <LoadingView message="正在加载佣金明细…" />
        ) : commissionQuery.isError || !commissionQuery.data ? (
          <ErrorBanner
            message={commissionQuery.error instanceof Error ? commissionQuery.error.message : "佣金明细加载失败"}
            onRetry={() => void commissionQuery.refetch()}
          />
        ) : commissionQuery.data.items.length ? (
          commissionQuery.data.items.map(commissionLine)
        ) : (
          <EmptyHint>该状态下暂无佣金记录。</EmptyHint>
        )}
      </>
    );
  }

  function renderBills() {
    return (
      <>
        {billsQuery.isLoading ? (
          <LoadingView message="正在加载月账单…" />
        ) : billsQuery.isError || !billsQuery.data ? (
          <ErrorBanner
            message={billsQuery.error instanceof Error ? billsQuery.error.message : "月账单加载失败"}
            onRetry={() => void billsQuery.refetch()}
          />
        ) : billsQuery.data.items.length ? (
          billsQuery.data.items.map((bill) => (
            <Pressable
              key={bill.month}
              accessibilityRole="button"
              accessibilityLabel={`查看账单 ${bill.month}`}
              onPress={() => setBillMonth(bill.month)}
              style={({ pressed }) => [
                styles.listCard,
                billMonth === bill.month && styles.currentCard,
                pressed && styles.pressed,
              ]}
            >
              <View style={styles.flex}>
                <Text style={styles.itemTitle}>{bill.month}</Text>
                <Text style={styles.muted}>
                  订单 {bill.order_count} 笔 · 佣金合计 ¥{formatMoney(bill.commission_total)}（已结算 ¥{formatMoney(bill.settled_total)} · 待结算 ¥{formatMoney(bill.pending_total)} · 失效 ¥{formatMoney(bill.invalid_total)}）
                </Text>
                <Text style={styles.linkText}>查看明细 ›</Text>
              </View>
            </Pressable>
          ))
        ) : (
          <EmptyHint>暂无月账单。</EmptyHint>
        )}
        {billMonth ? (
          <>
            <Text style={styles.sectionTitle}>{billMonth} 账单明细</Text>
            {billDetailQuery.isLoading ? (
              <LoadingView message="正在加载账单明细…" />
            ) : billDetailQuery.isError || !billDetailQuery.data ? (
              <ErrorBanner
                message={billDetailQuery.error instanceof Error ? billDetailQuery.error.message : "账单明细加载失败"}
                onRetry={() => void billDetailQuery.refetch()}
              />
            ) : billDetailQuery.data.items.length ? (
              billDetailQuery.data.items.map(commissionLine)
            ) : (
              <EmptyHint>该月无记录。</EmptyHint>
            )}
          </>
        ) : null}
      </>
    );
  }

  function renderPoster() {
    if (posterQuery.isLoading) return <LoadingView message="正在加载推广信息…" />;
    if (posterQuery.isError || !posterQuery.data) {
      return (
        <ErrorBanner
          message={posterQuery.error instanceof Error ? posterQuery.error.message : "推广信息加载失败"}
          onRetry={() => void posterQuery.refetch()}
        />
      );
    }
    const { poster, goods } = posterQuery.data;
    return (
      <>
        {poster.invite_code ? (
          <View style={styles.card}>
            <Text style={styles.cardTitle}>推广邀请</Text>
            <Text style={styles.codeLabel}>邀请码</Text>
            <Text style={styles.codeLarge}>{poster.invite_code}</Text>
            <Text style={styles.muted}>邀请链接（好友登录后打开即可填写邀请码绑定）：</Text>
            <Text style={styles.linkValue} selectable>{mobileInviteLink}</Text>
            <AppButton title="分享给好友" variant="secondary" onPress={() => void shareInvite()} />
            <Text style={styles.muted}>
              好友通过你的邀请码或链接绑定后成为你的粉丝；请勿邀请自己或已绑定其他上级的账号。
            </Text>
          </View>
        ) : (
          <EmptyHint>先申请并开通分销资格，才能生成专属邀请码。</EmptyHint>
        )}
        <Text style={styles.sectionTitle}>可推广商品</Text>
        {goods.length ? (
          goods.map((goodsItem) => (
            <Pressable
              key={goodsItem.id}
              accessibilityRole="button"
              accessibilityLabel={`查看分销商品 ${goodsItem.product?.title ?? goodsItem.product_id}`}
              onPress={() => goToProduct(goodsItem.product_id)}
              style={({ pressed }) => [styles.listCard, pressed && styles.pressed]}
            >
              <View style={styles.flex}>
                <Text style={styles.itemTitle}>{goodsItem.product?.title ?? "分销商品"}</Text>
                <Text style={styles.muted}>默认佣金比例 {percent(goodsItem.ratio)}</Text>
              </View>
              <Text style={styles.linkText}>查看商品 ›</Text>
            </Pressable>
          ))
        ) : (
          <EmptyHint>暂无可推广的分销商品。</EmptyHint>
        )}
      </>
    );
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="分销中心"
        subtitle="邀请好友下单，佣金结算后可提现"
        onBack={back}
      />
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
        {initialInviteCode ? (
          <SuccessBanner message={`好友邀请你绑定分销关系，邀请码 ${initialInviteCode}`} />
        ) : null}

        <AppButton title="余额提现" onPress={() => router.push("/withdraw")} />
        <View style={styles.tabs}>
          {TABS.map((item) => (
            <Pressable
              key={item.key}
              accessibilityRole="tab"
              accessibilityLabel={item.label}
              accessibilityState={{ selected: tab === item.key }}
              onPress={() => {
                setTab(item.key);
                setError("");
                setNotice("");
              }}
              style={[styles.tab, tab === item.key && styles.tabActive]}
            >
              <Text style={[styles.tabText, tab === item.key && styles.tabTextActive]}>{item.label}</Text>
            </Pressable>
          ))}
        </View>

        {tab === "overview" ? (
          overviewQuery.isLoading ? (
            <LoadingView message="正在加载分销信息…" />
          ) : overviewQuery.isError || !overviewData ? (
            <ErrorBanner
              message={overviewQuery.error instanceof Error ? overviewQuery.error.message : "分销信息加载失败"}
              onRetry={() => void overviewQuery.refetch()}
            />
          ) : (
            renderOverview(overviewData)
          )
        ) : tab === "team" ? (
          renderTeam()
        ) : tab === "commissions" ? (
          renderCommissions()
        ) : tab === "bills" ? (
          renderBills()
        ) : (
          renderPoster()
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  flex: { flex: 1 },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  tabs: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  tab: {
    minHeight: 38,
    paddingHorizontal: spacing.md,
    justifyContent: "center",
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  tabActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  tabText: { color: colors.muted, fontSize: 12, fontWeight: "600" },
  tabTextActive: { color: colors.white },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  noticeBox: {
    backgroundColor: "#FFFAEB",
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: "#FEDF89",
    padding: spacing.lg,
    gap: spacing.xs,
  },
  noticeTitle: { color: colors.text, fontSize: 14, fontWeight: "800" },
  rowBetween: { flexDirection: "row", alignItems: "flex-start", justifyContent: "space-between", gap: spacing.md },
  cardTitle: { color: colors.text, fontSize: 16, fontWeight: "800", flex: 1 },
  bodyText: { color: colors.text, fontSize: 13, lineHeight: 21 },
  muted: { color: colors.muted, fontSize: 12, lineHeight: 18 },
  warning: { color: colors.danger, fontSize: 12, lineHeight: 18 },
  code: { color: colors.primary, fontWeight: "800" },
  codeLabel: { color: colors.muted, fontSize: 12, marginTop: spacing.xs },
  codeLarge: { color: colors.primary, fontSize: 28, fontWeight: "800", letterSpacing: 2 },
  linkValue: { color: colors.primary, fontSize: 12, lineHeight: 18 },
  metricGrid: { flexDirection: "row", flexWrap: "wrap", gap: spacing.md },
  metricCard: {
    width: "48%",
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: 3,
  },
  metricValue: { color: colors.primary, fontSize: 18, fontWeight: "800" },
  metricLabel: { color: colors.muted, fontSize: 12 },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800", marginTop: spacing.xs },
  listCard: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    backgroundColor: colors.surface,
    borderRadius: radii.md,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
  },
  currentCard: { borderColor: colors.primary },
  pressed: { backgroundColor: colors.primarySoft },
  itemTitle: { color: colors.text, fontSize: 14, fontWeight: "700", flex: 1 },
  amount: { color: colors.primary, fontSize: 16, fontWeight: "800", marginTop: 3 },
  linkText: { color: colors.primary, fontSize: 13, fontWeight: "700", marginTop: spacing.xs },
  filterRow: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  filter: {
    minHeight: 36,
    paddingHorizontal: spacing.md,
    justifyContent: "center",
    borderRadius: radii.pill,
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
  },
  filterActive: { backgroundColor: colors.primary, borderColor: colors.primary },
  filterText: { color: colors.muted, fontSize: 12, fontWeight: "600" },
  filterTextActive: { color: colors.white },
});
