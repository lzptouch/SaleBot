import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { getHelpArticles } from "@/shared/api";
import type { HelpArticle } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";

export default function HelpPage() {
  const [query, setQuery] = useState("");
  const [items, setItems] = useState<HelpArticle[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = async (keyword = "") => {
    setLoading(true);
    setError("");
    try {
      setItems((await getHelpArticles(keyword)).items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "帮助内容加载失败");
    } finally {
      setLoading(false);
    }
  };

  useLoad(() => {
    if (requireLogin()) void load();
  });

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">HELP CENTER</Text>
      <Text className="shop-title">帮助中心</Text>
      <Text className="commerce-subtitle">订单、支付、售后和账号问题的自助说明</Text>
      <View className="cart-entry-row">
        <Input className="field-input" value={query} placeholder="搜索问题，例如：退款" onInput={(event) => setQuery(event.detail.value)} onConfirm={() => void load(query.trim())} />
        <Button className="primary-button" style={{ width: "180px", minWidth: "180px" }} onClick={() => void load(query.trim())}>搜索</Button>
      </View>
      {loading ? (
        <View className="loading-box"><Text>正在加载帮助内容…</Text></View>
      ) : error ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load(query.trim())}>重新加载</Button>
        </View>
      ) : items.length ? (
        <>
          {items.map((item) => (
            <View key={item.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/help/detail/index?slug=${encodeURIComponent(item.slug)}` })}>
              <Text className="profile-section-title" style={{ marginBottom: "10px" }}>{item.title}</Text>
              <Text className="address-text">{item.summary || "查看详细说明"}</Text>
              <View className="order-actions"><Text className="inline-link">查看 ›</Text></View>
            </View>
          ))}
        </>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}><Text>没有找到相关帮助</Text></View>
      )}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateTo({ url: "/pages/tickets/index" })}>联系人工：我的工单</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
