import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallOrder, MallOrderItem } from "@salebot/types";
import { useLocalSearchParams, useRouter } from "expo-router";
import { Image, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { buildUploadForm } from "../../shared/api/upload";
import { formatDateTime, statusLabel } from "../../shared/format";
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
import { QuantityStepper } from "../mall/components/QuantityStepper";
import { pickChatImage } from "../chat/pickChatImage";
import { formatMoney } from "../mall/format";

const PAY_METHOD_LABELS: Record<string, string> = {
  balance: "余额支付",
  mock: "模拟支付",
  cod: "货到付款",
  wechat: "微信支付",
  alipay: "支付宝",
};

const REFUND_STATUS_LABELS: Record<string, string> = {
  applied: "待审核",
  approved: "已批准",
  received: "已收货",
  refunded: "已退款",
  rejected: "已拒绝",
  cancelled: "已取消",
  receipt_rejected: "拒绝收货",
  settled: "已结算",
  failed: "失败",
};

const EXTERNAL_PAY_METHODS = new Set(["wechat", "alipay"]);

type PayMethod = { code: string; name: string; enabled?: boolean; description?: string };
type RefundRequest = {
  id: string;
  refund_no: string;
  order_id: string;
  order_item_id: string;
  type: string;
  amount: string | number;
  reason: string;
  status: string;
  quantity?: number;
  return_company_code?: string;
  return_tracking_no?: string;
  operator_note?: string;
  created_at?: string;
};
type Logistics = {
  order_no: string;
  logistics_no: string;
  company_name: string;
  status_label: string;
  trail: Array<{ status: string; status_label: string; text: string; reached: boolean }>;
};
type RefundPage = { items: RefundRequest[]; total: number };
type PickupCode = {
  order_id: string;
  order_no: string;
  status: string;
  verification_status: string;
  verification_code: string;
  expired: boolean;
  verified: boolean;
  shop: { name: string; address: string; phone: string; business_hours: string } | null;
};

function tone(status: string): "default" | "primary" | "success" | "danger" | "warning" {
  if (status === "completed") return "success";
  if (status === "cancelled" || status === "refunded") return "danger";
  if (status === "created") return "warning";
  return "primary";
}

function refundTone(status: string): "default" | "success" | "danger" | "warning" {
  if (status === "refunded") return "success";
  if (status === "rejected" || status === "failed" || status === "receipt_rejected") return "danger";
  if (["applied", "approved", "received"].includes(status)) return "warning";
  return "default";
}

function refundTypeLabel(type: string): string {
  return type === "return_refund" ? "退货退款" : "仅退款";
}

export function OrderDetailScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{ orderId?: string | string[] }>();
  const orderId = Array.isArray(params.orderId) ? params.orderId[0] : params.orderId ?? "";
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [acting, setActing] = useState("");
  const [confirmAction, setConfirmAction] = useState<"cancel" | "receive" | "">("");
  const [payMethod, setPayMethod] = useState("");
  const [refundItemId, setRefundItemId] = useState("");
  const [refundType, setRefundType] = useState("refund_only");
  const [refundQuantity, setRefundQuantity] = useState(1);
  const [refundAmount, setRefundAmount] = useState("");
  const [refundReason, setRefundReason] = useState("");
  const [refundImages, setRefundImages] = useState<string[]>([]);
  const [refundUploading, setRefundUploading] = useState(false);
  const [returnRequestId, setReturnRequestId] = useState("");
  const [returnCompanyCode, setReturnCompanyCode] = useState("SF");
  const [returnTrackingNo, setReturnTrackingNo] = useState("");

  const orderQuery = useQuery({
    queryKey: ["order", orderId],
    queryFn: () => apiClient.get<MallOrder>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}`),
    enabled: !!orderId,
  });
  const order = orderQuery.data;
  const payMethodsQuery = useQuery({
    queryKey: ["mall", "pay-methods", "order"],
    queryFn: () => apiClient.get<{ items: PayMethod[] }>("/api/v1/mall/pay-methods?scene=order"),
    enabled: order?.status === "created",
  });
  const refundsQuery = useQuery({
    queryKey: ["refunds", orderId],
    queryFn: () => apiClient.get<RefundPage>(`/api/v1/mall/refund-requests?order_id=${encodeURIComponent(orderId)}`),
    enabled: !!orderId,
  });
  const logisticsQuery = useQuery({
    queryKey: ["order", orderId, "logistics"],
    queryFn: () => apiClient.get<Logistics>(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/logistics`),
    enabled: !!orderId && !!order?.logistics_no && ["shipped", "completed"].includes(order.status),
  });
  const pickupQuery = useQuery({
    queryKey: ["selffetch", "code", orderId],
    queryFn: () =>
      apiClient.get<PickupCode>(`/api/v1/mall/selffetch/orders/${encodeURIComponent(orderId)}/code`),
    enabled: !!orderId && order?.delivery_type === "selffetch",
  });

  const refunds = refundsQuery.data?.items ?? [];
  const usablePayMethods = (payMethodsQuery.data?.items ?? []).filter(
    (item) => item.enabled !== false && !EXTERNAL_PAY_METHODS.has(item.code),
  );
  const hasExternalPayMethods = (payMethodsQuery.data?.items ?? []).some(
    (item) => item.enabled !== false && EXTERNAL_PAY_METHODS.has(item.code),
  );
  const canRefund = !!order && ["paid", "shipped", "completed"].includes(order.status);
  const refundItem = order?.items?.find((item) => item.id === refundItemId) ?? null;

  useEffect(() => {
    if (payMethod || !usablePayMethods.length) return;
    setPayMethod(usablePayMethods[0].code);
  }, [payMethod, usablePayMethods]);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/orders");
  }

  async function refreshAfterAction(message: string) {
    setNotice(message);
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["order", orderId] }),
      queryClient.invalidateQueries({ queryKey: ["order", orderId, "logistics"] }),
      queryClient.invalidateQueries({ queryKey: ["orders"] }),
      queryClient.invalidateQueries({ queryKey: ["refunds", orderId] }),
      queryClient.invalidateQueries({ queryKey: ["refund-request"] }),
      queryClient.invalidateQueries({ queryKey: ["refund-requests"] }),
      queryClient.invalidateQueries({ queryKey: ["mall", "home"] }),
    ]);
  }

  async function runOrderAction(kind: "pay" | "cancel" | "receive") {
    if (!order || acting) return;
    if (kind === "pay" && !payMethod) {
      setError("请选择支付方式");
      return;
    }
    setActing(kind);
    setError("");
    setNotice("");
    try {
      if (kind === "pay") {
        await apiClient.post(`/api/v1/mall/orders/${encodeURIComponent(order.id)}/pay`, { method: payMethod });
        await refreshAfterAction("支付成功");
      } else if (kind === "cancel") {
        setConfirmAction("");
        await apiClient.post(`/api/v1/mall/orders/${encodeURIComponent(order.id)}/cancel`, { reason: "用户取消" });
        await refreshAfterAction("订单已取消，库存与优惠已释放");
      } else {
        setConfirmAction("");
        await apiClient.post(`/api/v1/mall/orders/${encodeURIComponent(order.id)}/confirm`, {});
        await refreshAfterAction("已确认收货");
      }
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "订单操作失败");
    } finally {
      setActing("");
    }
  }

  function startRefund(item: MallOrderItem) {
    setError("");
    setNotice("");
    if (refundItemId === item.id) {
      setRefundItemId("");
      return;
    }
    setRefundItemId(item.id);
    setRefundType("refund_only");
    setRefundQuantity(1);
    setRefundAmount(formatMoney(item.subtotal));
    setRefundReason("");
    setRefundImages([]);
  }

  async function uploadRefundImage() {
    if (refundUploading || acting || refundImages.length >= 9) return;
    setError("");
    setNotice("");
    setRefundUploading(true);
    try {
      const asset = await pickChatImage("library");
      if (!asset) return;
      const uploaded = await apiClient.postForm<{ url: string }>(
        "/api/v1/mall/review-images/upload",
        await buildUploadForm(asset),
        { timeoutMs: 120_000 },
      );
      if (!uploaded.url) throw new Error("图片上传未返回地址");
      setRefundImages((current) => [...current, uploaded.url].slice(0, 9));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "凭证图片上传失败");
    } finally {
      setRefundUploading(false);
    }
  }

  async function submitRefund() {
    if (!orderId || !refundItem || acting) return;
    const amount = Number(refundAmount);
    if (!Number.isFinite(amount) || amount <= 0) {
      setError("请输入有效的退款金额");
      return;
    }
    if (amount > Number(refundItem.subtotal) + 0.001) {
      setError(`退款金额不能超过 ¥${formatMoney(refundItem.subtotal)}`);
      return;
    }
    if (!refundReason.trim()) {
      setError("请填写售后原因");
      return;
    }
    if (refundQuantity < 1 || refundQuantity > refundItem.quantity) {
      setError(`退货数量需在 1 到 ${refundItem.quantity} 之间`);
      return;
    }
    setActing("refund");
    setError("");
    setNotice("");
    try {
      const created = await apiClient.post<RefundRequest>(
        `/api/v1/mall/orders/${encodeURIComponent(orderId)}/refund-requests`,
        {
          order_item_id: refundItem.id,
          type: refundType,
          amount,
          reason: refundReason.trim(),
          quantity: refundQuantity,
          evidence_images: refundImages,
        },
      );
      setRefundItemId("");
      setRefundReason("");
      setRefundImages([]);
      await refreshAfterAction(created.status === "applied" ? "售后申请已提交，等待商家审核" : "售后申请已提交");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "售后申请失败");
    } finally {
      setActing("");
    }
  }

  async function mutateRefund(requestId: string, action: "cancel" | "reapply", successText: string) {
    if (acting) return;
    setActing(`${action}:${requestId}`);
    setError("");
    setNotice("");
    try {
      await apiClient.post(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}/${action}`, {});
      await refreshAfterAction(successText);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "售后操作失败");
    } finally {
      setActing("");
    }
  }

  async function submitReturnLogistics(requestId: string) {
    if (acting) return;
    if (!returnTrackingNo.trim()) {
      setError("请填写退货物流单号");
      return;
    }
    setActing(`return:${requestId}`);
    setError("");
    setNotice("");
    try {
      await apiClient.post(`/api/v1/mall/refund-requests/${encodeURIComponent(requestId)}/return-logistics`, {
        company_code: returnCompanyCode.trim().toUpperCase() || "SF",
        tracking_no: returnTrackingNo.trim(),
      });
      setReturnRequestId("");
      setReturnTrackingNo("");
      await refreshAfterAction("退货物流已提交，等待商家确认收货");
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "提交退货物流失败");
    } finally {
      setActing("");
    }
  }

  if (orderQuery.isPending) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="订单详情" onBack={back} />
        <LoadingView message="正在加载订单…" />
      </SafeAreaView>
    );
  }

  if (!order) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="订单详情" onBack={back} />
        <View style={styles.content}>
          <ErrorBanner
            message={orderQuery.error instanceof Error ? orderQuery.error.message : "订单不存在"}
            onRetry={() => void orderQuery.refetch()}
          />
        </View>
      </SafeAreaView>
    );
  }

  const logistics = logisticsQuery.data;
  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader title="订单详情" subtitle={order.order_no} onBack={back} />
      {(error || notice) ? (
        <View style={styles.bannerArea}>
          {error ? <ErrorBanner message={error} /> : null}
          {notice ? <SuccessBanner message={notice} /> : null}
        </View>
      ) : null}
      <ScrollView
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
        refreshControl={
          <RefreshControl
            refreshing={orderQuery.isRefetching}
            onRefresh={() => {
              void orderQuery.refetch();
              void refundsQuery.refetch();
              void logisticsQuery.refetch();
            }}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        <View style={styles.statusCard}>
          <Badge label={order.status_label || statusLabel(order.status)} tone={tone(order.status)} />
          <Text style={styles.statusHint}>
            {order.status === "created"
              ? "订单等待支付"
              : order.status === "paid"
                ? order.delivery_type === "selffetch"
                  ? "已支付，等待到店自提"
                  : "已支付，等待发货"
                : order.status === "shipped"
                  ? "商品已发出"
                  : order.status === "completed"
                    ? "订单已完成"
                    : statusLabel(order.status)}
          </Text>
        </View>

        {order.status === "created" ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>继续支付</Text>
            {usablePayMethods.map((method) => (
              <Pressable
                key={method.code}
                accessibilityRole="button"
                accessibilityLabel={`支付方式 ${method.name}`}
                accessibilityState={{ selected: payMethod === method.code }}
                onPress={() => setPayMethod(method.code)}
                style={[styles.payRow, payMethod === method.code && styles.payRowActive]}
              >
                <View style={styles.radioOuter}>{payMethod === method.code ? <View style={styles.radioInner} /> : null}</View>
                <View style={styles.flex}>
                  <Text style={styles.payName}>{method.name}</Text>
                  {method.description ? <Text style={styles.muted}>{method.description}</Text> : null}
                </View>
              </Pressable>
            ))}
            {!usablePayMethods.length ? <Text style={styles.muted}>当前没有可用的原生支付方式。</Text> : null}
            {hasExternalPayMethods ? <Text style={styles.paymentHint}>微信支付 / 支付宝需接入原生 SDK；当前只允许原生可用渠道。</Text> : null}
            <AppButton
              title="确认支付"
              loading={acting === "pay"}
              disabled={!payMethod || !!acting}
              onPress={() => void runOrderAction("pay")}
            />
          </View>
        ) : null}

        {order.status === "created" ? (
          <View style={styles.actionRow}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="取消订单"
              disabled={!!acting}
              onPress={() => setConfirmAction("cancel")}
              style={styles.secondaryAction}
            >
              <Text style={styles.dangerText}>取消订单</Text>
            </Pressable>
          </View>
        ) : null}

        {order.status === "shipped" ? (
          <View style={styles.actionRow}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="确认收货"
              disabled={!!acting}
              onPress={() => setConfirmAction("receive")}
              style={styles.primaryAction}
            >
              <Text style={styles.primaryActionText}>确认收货</Text>
            </Pressable>
          </View>
        ) : null}

        {confirmAction ? (
          <View style={styles.confirmBar}>
            <Text style={styles.confirmText}>
              {confirmAction === "cancel" ? "确认取消该订单？库存与优惠将释放。" : "确认已经收到商品？确认后订单将完成。"}
            </Text>
            <View style={styles.confirmActions}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={confirmAction === "cancel" ? "确认取消订单" : "确认收货"}
                disabled={!!acting}
                onPress={() => void runOrderAction(confirmAction)}
                style={styles.confirmDanger}
              >
                <Text style={styles.confirmDangerText}>{confirmAction === "cancel" ? "确认取消" : "确认收货"}</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="放弃操作"
                disabled={!!acting}
                onPress={() => setConfirmAction("")}
                style={styles.confirmCancel}
              >
                <Text style={styles.confirmCancelText}>再想想</Text>
              </Pressable>
            </View>
          </View>
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>商品明细</Text>
          {(order.items ?? []).map((item) => {
            const imageSource = productImageSource(item.image_url);
            return (
              <View key={item.id} style={styles.itemBlock}>
                <View style={styles.item}>
                  {imageSource ? (
                    <Image source={imageSource} style={styles.itemImage} />
                  ) : (
                    <View style={[styles.itemImage, styles.itemPlaceholder]}><Text style={styles.itemPlaceholderText}>商</Text></View>
                  )}
                  <View style={styles.itemMain}>
                    <Text style={styles.itemTitle} numberOfLines={2}>{item.title}</Text>
                    <Text style={styles.itemSpec} numberOfLines={1}>{item.sku_title || "默认规格"}</Text>
                    <View style={styles.itemPriceRow}>
                      <Text style={styles.itemPrice}>¥{formatMoney(item.price)}</Text>
                      <Text style={styles.itemQty}>× {item.quantity}</Text>
                    </View>
                  </View>
                </View>
                {canRefund ? (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`申请售后 ${item.title}`}
                    disabled={!!acting}
                    onPress={() => startRefund(item)}
                    style={styles.refundButton}
                  >
                    <Text style={styles.refundButtonText}>{refundItemId === item.id ? "收起售后" : "申请售后"}</Text>
                  </Pressable>
                ) : null}
                {order.status === "completed" ? (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`评价商品 ${item.title}`}
                    disabled={!!acting}
                    onPress={() =>
                      router.push({
                        pathname: "/reviews/new",
                        params: { orderId, itemId: item.id },
                      })
                    }
                    style={styles.refundButton}
                  >
                    <Text style={styles.refundButtonText}>评价商品</Text>
                  </Pressable>
                ) : null}
              </View>
            );
          })}
        </View>

        {refundItem ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>申请售后</Text>
            <Text style={styles.muted}>商品：{refundItem.title} · 可退金额不超过 ¥{formatMoney(refundItem.subtotal)}</Text>
            <View style={styles.chipRow}>
              {[
                { value: "refund_only", label: "仅退款" },
                { value: "return_refund", label: "退货退款" },
              ].map((option) => (
                <Pressable
                  key={option.value}
                  accessibilityRole="button"
                  accessibilityLabel={option.label}
                  accessibilityState={{ selected: refundType === option.value }}
                  onPress={() => setRefundType(option.value)}
                  style={[styles.chip, refundType === option.value && styles.chipActive]}
                >
                  <Text style={[styles.chipText, refundType === option.value && styles.chipTextActive]}>{option.label}</Text>
                </Pressable>
              ))}
            </View>
            <View style={styles.quantityRow}>
              <Text style={styles.fieldLabel}>退货数量</Text>
              <QuantityStepper
                value={refundQuantity}
                min={1}
                max={refundItem.quantity}
                disabled={!!acting}
                onChange={setRefundQuantity}
              />
            </View>
            <TextField
              keyboardType="decimal-pad"
              label="退款金额"
              onChangeText={setRefundAmount}
              placeholder="请输入退款金额"
              value={refundAmount}
            />
            <TextField
              label="售后原因"
              multiline
              onChangeText={setRefundReason}
              placeholder="请描述问题和期望的处理方式"
              value={refundReason}
            />
            <Text style={styles.fieldLabel}>凭证图片（选填，最多 9 张）</Text>
            {refundImages.length ? (
              <View style={styles.evidenceRow}>
                {refundImages.map((url, index) => {
                  const source = productImageSource(url);
                  return (
                    <View key={`${url}-${index}`} style={styles.evidenceItem}>
                      {source ? <Image source={source} style={styles.evidenceThumb} /> : null}
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`移除凭证图片 ${index + 1}`}
                        disabled={!!acting || refundUploading}
                        onPress={() => setRefundImages((current) => current.filter((_, itemIndex) => itemIndex !== index))}
                        style={styles.evidenceRemove}
                      >
                        <Text style={styles.evidenceRemoveText}>×</Text>
                      </Pressable>
                    </View>
                  );
                })}
              </View>
            ) : null}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="上传凭证图片"
              disabled={refundUploading || !!acting || refundImages.length >= 9}
              onPress={() => void uploadRefundImage()}
              style={styles.evidenceButton}
            >
              <Text style={styles.evidenceButtonText}>
                {refundUploading ? "上传中…" : refundImages.length >= 9 ? "已上传 9 张" : "＋ 上传凭证图片"}
              </Text>
            </Pressable>
            <AppButton
              title={refundType === "return_refund" ? "提交退货退款申请" : "提交仅退款申请"}
              loading={acting === "refund"}
              disabled={!!acting}
              onPress={() => void submitRefund()}
            />
          </View>
        ) : null}

        {logistics && logistics.trail?.length ? (
          <View style={styles.card}>
            <View style={styles.sectionRow}>
              <Text style={styles.sectionTitle}>物流轨迹</Text>
              <Badge label={logistics.status_label || "运输中"} tone="primary" />
            </View>
            <Text style={styles.muted}>{logistics.company_name} {logistics.logistics_no}</Text>
            {[...logistics.trail].reverse().map((node, index) => (
              <View key={`${node.status}-${index}`} style={styles.trailRow}>
                <View style={[styles.trailDot, node.reached && styles.trailDotReached]} />
                <View style={styles.flex}>
                  <Text style={[styles.trailTitle, !node.reached && styles.muted]}>{node.status_label}</Text>
                  <Text style={styles.muted}>{node.text}</Text>
                </View>
              </View>
            ))}
          </View>
        ) : null}

        {order.delivery_type === "selffetch" ? (
          <View style={styles.card}>
            <View style={styles.sectionRow}>
              <Text style={styles.sectionTitle}>自提信息</Text>
              {pickupQuery.data ? (
                <Badge
                  label={
                    pickupQuery.data.verified
                      ? "已核销"
                      : pickupQuery.data.expired
                        ? "已过期"
                        : pickupQuery.data.verification_code
                          ? "待核销"
                          : "暂不可用"
                  }
                  tone={pickupQuery.data.verified ? "success" : pickupQuery.data.verification_code ? "warning" : "default"}
                />
              ) : null}
            </View>
            {pickupQuery.isPending ? (
              <Text style={styles.muted}>正在加载自提码…</Text>
            ) : pickupQuery.isError ? (
              <ErrorBanner
                message={pickupQuery.error instanceof Error ? pickupQuery.error.message : "自提码加载失败"}
                onRetry={() => void pickupQuery.refetch()}
              />
            ) : pickupQuery.data ? (
              <>
                {pickupQuery.data.shop ? (
                  <>
                    <Text style={styles.addressName}>{pickupQuery.data.shop.name}</Text>
                    <Text style={styles.address}>{pickupQuery.data.shop.address || "地址待补充"}</Text>
                    <Text style={styles.muted}>
                      {pickupQuery.data.shop.business_hours ? `营业时间 ${pickupQuery.data.shop.business_hours}` : ""}
                      {pickupQuery.data.shop.phone ? ` · 电话 ${pickupQuery.data.shop.phone}` : ""}
                    </Text>
                  </>
                ) : null}
                {pickupQuery.data.verification_code ? (
                  <>
                    <Text style={styles.muted}>请向门店出示自提码，由门店核对后核销：</Text>
                    <Text style={styles.pickupCode} selectable>{pickupQuery.data.verification_code}</Text>
                  </>
                ) : pickupQuery.data.verified ? (
                  <Text style={styles.muted}>门店已核销该自提码。</Text>
                ) : pickupQuery.data.expired ? (
                  <Text style={styles.dangerText}>自提码已过期，请联系门店或客服处理。</Text>
                ) : (
                  <Text style={styles.muted}>订单支付完成后才可使用自提码；已取消或已退款订单不可自提。</Text>
                )}
              </>
            ) : null}
          </View>
        ) : null}

        {refunds.length ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>售后记录</Text>
            {refunds.map((request) => (
              <View key={request.id} style={styles.refundRecord}>
                <View style={styles.refundTop}>
                  <Text style={styles.refundTitle}>{refundTypeLabel(request.type)} · ¥{formatMoney(request.amount)}</Text>
                  <Badge label={REFUND_STATUS_LABELS[request.status] ?? statusLabel(request.status)} tone={refundTone(request.status)} />
                </View>
                <Text style={styles.muted}>{request.refund_no} · {request.reason}</Text>
                {request.operator_note ? <Text style={styles.muted}>商家备注：{request.operator_note}</Text> : null}
                {request.return_tracking_no ? (
                  <Text style={styles.muted}>退货物流：{request.return_company_code || "—"} / {request.return_tracking_no}</Text>
                ) : null}
                {request.status === "applied" ? (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`撤销售后申请 ${request.refund_no}`}
                    disabled={!!acting}
                    onPress={() => void mutateRefund(request.id, "cancel", "售后申请已撤销")}
                    style={styles.smallAction}
                  >
                    <Text style={styles.dangerText}>撤销申请</Text>
                  </Pressable>
                ) : null}
                {["rejected", "cancelled", "receipt_rejected"].includes(request.status) ? (
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`再次申请售后 ${request.refund_no}`}
                    disabled={!!acting}
                    onPress={() => void mutateRefund(request.id, "reapply", "已再次提交售后申请")}
                    style={styles.smallAction}
                  >
                    <Text style={styles.linkText}>再次申请</Text>
                  </Pressable>
                ) : null}
                {request.status === "approved" && request.type === "return_refund" ? (
                  returnRequestId === request.id ? (
                    <View style={styles.returnForm}>
                      <TextField
                        label="快递公司编码"
                        onChangeText={setReturnCompanyCode}
                        placeholder="如 SF"
                        value={returnCompanyCode}
                      />
                      <TextField
                        label="退货物流单号"
                        onChangeText={setReturnTrackingNo}
                        placeholder="请输入退货物流单号"
                        value={returnTrackingNo}
                      />
                      <View style={styles.formActions}>
                        <View style={styles.flex}>
                          <AppButton
                            title="提交退货物流"
                            loading={acting === `return:${request.id}`}
                            disabled={!!acting}
                            onPress={() => void submitReturnLogistics(request.id)}
                          />
                        </View>
                        <View style={styles.flex}>
                          <AppButton title="取消" variant="secondary" onPress={() => setReturnRequestId("")} />
                        </View>
                      </View>
                    </View>
                  ) : (
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`填写退货物流 ${request.refund_no}`}
                      disabled={!!acting}
                      onPress={() => {
                        setReturnRequestId(request.id);
                        setReturnCompanyCode("SF");
                        setReturnTrackingNo("");
                      }}
                      style={styles.smallAction}
                    >
                      <Text style={styles.linkText}>填写退货物流</Text>
                    </Pressable>
                  )
                ) : null}
              </View>
            ))}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="查看全部售后记录"
              disabled={!!acting}
              onPress={() =>
                router.push({
                  pathname: "/after-sales",
                  params: { order_id: orderId },
                })
              }
              style={styles.smallAction}
            >
              <Text style={styles.linkText}>查看全部售后 ›</Text>
            </Pressable>
          </View>
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>费用</Text>
          <InfoRow label="商品总额" value={`¥${formatMoney(order.total_amount)}`} />
          <InfoRow label="运费" value={`¥${formatMoney(order.shipping_fee ?? 0)}`} />
          {order.discount_amount ? <InfoRow label="优惠合计" value={`- ¥${formatMoney(order.discount_amount)}`} /> : null}
          {order.refunded_amount ? <InfoRow label="已退款" value={`¥${formatMoney(order.refunded_amount)}`} /> : null}
          <View style={styles.totalRow}>
            <Text style={styles.totalLabel}>实付金额</Text>
            <Text style={styles.totalValue}>¥{formatMoney(order.pay_amount)}</Text>
          </View>
        </View>

        {order.receiver_name || order.receiver_address ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>收货信息</Text>
            <Text style={styles.addressName}>{order.receiver_name ?? "未填写"} {order.receiver_phone ?? ""}</Text>
            <Text style={styles.address}>{order.receiver_address ?? "未填写收货地址"}</Text>
          </View>
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>订单信息</Text>
          <InfoRow label="订单号" value={order.order_no} />
          <InfoRow label="下单时间" value={formatDateTime(order.created_at)} />
          {order.paid_at ? <InfoRow label="支付时间" value={formatDateTime(order.paid_at)} /> : null}
          {order.shipped_at ? <InfoRow label="发货时间" value={formatDateTime(order.shipped_at)} /> : null}
          {order.pay_method ? <InfoRow label="支付方式" value={PAY_METHOD_LABELS[order.pay_method] ?? order.pay_method} /> : null}
          {order.logistics_no ? <InfoRow label="物流单号" value={order.logistics_no} /> : null}
          {order.remark ? <InfoRow label="买家备注" value={order.remark} /> : null}
        </View>

        {order.logs?.length ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>订单动态</Text>
            {order.logs.slice().reverse().slice(0, 8).map((log, index) => (
              <View key={log.id} style={[styles.logRow, index > 0 && styles.logBorder]}>
                <Text style={styles.logContent}>{log.content}</Text>
                <Text style={styles.logTime}>{formatDateTime(log.created_at)}</Text>
              </View>
            ))}
          </View>
        ) : null}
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

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  flex: {
    flex: 1,
  },
  bannerArea: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    gap: spacing.sm,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  statusCard: {
    borderRadius: radii.lg,
    backgroundColor: colors.primarySoft,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#D6E4FF",
    padding: spacing.lg,
    gap: spacing.sm,
  },
  statusHint: {
    color: colors.text,
    fontSize: 16,
    fontWeight: "700",
  },
  card: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  sectionTitle: {
    color: colors.text,
    fontSize: 16,
    fontWeight: "700",
  },
  sectionRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  muted: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  linkText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  dangerText: {
    color: colors.danger,
    fontSize: 13,
    fontWeight: "700",
  },
  actionRow: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  secondaryAction: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  primaryAction: {
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colors.primary,
  },
  primaryActionText: {
    color: colors.white,
    fontSize: 14,
    fontWeight: "700",
  },
  confirmBar: {
    padding: spacing.lg,
    borderRadius: radii.md,
    backgroundColor: "#FFFAEB",
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: "#FEDF89",
    gap: spacing.md,
  },
  confirmText: {
    color: "#B54708",
    fontSize: 13,
    lineHeight: 20,
  },
  confirmActions: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  confirmDanger: {
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    borderRadius: radii.sm,
    backgroundColor: colors.danger,
  },
  confirmDangerText: {
    color: colors.white,
    fontSize: 13,
    fontWeight: "700",
  },
  confirmCancel: {
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.sm,
    borderRadius: radii.sm,
    backgroundColor: colors.surface,
  },
  confirmCancelText: {
    color: colors.muted,
    fontSize: 13,
    fontWeight: "700",
  },
  payRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  payRowActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  radioOuter: {
    width: 20,
    height: 20,
    borderRadius: 10,
    borderWidth: 1.5,
    borderColor: "#98A2B3",
    alignItems: "center",
    justifyContent: "center",
  },
  radioInner: {
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: colors.primary,
  },
  payName: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  paymentHint: {
    color: colors.muted,
    fontSize: 11,
    lineHeight: 17,
  },
  itemBlock: {
    gap: spacing.sm,
    paddingBottom: spacing.md,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  item: {
    flexDirection: "row",
    gap: spacing.md,
  },
  itemImage: {
    width: 58,
    height: 58,
    borderRadius: radii.sm,
    backgroundColor: colors.subtle,
  },
  itemPlaceholder: {
    alignItems: "center",
    justifyContent: "center",
  },
  itemPlaceholderText: {
    color: colors.muted,
    fontSize: 18,
  },
  itemMain: {
    flex: 1,
    gap: 4,
  },
  itemTitle: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
    lineHeight: 20,
  },
  itemSpec: {
    color: colors.muted,
    fontSize: 12,
  },
  itemPriceRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    marginTop: 2,
  },
  itemPrice: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "700",
  },
  itemQty: {
    color: colors.muted,
    fontSize: 12,
  },
  refundButton: {
    alignSelf: "flex-start",
    paddingVertical: 4,
  },
  refundButtonText: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "700",
  },
  chipRow: {
    flexDirection: "row",
    gap: spacing.sm,
  },
  chip: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.pill,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  chipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  chipText: {
    color: colors.muted,
    fontSize: 13,
    fontWeight: "600",
  },
  chipTextActive: {
    color: colors.primary,
  },
  quantityRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  fieldLabel: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  evidenceRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  evidenceItem: {
    width: 72,
    height: 72,
    borderRadius: radii.sm,
    overflow: "hidden",
    backgroundColor: colors.subtle,
  },
  evidenceThumb: {
    width: "100%",
    height: "100%",
  },
  evidenceRemove: {
    position: "absolute",
    top: 2,
    right: 2,
    width: 22,
    height: 22,
    borderRadius: 11,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "rgba(0,0,0,0.55)",
  },
  evidenceRemoveText: {
    color: colors.white,
    fontSize: 15,
    fontWeight: "800",
    lineHeight: 18,
  },
  evidenceButton: {
    minHeight: 40,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: radii.md,
    borderWidth: 1,
    borderStyle: "dashed",
    borderColor: colors.primary,
    backgroundColor: colors.surface,
  },
  evidenceButtonText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  pickupCode: {
    color: colors.primary,
    fontSize: 28,
    fontWeight: "800",
    letterSpacing: 4,
    textAlign: "center",
    paddingVertical: spacing.sm,
  },
  trailRow: {
    flexDirection: "row",
    gap: spacing.md,
    paddingVertical: spacing.sm,
  },
  trailDot: {
    width: 9,
    height: 9,
    borderRadius: 5,
    backgroundColor: colors.border,
    marginTop: 5,
  },
  trailDotReached: {
    backgroundColor: colors.primary,
  },
  trailTitle: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "700",
  },
  refundRecord: {
    gap: spacing.sm,
    paddingBottom: spacing.md,
    borderBottomWidth: StyleSheet.hairlineWidth,
    borderBottomColor: colors.border,
  },
  refundTop: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  refundTitle: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
    flex: 1,
  },
  smallAction: {
    alignSelf: "flex-start",
    paddingVertical: 4,
  },
  returnForm: {
    gap: spacing.md,
    paddingTop: spacing.sm,
  },
  formActions: {
    flexDirection: "row",
    gap: spacing.md,
  },
  infoRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: spacing.lg,
  },
  infoLabel: {
    color: colors.muted,
    fontSize: 13,
  },
  infoValue: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
    flex: 1,
    textAlign: "right",
  },
  totalRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingTop: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  totalLabel: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
  },
  totalValue: {
    color: colors.primary,
    fontSize: 22,
    fontWeight: "800",
  },
  addressName: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  address: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 21,
  },
  logRow: {
    paddingVertical: spacing.sm,
    gap: 4,
  },
  logBorder: {
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  logContent: {
    color: colors.text,
    fontSize: 13,
    lineHeight: 20,
  },
  logTime: {
    color: colors.muted,
    fontSize: 11,
  },
});
