import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, usePullDownRefresh } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getOrders } from "@/shared/api";
import type { MallOrder } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";

export default function OrdersPage() {
  const [orders, setOrders] = useState<MallOrder[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setOrders((await getOrders()).items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "订单加载失败");
    } finally {
      setLoading(false);
      void Taro.stopPullDownRefresh();
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  usePullDownRefresh(() => {
    void load();
  });

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">ORDERS</Text>
      <Text className="shop-title">我的订单</Text>
      <Text className="commerce-subtitle">支付、发货、物流与售后进度</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载订单…</Text></View>
      ) : error ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load()}>重新加载</Button>
        </View>
      ) : orders.length ? (
        <>
          {orders.map((order) => (
            <View key={order.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/order/index?id=${encodeURIComponent(order.id)}` })}>
              <View className="order-head">
                <Text className="order-no">{order.order_no}</Text>
                <Text className="order-status">{order.status_label}</Text>
              </View>
              <View className="order-items">
                {(order.items || []).map((item) => (
                  <View key={item.id} className="order-item-row">
                    <Text className="order-item-title">{item.title} × {item.quantity}</Text>
                    <Text>{formatPrice(item.subtotal)}</Text>
                  </View>
                ))}
              </View>
              <View className="order-actions">
                <Text className="inline-link">查看详情 ›</Text>
                <Text className="detail-price" style={{ fontSize: "30px" }}>{formatPrice(order.pay_amount)}</Text>
              </View>
            </View>
          ))}
          <Button className="ghost-button" style={{ marginTop: "26px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
        </>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}>
          <Text>还没有订单</Text>
          <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>去商城看看</Button>
        </View>
      )}
    </View>
  );
}
