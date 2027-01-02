import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getRefundRequests } from "@/shared/api";
import type { RefundRequest } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { afterSaleStatusLabel, afterSaleTypeLabel } from "@/shared/aftersale";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function AfterSalesPage() {
  const router = useRouter();
  const orderId = decode(router.params.order_id);
  const [items, setItems] = useState<RefundRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems((await getRefundRequests(orderId)).items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "售后记录加载失败");
    } finally {
      setLoading(false);
    }
  }, [orderId]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">AFTER-SALES</Text>
      <Text className="shop-title">我的售后</Text>
      <Text className="commerce-subtitle">退款、退货与处理进度</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载售后记录…</Text></View>
      ) : error ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load()}>重新加载</Button>
        </View>
      ) : items.length ? (
        <>
          {items.map((item) => (
            <View key={item.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/after-sales/detail/index?id=${encodeURIComponent(item.id)}` })}>
              <View className="order-head">
                <Text className="order-no">{item.refund_no}</Text>
                <Text className="order-status">{afterSaleStatusLabel(item.status)}</Text>
              </View>
              <View className="summary-line"><Text>{afterSaleTypeLabel(item.type)}</Text><Text>{formatPrice(item.amount)}</Text></View>
              <Text className="address-text">原因：{item.reason}</Text>
              <View className="order-actions"><Text className="inline-link">查看进度 ›</Text></View>
            </View>
          ))}
          <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
        </>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}>
          <Text>暂无售后记录</Text>
          <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
        </View>
      )}
    </View>
  );
}
