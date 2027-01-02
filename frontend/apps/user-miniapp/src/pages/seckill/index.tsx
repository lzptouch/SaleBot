import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { createSeckillOrder, getSeckillSessions } from "@/shared/api";
import type { SeckillSession } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { resolveDefaultAddressId } from "@/shared/address";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";

export default function SeckillPage() {
  const [sessions, setSessions] = useState<SeckillSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      setSessions((await getSeckillSessions()).items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "秒杀场次加载失败");
    } finally {
      setLoading(false);
    }
  });

  const buy = async (item: SeckillSession["items"][number]) => {
    if (busy) return;
    setBusy(item.id);
    setError("");
    try {
      const addressId = item.product?.delivery_type === "physical" ? await resolveDefaultAddressId() : "";
      const created = await createSeckillOrder({
        item_id: item.id,
        quantity: 1,
        request_id: `mini-seckill-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        ...(addressId ? { address_id: addressId } : {}),
      });
      await Taro.navigateTo({ url: `/pages/order/index?id=${encodeURIComponent(created.order.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "秒杀下单失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">FLASH SALE</Text>
      <Text className="shop-title">限时秒杀</Text>
      <Text className="commerce-subtitle">仅展示进行中和 24 小时内即将开始的场次</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载秒杀场次…</Text></View>
      ) : sessions.length ? (
        sessions.map((session) => (
          <View key={session.id} className="row-card card">
            <View className="order-head">
              <Text className="profile-section-title" style={{ marginBottom: 0 }}>{session.title}</Text>
              <Text className="order-status">{session.live ? "进行中" : "即将开始"}</Text>
            </View>
            <Text className="address-text">{session.starts_at?.slice(0, 16).replace("T", " ")} 至 {session.ends_at?.slice(0, 16).replace("T", " ")}</Text>
            {(session.items || []).map((item) => {
              const remaining = Math.max(0, Number(item.activity_stock || 0) - Number(item.sold || 0));
              return (
                <View key={item.id} className="summary-line" style={{ alignItems: "flex-start" }}>
                  <View style={{ flex: 1 }}>
                    <Text style={{ display: "block", fontWeight: "700", color: "#0f172a" }}>{item.product?.title || "秒杀商品"}</Text>
                    <Text style={{ display: "block", marginTop: "6px", color: "#64748b", fontSize: "22px" }}>{item.sku?.spec_text || "标准规格"} · 剩余 {remaining} 件 · 每人限购 {item.per_user_limit || "不限"}</Text>
                    <Text style={{ display: "block", marginTop: "6px", color: "#94a3b8", fontSize: "21px" }}>原价 {formatPrice(item.sku?.price || 0)}</Text>
                  </View>
                  <View style={{ textAlign: "right" }}>
                    <Text style={{ display: "block", color: "#dc2626", fontSize: "32px", fontWeight: "800" }}>{formatPrice(item.seckill_price)}</Text>
                    <Button className="mini-button is-primary" loading={busy === item.id} disabled={Boolean(busy) || !session.live || remaining <= 0} onClick={() => void buy(item)}>
                      {remaining <= 0 ? "已抢完" : session.live ? "立即抢购" : "未开始"}
                    </Button>
                  </View>
                </View>
              );
            })}
          </View>
        ))
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}><Text>暂无秒杀场次</Text></View>
      )}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
