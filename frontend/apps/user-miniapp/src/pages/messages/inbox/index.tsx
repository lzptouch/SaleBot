import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getInbox, markAllMessagesRead, markMessageRead } from "@/shared/api";
import type { InboxMessage } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

const LABELS: Record<string, string> = { system: "系统消息", promotion: "优惠活动" };

export default function InboxPage() {
  const router = useRouter();
  const category = decode(router.params.category) === "promotion" ? "promotion" : "system";
  const [items, setItems] = useState<InboxMessage[]>([]);
  const [expandedId, setExpandedId] = useState("");
  const [nextCursor, setNextCursor] = useState("");
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async (before = "") => {
    try {
      const page = await getInbox(category, before);
      setItems((current) => before ? [...current, ...(page.items || [])] : (page.items || []));
      setHasMore(Boolean(page.has_more));
      setNextCursor(page.next_cursor || "");
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "通知加载失败");
    } finally {
      setLoading(false);
    }
  }, [category]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const open = async (message: InboxMessage) => {
    setExpandedId((current) => current === message.id ? "" : message.id);
    if (message.read) return;
    try {
      await markMessageRead(message.id);
      setItems((current) => current.map((item) => item.id === message.id ? { ...item, read: true } : item));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "标记已读失败");
    }
  };

  const readAll = async () => {
    if (busy) return;
    setBusy("all");
    try {
      await markAllMessagesRead(category);
      setItems((current) => current.map((item) => ({ ...item, read: true })));
      void Taro.showToast({ title: "已全部标为已读", icon: "success" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "操作失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">INBOX</Text>
      <Text className="shop-title">{LABELS[category]}</Text>
      <Text className="commerce-subtitle">点击通知可展开并标记已读</Text>
      <Button className="secondary-button" style={{ marginTop: "22px" }} loading={busy === "all"} disabled={Boolean(busy)} onClick={() => void readAll()}>全部标为已读</Button>
      {loading ? (
        <View className="loading-box"><Text>正在加载通知…</Text></View>
      ) : items.length ? (
        <>
          {items.map((message) => (
            <View key={message.id} className="card row-card" onClick={() => void open(message)}>
              <View className="order-head" style={{ paddingBottom: "10px", borderBottom: expandedId === message.id ? "1px solid #edf2f7" : "0" }}>
                <Text className="order-no" style={{ color: message.read ? "#64748b" : "#0f172a", fontWeight: message.read ? "500" : "700", fontSize: "25px" }}>{message.title}</Text>
                {!message.read ? <Text className="order-status">未读</Text> : null}
              </View>
              {expandedId === message.id ? (
                <Text className="address-text" style={{ color: "#334155", fontSize: "25px", whiteSpace: "pre-wrap" }}>{message.content}</Text>
              ) : (
                <Text className="message-preview">{message.content}</Text>
              )}
            </View>
          ))}
          {hasMore ? <Button className="ghost-button" style={{ marginTop: "20px" }} onClick={() => void load(nextCursor)}>加载更多</Button> : null}
        </>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}><Text>这里暂时没有{LABELS[category]}。</Text></View>
      )}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回消息中心</Button>
    </View>
  );
}
