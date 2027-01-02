import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getFavorites, removeFavorite } from "@/shared/api";
import type { FavoriteItem } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

export default function FavoritesPage() {
  const [items, setItems] = useState<FavoriteItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems((await getFavorites()).items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "收藏加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const remove = async (productId: string) => {
    setBusy(productId);
    try {
      await removeFavorite(productId);
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "取消收藏失败");
    } finally {
      setBusy("");
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">FAVORITES</Text>
      <Text className="shop-title">我的收藏</Text>
      <Text className="commerce-subtitle">收藏的商品与价格变化</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载收藏…</Text></View>
      ) : items.length ? (
        items.map((item) => (
          <View key={item.id} className="line-item card" style={{ marginTop: "18px" }} onClick={() => void Taro.navigateTo({ url: `/pages/product/index?id=${encodeURIComponent(item.id)}` })}>
            <View className="line-cover">
              {item.image_url ? <Image className="line-cover-image" src={resolveAssetUrl(item.image_url)} mode="aspectFill" /> : <Text>暂无图</Text>}
            </View>
            <View className="line-main">
              <Text className="line-title">{item.title}</Text>
              <Text className="line-spec">库存 {item.stock} · 已售 {item.sales}</Text>
              <View className="line-bottom">
                <Text className="line-price">{formatPrice(item.price)}</Text>
                <Button className="mini-button" loading={busy === item.id} disabled={Boolean(busy)} onClick={() => void remove(item.id)}>取消收藏</Button>
              </View>
            </View>
          </View>
        ))
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}><Text>还没有收藏商品</Text></View>
      )}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
