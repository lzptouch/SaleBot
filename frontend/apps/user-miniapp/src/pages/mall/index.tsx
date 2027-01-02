import { Button, Image, ScrollView, Text, View } from "@tarojs/components";
import Taro, { useLoad, usePullDownRefresh } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { BottomNav } from "@/components/BottomNav";
import { getBootstrap, getMallHome } from "@/shared/api";
import type { Bootstrap, MallBanner, MallCategory, MallProduct } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatCount, formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/shop.scss";

type HomeData = { banners: MallBanner[]; categories: MallCategory[]; products: MallProduct[] };

export default function MallPage() {
  const [data, setData] = useState<HomeData | null>(null);
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      const [home, config] = await Promise.all([getMallHome(), getBootstrap()]);
      setData(home);
      setBootstrap(config);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "商城加载失败，请稍后重试");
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
    <View className="page">
      <View className="shop-header">
        <View>
          <Text className="shop-eyebrow">SALEBOT STORE</Text>
          <Text className="shop-title">商城</Text>
          <Text className="shop-subtitle">同一账号，同一份商品与订单</Text>
        </View>
        <Text className="shop-tag">{bootstrap?.wechat_pay.available ? "微信支付已就绪" : "支付配置待完成"}</Text>
      </View>
      <View className="cart-entry-row">
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/cart/index" })}>
          <Text>购物车</Text>
        </View>
        <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/orders/index" })}>
          <Text>我的订单</Text>
        </View>
      </View>

      {loading && !data ? (
        <View className="loading-box">
          <Text>正在加载商品…</Text>
        </View>
      ) : error && !data ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => { setLoading(true); void load(); }}>
            重新加载
          </Button>
        </View>
      ) : data ? (
        <>
          {error ? <Text className="error-text shop-section">{error}</Text> : null}
          {data.banners.length ? (
            <View className="shop-section">
              <View className="shop-section-head">
                <Text className="shop-section-title">精选活动</Text>
                <Text className="shop-section-meta">{data.banners.length} 个进行中</Text>
              </View>
              <ScrollView className="banner-scroll" scrollX enhanced showScrollbar={false}>
                <View className="banner-track">
                  {data.banners.map((banner) => (
                    <View key={banner.id} className="banner-card">
                      {banner.image_url ? (
                        <Image className="banner-image" src={resolveAssetUrl(banner.image_url)} mode="aspectFill" />
                      ) : null}
                      <View className="banner-shade">
                        <Text className="banner-title">{banner.title}</Text>
                      </View>
                    </View>
                  ))}
                </View>
              </ScrollView>
            </View>
          ) : null}

          {data.categories.length ? (
            <View className="shop-section">
              <View className="shop-section-head">
                <Text className="shop-section-title">商品分类</Text>
                <Text className="shop-section-meta">{data.categories.length} 个分类</Text>
              </View>
              <ScrollView className="category-scroll" scrollX enhanced showScrollbar={false}>
                <View className="category-track">
                  {data.categories.map((category, index) => (
                    <View key={category.category} className={`category-chip ${index === 0 ? "is-primary" : ""}`}>
                      <Text>{category.category}</Text>
                    </View>
                  ))}
                </View>
              </ScrollView>
            </View>
          ) : null}

          <View className="shop-section">
            <View className="shop-section-head">
              <Text className="shop-section-title">热销商品</Text>
              <Text className="shop-section-meta">{data.products.length} 件</Text>
            </View>
            {data.products.length ? (
              <View className="product-grid">
                {data.products.map((product) => (
                  <View
                    key={product.id}
                    className="product-card"
                    onClick={() => void Taro.navigateTo({ url: `/pages/product/index?id=${encodeURIComponent(product.id)}` })}
                  >
                    <View className="product-cover">
                      {product.image_url ? (
                        <Image className="product-cover-image" src={resolveAssetUrl(product.image_url)} mode="aspectFill" />
                      ) : (
                        <Text>暂无图片</Text>
                      )}
                    </View>
                    <View className="product-body">
                      <Text className="product-title">{product.title}</Text>
                      <View className="product-meta">
                        <Text className="product-price">{formatPrice(product.price)}</Text>
                        <Text className="product-sales">已售 {formatCount(product.sales)}</Text>
                      </View>
                      <Text className="product-category">{product.category || "未分类"}</Text>
                    </View>
                  </View>
                ))}
              </View>
            ) : (
              <View className="card empty-box">
                <Text>暂无上架商品</Text>
              </View>
            )}
          </View>

          <View className="shop-notice">
            <Text>
              当前已接入商品详情、购物车、结算与真实微信支付；AI 客服、消息详情与售后页面将在后续里程碑继续接入。
            </Text>
          </View>
        </>
      ) : null}
      <BottomNav active="mall" />
    </View>
  );
}
