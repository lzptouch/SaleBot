import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Image, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import { productImageSource } from "../../shared/media";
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
import { formatMoney } from "../mall/format";
import {
  AFTER_SALE_LOG_LABELS,
  AFTER_SALE_STATUS_LABELS,
  REAPPLY_STATUSES,
  REFUND_ORDER_STATUS_LABELS,
  afterSaleStatusTone,
  refundTypeLabel,
  type AfterSaleDetail,
  type AfterSaleRequest,
} from "./types";

export function AfterSaleDetailScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{ requestId?: string | string[] }>();
  const requestId = Array.isArray(params.requestId) ? params.requestId[0] : params.requestId ?? "";
  const [acting, setActing] = useState("");
  const [confirmCancel, setConfirmCancel] = useState(false);
  const [returnOpen, setReturnOpen] = useState(false);
  const [companyCode, setCompanyCode] = useState("SF");
  const [trackingNo, setTrackingNo] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const query = useQuery({
    queryKey: ["refund-request", requestId],
    queryFn: () =>
      apiClient.get<AfterSaleDetail>(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}`),
    enabled: !!requestId,
  });
  const request = query.data;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/after-sales");
  }

  async function reload(message: string) {
    setError("");
    setNotice(message);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["refund-request", requestId] }),
      queryClient.invalidateQueries({ queryKey: ["refund-requests"] }),
      queryClient.invalidateQueries({ queryKey: ["refunds", request?.order_id] }),
      queryClient.invalidateQueries({ queryKey: ["order", request?.order_id] }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
    ]);
  }

  async function cancelRequest() {
    if (!request || acting) return;
    setActing("cancel");
    setError("");
    setNotice("");
    try {
      await apiClient.post(`/api/v1/mall/refund-requests/${encodeURIComponent(request.id)}/cancel`, {});
      setConfirmCancel(false);
      await reload("售后申请已撤销");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "撤销售后申请失败");
    } finally {
      setActing("");
    }
  }

  async function reapplyRequest() {
    if (!request || acting) return;
    setActing("reapply");
    setError("");
    setNotice("");
    try {
      const created = await apiClient.post<AfterSaleRequest>(
        `/api/v1/mall/refund-requests/${encodeURIComponent(request.id)}/reapply`,
        {},
      );
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["refund-requests"] }),
        queryClient.invalidateQueries({ queryKey: ["refunds", request.order_id] }),
        queryClient.invalidateQueries({ queryKey: ["order", request.order_id] }),
      ]);
      router.replace({
        pathname: "/after-sales/[requestId]",
        params: { requestId: created.id },
      });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "再次申请售后失败");
    } finally {
      setActing("");
    }
  }

  async function submitReturnLogistics() {
    if (!request || acting) return;
    setError("");
    setNotice("");
    if (!trackingNo.trim()) {
      setError("请填写退货物流单号");
      return;
    }
    setActing("return");
    try {
      await apiClient.post(
        `/api/v1/mall/refund-requests/${encodeURIComponent(request.id)}/return-logistics`,
        {
          company_code: companyCode.trim().toUpperCase() || "SF",
          tracking_no: trackingNo.trim(),
        },
      );
      setReturnOpen(false);
      await reload("退货物流已提交，等待商家确认收货");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "提交退货物流失败");
    } finally {
      setActing("");
    }
  }

  if (query.isLoading) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="售后进度" onBack={back} />
        <LoadingView message="正在加载售后详情…" />
      </SafeAreaView>
    );
  }
  if (query.isError || !request) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="售后进度" onBack={back} />
        <View style={styles.content}>
          <ErrorBanner
            message={query.error instanceof Error ? query.error.message : "售后单不存在"}
            onRetry={() => void query.refetch()}
          />
          <AppButton title="返回售后列表" variant="secondary" onPress={() => router.replace("/after-sales")} />
        </View>
      </SafeAreaView>
    );
  }

  const logs = [...(request.logs ?? [])].reverse();
  const returnFormAllowed = request.status === "approved" && request.type === "return_refund";

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="售后进度"
        subtitle={request.refund_no}
        onBack={back}
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={query.isRefetching}
            onRefresh={() => void query.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}

        <View style={styles.card}>
          <View style={styles.statusRow}>
            <Text style={styles.amount}>¥{formatMoney(request.amount)}</Text>
            <Badge
              label={AFTER_SALE_STATUS_LABELS[request.status] ?? request.status}
              tone={afterSaleStatusTone(request.status)}
            />
          </View>
          <Text style={styles.type}>{refundTypeLabel(request.type)} · 数量 {request.quantity ?? 1}</Text>
          <Text style={styles.reason}>{request.reason || "未填写原因"}</Text>
          {request.operator_note ? (
            <View style={styles.noteBox}>
              <Text style={styles.noteLabel}>商家备注</Text>
              <Text style={styles.noteText}>{request.operator_note}</Text>
            </View>
          ) : null}
          <View style={styles.infoRow}>
            <Text style={styles.infoLabel}>售后单号</Text>
            <Text style={styles.infoValue} selectable>{request.refund_no}</Text>
          </View>
          <View style={styles.infoRow}>
            <Text style={styles.infoLabel}>申请时间</Text>
            <Text style={styles.infoValue}>{formatDateTime(request.applied_at || request.created_at) || "—"}</Text>
          </View>
          {request.approved_at ? (
            <View style={styles.infoRow}>
              <Text style={styles.infoLabel}>批准时间</Text>
              <Text style={styles.infoValue}>{formatDateTime(request.approved_at) || "—"}</Text>
            </View>
          ) : null}
          {request.return_tracking_no ? (
            <View style={styles.infoRow}>
              <Text style={styles.infoLabel}>退货物流</Text>
              <Text style={styles.infoValue}>
                {request.return_company_code || "—"} / {request.return_tracking_no}
              </Text>
            </View>
          ) : null}
        </View>

        {(request.evidence_images ?? []).length ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>凭证图片</Text>
            <View style={styles.imageRow}>
              {(request.evidence_images ?? []).map((url, index) => {
                const source = productImageSource(url);
                return source ? (
                  <Image key={`${url}-${index}`} source={source} style={styles.evidenceImage} />
                ) : null;
              })}
            </View>
          </View>
        ) : null}

        {request.status === "applied" ? (
          confirmCancel ? (
            <View style={styles.card}>
              <Text style={styles.confirmText}>确认撤销该售后申请？撤销后可在售后详情中再次申请。</Text>
              <View style={styles.formActions}>
                <View style={styles.flex}>
                  <AppButton
                    title="确认撤销"
                    loading={acting === "cancel"}
                    disabled={!!acting}
                    onPress={() => void cancelRequest()}
                  />
                </View>
                <View style={styles.flex}>
                  <AppButton
                    title="保留申请"
                    variant="secondary"
                    disabled={!!acting}
                    onPress={() => setConfirmCancel(false)}
                  />
                </View>
              </View>
            </View>
          ) : (
            <AppButton
              title="撤销申请"
              variant="secondary"
              loading={acting === "cancel"}
              disabled={!!acting}
              onPress={() => setConfirmCancel(true)}
            />
          )
        ) : null}

        {REAPPLY_STATUSES.includes(request.status) ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>再次申请售后</Text>
            <Text style={styles.muted}>
              将在当前订单商品上按原金额和原因重新提交一张售后单，必要时可联系客服调整方案。
            </Text>
            <AppButton
              title="再次申请"
              loading={acting === "reapply"}
              disabled={!!acting}
              onPress={() => void reapplyRequest()}
            />
          </View>
        ) : null}

        {returnFormAllowed ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>退货物流</Text>
            {returnOpen ? (
              <>
                <TextField
                  label="快递公司编码"
                  hint="常见编码：SF（顺丰）、YTO（圆通）、ZTO（中通）、YD（韵达）"
                  placeholder="如 SF"
                  value={companyCode}
                  onChangeText={setCompanyCode}
                />
                <TextField
                  label="退货物流单号"
                  placeholder="请输入退货物流单号"
                  value={trackingNo}
                  onChangeText={setTrackingNo}
                />
                <View style={styles.formActions}>
                  <View style={styles.flex}>
                    <AppButton
                      title="提交退货物流"
                      loading={acting === "return"}
                      disabled={!!acting}
                      onPress={() => void submitReturnLogistics()}
                    />
                  </View>
                  <View style={styles.flex}>
                    <AppButton
                      title="取消"
                      variant="secondary"
                      disabled={!!acting}
                      onPress={() => setReturnOpen(false)}
                    />
                  </View>
                </View>
              </>
            ) : (
              <>
                <Text style={styles.muted}>
                  {request.return_tracking_no
                    ? "退货物流已提交，等待商家确认收货。商家确认后将进入退款。"
                    : `商家已批准退货退款。请寄回商品后填写退货物流，当前填写：${
                        request.return_company_code || "—"
                      } / ${request.return_tracking_no || "未填写"}`}
                </Text>
                <AppButton
                  title={request.return_tracking_no ? "修改退货物流" : "填写退货物流"}
                  variant="secondary"
                  disabled={!!acting}
                  onPress={() => {
                    setCompanyCode(request.return_company_code || "SF");
                    setTrackingNo(request.return_tracking_no || "");
                    setReturnOpen(true);
                  }}
                />
              </>
            )}
          </View>
        ) : null}

        {(request.refund_orders ?? []).length ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>退款流水</Text>
            {(request.refund_orders ?? []).map((refund) => (
              <View key={refund.id} style={styles.refundRow}>
                <View style={styles.flex}>
                  <Text style={styles.refundTitle}>
                    ¥{formatMoney(refund.amount)} · {refund.channel || "原支付渠道"}
                  </Text>
                  {refund.failure_reason ? (
                    <Text style={styles.muted}>{refund.failure_reason}</Text>
                  ) : null}
                </View>
                <Badge
                  label={REFUND_ORDER_STATUS_LABELS[refund.status] ?? refund.status}
                  tone={
                    refund.status === "success"
                      ? "success"
                      : refund.status === "failed"
                        ? "danger"
                        : "warning"
                  }
                />
              </View>
            ))}
          </View>
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>处理进度</Text>
          {logs.length ? (
            logs.map((log, index) => (
              <View key={log.id} style={[styles.logRow, index > 0 && styles.logBorder]}>
                <Text style={styles.logTitle}>{AFTER_SALE_LOG_LABELS[log.action] ?? log.action}</Text>
                {log.note ? <Text style={styles.logNote}>{log.note}</Text> : null}
                <Text style={styles.logTime}>
                  {formatDateTime(log.created_at) || "—"}
                  {log.operator_role === "user" ? " · 用户" : log.operator_role ? " · 商家/系统" : ""}
                </Text>
              </View>
            ))
          ) : (
            <Text style={styles.muted}>暂无处理记录。</Text>
          )}
        </View>

        <AppButton
          title="查看关联订单"
          variant="secondary"
          onPress={() =>
            router.push({
              pathname: "/orders/[orderId]",
              params: { orderId: request.order_id },
            })
          }
        />
        <AppButton
          title="联系售后客服"
          variant="secondary"
          onPress={() => router.push("/messages/service")}
        />
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.md },
  card: {
    backgroundColor: colors.surface,
    borderRadius: radii.lg,
    borderWidth: 1,
    borderColor: colors.border,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  statusRow: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.md },
  amount: { color: colors.primary, fontSize: 26, fontWeight: "800" },
  type: { color: colors.muted, fontSize: 13 },
  reason: { color: colors.text, fontSize: 14, lineHeight: 21 },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800" },
  muted: { color: colors.muted, fontSize: 13, lineHeight: 20 },
  infoRow: { flexDirection: "row", justifyContent: "space-between", gap: spacing.lg },
  infoLabel: { color: colors.muted, fontSize: 13 },
  infoValue: { color: colors.text, fontSize: 13, fontWeight: "600", flex: 1, textAlign: "right" },
  noteBox: { backgroundColor: colors.subtle, borderRadius: radii.md, padding: spacing.md, gap: 4 },
  noteLabel: { color: colors.muted, fontSize: 11, fontWeight: "700" },
  noteText: { color: colors.text, fontSize: 13, lineHeight: 20 },
  confirmText: { color: colors.text, fontSize: 14, lineHeight: 21 },
  formActions: { flexDirection: "row", gap: spacing.md },
  flex: { flex: 1 },
  imageRow: { flexDirection: "row", flexWrap: "wrap", gap: spacing.sm },
  evidenceImage: { width: 76, height: 76, borderRadius: radii.sm, backgroundColor: colors.subtle },
  refundRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingVertical: spacing.sm,
  },
  refundTitle: { color: colors.text, fontSize: 13, fontWeight: "700" },
  logRow: { paddingVertical: spacing.sm, gap: 4 },
  logBorder: { borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border },
  logTitle: { color: colors.text, fontSize: 14, fontWeight: "700" },
  logNote: { color: colors.text, fontSize: 13, lineHeight: 20 },
  logTime: { color: colors.muted, fontSize: 11 },
});
