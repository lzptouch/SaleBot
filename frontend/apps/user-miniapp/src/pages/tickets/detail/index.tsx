import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { addTicketComment, getTicket } from "@/shared/api";
import type { TicketDetail } from "@/shared/api/types";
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

export default function TicketDetailPage() {
  const router = useRouter();
  const ticketId = decode(router.params.id);
  const [detail, setDetail] = useState<TicketDetail | null>(null);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    try {
      setDetail(await getTicket(ticketId));
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "工单加载失败");
    } finally {
      setLoading(false);
    }
  }, [ticketId]);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const submit = async () => {
    if (!comment.trim() || busy) return;
    setBusy(true);
    setError("");
    try {
      await addTicketComment(ticketId, comment.trim());
      setComment("");
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "评论提交失败");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载工单…</Text></View>;
  if (!detail) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "工单不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">TICKET</Text>
      <Text className="shop-title">{detail.ticket.title}</Text>
      <Text className="commerce-subtitle">状态：{detail.ticket.status} · 优先级：{detail.ticket.priority}</Text>
      <View className="card shop-notice" style={{ marginTop: "24px" }}>
        <Text className="address-text" style={{ color: "#334155", fontSize: "26px", whiteSpace: "pre-wrap" }}>{detail.ticket.content || "无描述"}</Text>
      </View>
      <Text className="section-caption">沟通记录</Text>
      {(detail.comments || []).length ? (detail.comments || []).map((item) => (
        <View key={item.id} className="card row-card" style={{ marginTop: "14px" }}>
          <Text className="order-no">{item.author_role === "agent" ? "客服" : item.author_role === "user" ? "我" : (item.author_role || "系统")}</Text>
          <Text className="address-text" style={{ color: "#334155", fontSize: "25px", marginTop: "10px", whiteSpace: "pre-wrap" }}>{item.content}</Text>
        </View>
      )) : <Text className="address-text">暂无沟通记录</Text>}
      <Input className="field-input" style={{ marginTop: "24px" }} value={comment} placeholder="补充说明…" onInput={(event) => setComment(event.detail.value)} onConfirm={() => void submit()} />
      <Button className="primary-button" style={{ marginTop: "16px" }} loading={busy} disabled={busy || !comment.trim()} onClick={() => void submit()}>发送补充</Button>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.redirectTo({ url: "/pages/tickets/index" })}>返回工单列表</Button>
    </View>
  );
}
