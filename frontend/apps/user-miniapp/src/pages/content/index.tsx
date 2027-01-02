import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { getActivityAreas, getArticles, getLiveRooms, getSelffetchShops } from "@/shared/api";
import type { ContentActivityArea, ContentArticle, LiveRoom, SelffetchShop } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";
import "@/styles/shop.scss";

export default function ContentPage() {
  const [articles, setArticles] = useState<ContentArticle[]>([]);
  const [areas, setAreas] = useState<ContentActivityArea[]>([]);
  const [rooms, setRooms] = useState<LiveRoom[]>([]);
  const [shops, setShops] = useState<SelffetchShop[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      const [articleData, areaData, roomData, shopData] = await Promise.all([
        getArticles(),
        getActivityAreas(),
        getLiveRooms(),
        getSelffetchShops(),
      ]);
      setArticles(articleData.items || []);
      setAreas(areaData.items || []);
      setRooms(roomData.items || []);
      setShops(shopData.items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "内容加载失败");
    } finally {
      setLoading(false);
    }
  });

  const policies = [
    { type: "privacy", label: "隐私政策" },
    { type: "service", label: "服务条款" },
    { type: "after_sale", label: "售后政策" },
  ];

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">DISCOVER</Text>
      <Text className="shop-title">发现</Text>
      <Text className="commerce-subtitle">资讯、活动、直播与自提门店</Text>

      <View className="cart-entry-row">
        {policies.map((item) => (
          <View key={item.type} className="cart-entry" onClick={() => void Taro.navigateTo({ url: `/pages/content/policy/index?type=${item.type}` })}>{item.label}</View>
        ))}
      </View>

      {loading ? (
        <View className="loading-box"><Text>正在加载内容…</Text></View>
      ) : error ? (
        <View className="card shop-notice"><Text className="error-text">{error}</Text></View>
      ) : (
        <>
          {articles.length ? (
            <View className="shop-section">
              <View className="shop-section-head"><Text className="shop-section-title">文章资讯</Text><Text className="shop-section-meta">{articles.length} 篇</Text></View>
              {articles.map((article) => (
                <View key={article.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/content/article/index?id=${encodeURIComponent(article.id)}` })}>
                  <Text className="profile-section-title" style={{ marginBottom: "10px" }}>{article.title}</Text>
                  <Text className="address-text">{article.summary || article.category || "查看详情"}</Text>
                </View>
              ))}
            </View>
          ) : null}

          {areas.length ? (
            <View className="shop-section">
              <View className="shop-section-head"><Text className="shop-section-title">活动专区</Text><Text className="shop-section-meta">{areas.length} 个</Text></View>
              {areas.map((area) => (
                <View key={area.id} className="card row-card">
                  <Text className="profile-section-title" style={{ marginBottom: "8px" }}>{area.title}</Text>
                  {area.subtitle ? <Text className="address-text">{area.subtitle}</Text> : null}
                  {(area.products || []).map((product) => (
                    <View key={product.id} className="order-item-row" onClick={() => void Taro.navigateTo({ url: `/pages/product/index?id=${encodeURIComponent(product.id)}` })}>
                      <Text className="order-item-title">{product.title}</Text>
                      <Text>{formatPrice(product.price)}</Text>
                    </View>
                  ))}
                </View>
              ))}
            </View>
          ) : null}

          <View className="shop-section">
            <View className="shop-section-head"><Text className="shop-section-title">直播间</Text><Text className="shop-section-meta">{rooms.length} 个</Text></View>
            {rooms.length ? rooms.map((room) => (
              <View key={room.id} className="card row-card" onClick={() => void Taro.navigateTo({ url: `/pages/content/live/index?id=${encodeURIComponent(room.id)}` })}>
                <View className="order-head" style={{ paddingBottom: "0", borderBottom: "0" }}>
                  <Text className="profile-section-title" style={{ marginBottom: 0 }}>{room.title}</Text>
                  <Text className="inline-link">{room.status}</Text>
                </View>
                <Text className="address-text">{room.anchor_name ? `主播：${room.anchor_name}` : "暂无主播信息"}{room.room_url ? " · 可复制直播间链接" : " · 尚未配置外部直播源"}</Text>
              </View>
            )) : <Text className="address-text">暂无可展示的直播间</Text>}
          </View>

          <View className="shop-section">
            <View className="shop-section-head"><Text className="shop-section-title">自提门店</Text><Text className="shop-section-meta">{shops.length} 家</Text></View>
            {shops.length ? shops.map((shop) => (
              <View key={shop.id} className="card row-card">
                <Text className="profile-section-title" style={{ marginBottom: "8px" }}>{shop.name}</Text>
                <Text className="address-text">{shop.address}</Text>
                {shop.business_hours ? <Text className="address-text">营业时间：{shop.business_hours}</Text> : null}
                {shop.phone ? <Text className="address-text">电话：{shop.phone}</Text> : null}
              </View>
            )) : <Text className="address-text">当前未开启或未配置自提门店</Text>}
          </View>
        </>
      )}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
