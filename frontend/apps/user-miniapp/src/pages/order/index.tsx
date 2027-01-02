import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { cancelOrder, confirmOrder, getOrder, getOrderLogistics, getSelffetchOrderCode } from "@/shared/api";
import type { LogisticsInfo, MallOrder } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { payOrderWithWechat } from "@/shared/payment";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function OrderDetailPage() {
  const router = useRouter();
  const orderId = decode(router.params.id);
  const [order, setOrder] = useState<MallOrder | null>(null);
  const [pickupCode, setPickupCode] = useState<{
    verification_code?: string;
    verification_status: string;
    verified: boolean;
    expired: boolean;
    shop?: { name: string; address: string } | null;
  } | null>(null);
  const [logistics, setLogistics] = useState<LogisticsInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    if (!orderId) {
      setError("缺少订单编号");
      setLoading(false);
      return;
    }
    try {
      const detail = await getOrder(orderId);
      setOrder(detail);
      if (detail.delivery_type === "selffetch") {
        try {
          setPickupCode(await getSelffetchOrderCode(orderId));
        } catch {
          setPickupCode(null);
        }
      } else {
        setPickupCode(null);
      }
      if (detail.logistics_no && ["shipped", "completed"].includes(detail.status)) {
        try {
          setLogistics(await getOrderLogistics(orderId));
        } catch {
          setLogistics(null);
        }
      } else {
        setLogistics(null);
      }
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "订单加载失败");
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const pay = async () => {
    if (!order || busy) return;
    setBusy("pay");
    setError("");
    try {
      const result = await payOrderWithWechat(order.id);
      if (!result.paid) {
        void Taro.showToast({ title: result.cancelled ? "已取消支付" : "支付结果确认中，请稍后刷新", icon: "none" });
      }
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "支付失败，请稍后重试");
      await load();
    } finally {
      setBusy("");
    }
  };

  const cancel = async () => {
    if (!order || busy) return;
    const result = await Taro.showModal({ title: "取消订单", content: "确认取消该未支付订单吗？", confirmText: "取消订单" });
    if (!result.confirm) return;
    setBusy("cancel");
    try {
      await cancelOrder(order.id);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "取消订单失败");
    } finally {
      setBusy("");
    }
  };

  const confirm = async () => {
    if (!order || busy) return;
    const result = await Taro.showModal({ title: "确认收货", content: "确认已经收到全部商品吗？", confirmText: "确认收货" });
    if (!result.confirm) return;
    setBusy("confirm");
    try {
      await confirmOrder(order.id);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "确认收货失败");
    } finally {
      setBusy("");
    }
  };

  if (loading) {
    return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载订单…</Text></View>;
  }
  if (!order) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "订单不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.redirectTo({ url: "/pages/orders/index" })}>我的订单</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page">
      <Text className="shop-eyebrow">ORDER</Text>
      <Text className="shop-title">{order.status_label}</Text>
      <Text className="commerce-subtitle">订单号 {order.order_no}</Text>

      <View className="card row-card" style={{ padding: "0" }}>
        {(order.items || []).map((item) => (
          <View key={item.id} className="line-item">
            <View className="line-cover">
              {item.image_url ? <Image className="line-cover-image" src={resolveAssetUrl(item.image_url)} mode="aspectFill" /> : <Text>暂无图</Text>}
            </View>
            <View className="line-main">
              <Text className="line-title">{item.title}</Text>
              <Text className="line-spec">{item.sku_title || "标准规格"} × {item.quantity}</Text>
              <View className="line-bottom"><Text className="line-price">{formatPrice(item.subtotal)}</Text></View>
              {order.status === "completed" ? (
                <Text className="inline-link" style={{ marginTop: "10px" }} onClick={() => void Taro.navigateTo({ url: `/pages/reviews/new/index?order_id=${encodeURIComponent(order.id)}&item_id=${encodeURIComponent(item.id)}` })}>
                  评价商品
                </Text>
              ) : null}
            </View>
          </View>
        ))}
      </View>

      <View className="row-card card">
        <View className="summary-line"><Text>订单金额</Text><Text>{formatPrice(order.total_amount)}</Text></View>
        <View className="summary-line is-total"><Text>实付金额</Text><Text className="summary-value">{formatPrice(order.pay_amount)}</Text></View>
        {order.receiver_name ? (
          <View className="summary-line" style={{ alignItems: "flex-start" }}>
            <Text>收货信息</Text>
            <View style={{ maxWidth: "420px", textAlign: "right" }}>
              <Text style={{ display: "block", color: "#1e293b", fontWeight: "600" }}>{order.receiver_name} {order.receiver_phone}</Text>
              <Text style={{ display: "block", marginTop: "6px", color: "#1e293b", fontWeight: "600" }}>{order.receiver_address}</Text>
            </View>
          </View>
        ) : null}
      {order.logistics_no ? <View className="summary-line"><Text>物流单号</Text><Text>{order.logistics_no}</Text></View> : null}
      </View>

      {pickupCode ? (
        <View className="row-card card">
          <Text className="profile-section-title" style={{ marginBottom: "14px" }}>自提信息</Text>
          {pickupCode.shop ? <Text className="address-text">{pickupCode.shop.name} · {pickupCode.shop.address}</Text> : null}
          {pickupCode.verified ? (
            <Text className="error-text" style={{ marginTop: "14px" }}>已核销</Text>
          ) : pickupCode.expired ? (
            <Text className="error-text" style={{ marginTop: "14px" }}>自提码已过期</Text>
          ) : (
            <Text className="detail-price" style={{ display: "block", marginTop: "14px", letterSpacing: "8px" }}>{pickupCode.verification_code || "核销码未生成"}</Text>
          )}
          <Text className="address-text">核销状态：{pickupCode.verification_status || "待核销"}</Text>
        </View>
      ) : null}

      {logistics ? (
        <View className="row-card card">
          <Text className="profile-section-title" style={{ marginBottom: "14px" }}>物流轨迹</Text>
          <Text className="address-text">{logistics.company_name} · {logistics.logistics_no} · {logistics.status_label}</Text>
          {(logistics.trail || []).map((trace, index) => (
            <View key={`${trace.status}-${index}`} className="summary-line" style={{ alignItems: "flex-start" }}>
              <Text style={{ color: trace.reached ? "#1d4ed8" : "#94a3b8", fontSize: "22px" }}>{trace.status_label || trace.status}</Text>
              <Text style={{ maxWidth: "430px", textAlign: "right", color: "#475569", fontSize: "22px" }}>{trace.text}</Text>
            </View>
          ))}
        </View>
      ) : null}

      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <View className="profile-actions">
        {order.status === "created" ? (
          <>
            <Button className="primary-button" loading={busy === "pay"} disabled={Boolean(busy)} onClick={() => void pay()}>继续支付</Button>
            <Button className="ghost-button" loading={busy === "cancel"} disabled={Boolean(busy)} onClick={() => void cancel()}>取消订单</Button>
          </>
        ) : null}
        {order.status === "shipped" ? (
          <Button className="primary-button" loading={busy === "confirm"} disabled={Boolean(busy)} onClick={() => void confirm()}>确认收货</Button>
        ) : null}
        {["paid", "shipped", "completed"].includes(order.status) ? (
          <Button className="secondary-button" onClick={() => void Taro.navigateTo({ url: `/pages/after-sales/apply?order_id=${encodeURIComponent(order.id)}` })}>
            申请售后
          </Button>
        ) : null}
        <Button className="ghost-button" onClick={() => void Taro.navigateTo({ url: `/pages/after-sales/index?order_id=${encodeURIComponent(order.id)}` })}>
          售后记录
        </Button>
        <Button className="ghost-button" onClick={() => void Taro.redirectTo({ url: "/pages/orders/index" })}>返回订单列表</Button>
      </View>
      <Text className="profile-footer">物流轨迹与商品评价将在下一阶段接入。</Text>
    </View>
  );
}
