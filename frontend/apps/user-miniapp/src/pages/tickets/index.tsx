import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getTickets } from "@/shared/api";
import type { TicketSummary } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";

export default function TicketsPage() {
  const [items, setItems] = useState<TicketSummary[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems(await getTickets());
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "工单加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">TICKETS</Text>
      <Text className="shop-title">我的工单</Text>
      <Text className="commerce-subtitle">需要人工跟进的问题可以提交工单并持续补充说明</Text>
      <Button className="primary-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateTo({ url: "/pages/tickets/new/index" })}>新建工单</Button>
      {loading ? (
        <View className="loading-box"><Text>正在加载工单…</Text></View>
      ) : error ? (
        <View className="card shop-notice"><Text className="error-text">{error}</Text></View>
      ) : items.length ? (
        <>
          {items.map((ticket) => (
            <View key={ticket.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/tickets/detail/index?id=${encodeURIComponent(ticket.id)}` })}>
              <View className="order-head">
                <Text className="order-no">{ticket.title}</Text>
                <Text className="order-status">{ticket.status}</Text>
              </View>
              <Text className="address-text">{ticket.content || "无描述"}</Text>
              <View className="order-actions"><Text className="inline-link">查看与回复 ›</Text></View>
            </View>
          ))}
        </>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}><Text>还没有工单</Text></View>
      )}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
