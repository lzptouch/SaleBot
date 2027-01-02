import { Button, Image, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useCallback, useState } from "react";

import {
  cancelRefundRequest,
  getRefundRequest,
  reapplyRefundRequest,
  submitReturnLogistics,
} from "@/shared/api";
import type { RefundDetail } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import {
  afterSaleStatusLabel,
  afterSaleTypeLabel,
  canReapplyAfterSale,
  needsReturnLogistics,
} from "@/shared/aftersale";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

const ACTION_LABELS: Record<string, string> = {
  applied: "提交售后申请",
  approved: "商家批准申请",
  rejected: "商家拒绝申请",
  cancelled: "撤销售后申请",
  return_logistics: "填写退货物流",
  received: "商家确认收货",
  refunded: "退款成功",
  refund_failed: "退款失败",
  refund_processing: "等待渠道退款结果",
};

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function AfterSaleDetailPage() {
  const router = useRouter();
  const requestId = decode(router.params.id);
  const [request, setRequest] = useState<RefundDetail | null>(null);
  const [companyCode, setCompanyCode] = useState("SF");
  const [trackingNo, setTrackingNo] = useState("");
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!requestId) {
      setError("缺少售后单号");
      setLoading(false);
      return;
    }
    try {
      const detail = await getRefundRequest(requestId);
      setRequest(detail);
      setCompanyCode(detail.return_company_code || "SF");
      setTrackingNo(detail.return_tracking_no || "");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "售后详情加载失败");
    } finally {
      setLoading(false);
    }
  }, [requestId]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const act = async (key: string, action: () => Promise<unknown>, success: string) => {
    if (busy) return;
    setBusy(key);
    setError("");
    try {
      await action();
      void Taro.showToast({ title: success, icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败，请稍后重试");
    } finally {
      setBusy("");
    }
  };

  const cancel = async () => {
    if (!request) return;
    const result = await Taro.showModal({ title: "撤销售后", content: "确认撤回当前售后申请吗？", confirmText: "撤回" });
    if (!result.confirm) return;
    await act("cancel", () => cancelRefundRequest(request.id), "已撤回");
  };

  const reapply = async () => {
    if (!request) return;
    const result = await Taro.showModal({ title: "重新申请", content: "将按原商品与金额重新提交售后申请，确认继续吗？", confirmText: "重新申请" });
    if (!result.confirm) return;
    await act("reapply", () => reapplyRefundRequest(request.id), "已重新提交");
  };

  const submitLogistics = async () => {
    if (!request) return;
    if (!trackingNo.trim()) {
      setError("请填写退货物流单号");
      return;
    }
    await act(
      "logistics",
      () => submitReturnLogistics(request.id, { company_code: companyCode.trim().toUpperCase(), tracking_no: trackingNo.trim() }),
      "退货物流已提交",
    );
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载售后进度…</Text></View>;
  if (!request) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "售后单不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">AFTER-SALES</Text>
      <Text className="shop-title">{afterSaleStatusLabel(request.status)}</Text>
      <Text className="commerce-subtitle">售后单号 {request.refund_no}</Text>

      <View className="row-card card">
        <View className="summary-line"><Text>售后类型</Text><Text>{afterSaleTypeLabel(request.type)}</Text></View>
        <View className="summary-line"><Text>退款金额</Text><Text>{formatPrice(request.amount)}</Text></View>
        <View className="summary-line" style={{ alignItems: "flex-start" }}><Text>申请原因</Text><Text style={{ maxWidth: "420px", textAlign: "right" }}>{request.reason}</Text></View>
        {request.operator_note ? <View className="summary-line" style={{ alignItems: "flex-start" }}><Text>商家备注</Text><Text style={{ maxWidth: "420px", textAlign: "right" }}>{request.operator_note}</Text></View> : null}
        {request.return_tracking_no ? <View className="summary-line"><Text>退货物流</Text><Text>{request.return_company_code || "—"} / {request.return_tracking_no}</Text></View> : null}
      </View>

      {request.evidence_images?.length ? (
        <View className="row-card card">
          <Text className="section-caption" style={{ marginTop: 0 }}>凭证图片</Text>
          <View className="spec-list">
            {request.evidence_images.map((url, index) => (
              <Image key={`${url}-${index}`} src={resolveAssetUrl(url)} mode="aspectFill" style={{ width: "180px", height: "180px", borderRadius: "18px" }} />
            ))}
          </View>
        </View>
      ) : null}

      {(request.refund_orders || []).length ? (
        <View className="row-card card">
          <Text className="section-caption" style={{ marginTop: 0 }}>退款流水</Text>
          {(request.refund_orders || []).map((refund) => (
            <View key={refund.id} className="summary-line">
              <Text>{refund.channel || "退款"}</Text>
              <Text>{formatPrice(refund.amount || 0)} · {refund.status}</Text>
            </View>
          ))}
        </View>
      ) : null}

      {needsReturnLogistics(request.type, request.status) ? (
        <>
          <Text className="section-caption">{request.return_tracking_no ? "修改退货物流" : "填写退货物流"}</Text>
          <View className="card row-card" style={{ marginTop: 0 }}>
            <Text className="field-label">快递公司编码</Text>
            <Input className="field-input" value={companyCode} placeholder="如 SF" onInput={(event) => setCompanyCode(event.detail.value)} />
            <Text className="field-label" style={{ marginTop: "16px" }}>退货物流单号</Text>
            <Input className="field-input" value={trackingNo} placeholder="请输入退货物流单号" onInput={(event) => setTrackingNo(event.detail.value)} />
            <Button className="primary-button" style={{ marginTop: "22px" }} loading={busy === "logistics"} disabled={Boolean(busy)} onClick={() => void submitLogistics()}>
              {request.return_tracking_no ? "更新退货物流" : "提交退货物流"}
            </Button>
          </View>
        </>
      ) : null}

      {(request.logs || []).length ? (
        <View className="row-card card">
          <Text className="section-caption" style={{ marginTop: 0 }}>处理进度</Text>
          {(request.logs || []).map((log) => (
            <View key={log.id} className="summary-line" style={{ alignItems: "flex-start" }}>
              <Text>{ACTION_LABELS[log.action] || log.action}</Text>
              <Text style={{ maxWidth: "380px", textAlign: "right", color: "#64748b", fontSize: "22px" }}>{log.note || ""}</Text>
            </View>
          ))}
        </View>
      ) : null}

      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <View className="profile-actions">
        {request.status === "applied" ? (
          <Button className="ghost-button" loading={busy === "cancel"} disabled={Boolean(busy)} onClick={() => void cancel()}>撤销售后申请</Button>
        ) : null}
        {canReapplyAfterSale(request.status) ? (
          <Button className="primary-button" loading={busy === "reapply"} disabled={Boolean(busy)} onClick={() => void reapply()}>重新申请</Button>
        ) : null}
        <Button className="ghost-button" onClick={() => void Taro.redirectTo({ url: `/pages/order/index?id=${encodeURIComponent(request.order_id)}` })}>查看订单</Button>
        <Button className="ghost-button" onClick={() => void Taro.redirectTo({ url: "/pages/after-sales/index" })}>售后列表</Button>
      </View>
      <Text className="profile-footer">退款结果以原支付渠道实际处理为准；如长时间处理中请联系客服。</Text>
    </View>
  );
}
