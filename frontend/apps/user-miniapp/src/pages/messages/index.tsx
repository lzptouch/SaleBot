import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { BottomNav } from "@/components/BottomNav";
import { createServiceSession, getMessageSummary, getServiceSessions } from "@/shared/api";
import type { MessageSummary } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/shop.scss";
import "@/styles/account.scss";

const ROWS: Array<{ key: keyof MessageSummary["previews"]; glyph: string; title: string; unreadKey: keyof MessageSummary }> = [
  { key: "system", glyph: "系", title: "系统通知", unreadKey: "system_unread" },
  { key: "promotion", glyph: "惠", title: "优惠活动", unreadKey: "promotion_unread" },
  { key: "sales", glyph: "销", title: "专属销售顾问", unreadKey: "sales_unread" },
  { key: "service", glyph: "服", title: "售后服务", unreadKey: "service_unread" },
];

export default function MessagesPage() {
  const [summary, setSummary] = useState<MessageSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    setLoading(true);
    try {
      setSummary(await getMessageSummary());
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "消息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const openRow = async (key: keyof MessageSummary["previews"]) => {
    if (key === "sales") {
      void Taro.navigateTo({ url: "/pages/chat/index?mode=sales" });
      return;
    }
    if (key === "service") {
      try {
        const sessions = await getServiceSessions();
        const active = sessions.find((item) => item.status !== "closed") || await createServiceSession();
        void Taro.navigateTo({ url: `/pages/chat/index?mode=service&session_id=${encodeURIComponent(active.id)}` });
      } catch (cause) {
        setError(cause instanceof Error ? cause.message : "客服会话初始化失败");
      }
      return;
    }
    void Taro.navigateTo({ url: `/pages/messages/inbox/index?category=${key}` });
  };

  return (
    <View className="page">
      <View className="shop-header">
        <View>
          <Text className="shop-eyebrow">MESSAGE CENTER</Text>
          <Text className="shop-title">消息</Text>
          <Text className="shop-subtitle">通知与会话统一在这里汇总</Text>
        </View>
      </View>

      {loading && !summary ? (
        <View className="loading-box"><Text>正在加载消息…</Text></View>
      ) : error && !summary ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load()}>重新加载</Button>
        </View>
      ) : summary ? (
        <>
          <View className="message-overview">
            <View>
              <Text className="message-overview__label">全部未读</Text>
              <Text className="message-overview__count">{summary.total_unread}</Text>
            </View>
            <Text className="message-overview__hint">真实 WebSocket 与通知详情会在后续里程碑接入。</Text>
          </View>
          <View className="message-list card">
            {ROWS.map((row) => {
              const preview = summary.previews[row.key];
              const unread = Number(summary[row.unreadKey] || 0);
              return (
                <View key={row.key} className="message-row" onClick={() => void openRow(row.key)}>
                  <View className="message-position"><Text>{row.glyph}</Text></View>
                  <View className="message-main">
                    <View className="message-line">
                      <Text className="message-title">{row.title}</Text>
                      {unread > 0 ? <Text className="message-count">{unread > 99 ? "99+" : unread}</Text> : null}
                    </View>
                    <Text className="message-preview">{preview?.last_text || "暂无新消息"}</Text>
                  </View>
                </View>
              );
            })}
          </View>
          <View className="shop-notice">
            <Text>点击“专属销售顾问”或“售后服务”进入 AI 会话；当前使用 HTTP 发送与 WebSocket 事件刷新，完整流式输出与订阅消息授权将在后续里程碑补充。</Text>
          </View>
        </>
      ) : null}
      <BottomNav active="messages" />
    </View>
  );
}
