import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useMemo, useState } from "react";

import { addFavorite, addToCart, getProduct, getProductReviews, removeFavorite } from "@/shared/api";
import type { MallProduct, ProductReview } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatCount, formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function ProductPage() {
  const router = useRouter();
  const productId = decode(router.params.id);
  const [product, setProduct] = useState<MallProduct | null>(null);
  const [reviews, setReviews] = useState<ProductReview[]>([]);
  const [skuId, setSkuId] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [favorited, setFavorited] = useState(false);

  useLoad(async () => {
    if (!requireLogin()) return;
    if (!productId) {
      setError("缺少商品编号");
      setLoading(false);
      return;
    }
    try {
      const [detail, reviewData] = await Promise.all([
        getProduct(productId),
        getProductReviews(productId).catch(() => ({ items: [] })),
      ]);
      setProduct(detail);
      setFavorited(Boolean(detail.favorited));
      setReviews(reviewData.items || []);
      const first = detail.skus?.find((item) => item.stock > 0) || detail.skus?.[0];
      setSkuId(first?.id || "");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "商品加载失败");
    } finally {
      setLoading(false);
    }
  });

  const selectedSku = useMemo(
    () => product?.skus?.find((item) => item.id === skuId) || null,
    [product, skuId],
  );
  const price = selectedSku?.price ?? product?.price ?? 0;
  const stock = selectedSku?.stock ?? product?.stock ?? 0;
  const image = selectedSku?.image_url || product?.image_url;

  const add = async () => {
    if (!selectedSku || adding) {
      if (!selectedSku) void Taro.showToast({ title: "请选择规格", icon: "none" });
      return;
    }
    if (selectedSku.stock <= 0) {
      void Taro.showToast({ title: "该规格已售罄", icon: "none" });
      return;
    }
    setAdding(true);
    try {
      await addToCart(selectedSku.id, 1);
      void Taro.showToast({ title: "已加入购物车", icon: "success" });
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) {
        void Taro.showToast({ title: cause instanceof Error ? cause.message : "加购失败", icon: "none" });
      }
    } finally {
      setAdding(false);
    }
  };

  const toggleFavorite = async () => {
    try {
      if (favorited) await removeFavorite(productId);
      else await addFavorite(productId);
      setFavorited((value) => !value);
      void Taro.showToast({ title: favorited ? "已取消收藏" : "已收藏", icon: "success" });
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) {
        void Taro.showToast({ title: cause instanceof Error ? cause.message : "收藏操作失败", icon: "none" });
      }
    }
  };

  const buyNow = () => {
    if (!selectedSku) {
      void Taro.showToast({ title: "请选择规格", icon: "none" });
      return;
    }
    if (selectedSku.stock <= 0) {
      void Taro.showToast({ title: "该规格已售罄", icon: "none" });
      return;
    }
    void Taro.navigateTo({
      url: `/pages/checkout/index?mode=buy&product_id=${encodeURIComponent(productId)}&sku_id=${encodeURIComponent(selectedSku.id)}&quantity=1`,
    });
  };

  if (loading) {
    return <View className="commerce-page"><Text className="shop-subtitle">正在加载商品…</Text></View>;
  }
  if (!product) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "商品不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page">
      <View className="detail-cover">
        {image ? <Image className="detail-cover-image" src={resolveAssetUrl(image)} mode="aspectFill" /> : <Text>暂无图片</Text>}
      </View>
      <View className="detail-info card">
        <Text className="commerce-title">{product.title}</Text>
        <View className="order-head" style={{ paddingBottom: "0", borderBottom: "0" }}>
          <Text className="commerce-subtitle" style={{ marginTop: "8px" }}>{product.category || "未分类"} · 已售 {formatCount(product.sales)}</Text>
          <Text className="inline-link" onClick={() => void toggleFavorite()}>{favorited ? "★ 已收藏" : "☆ 收藏"}</Text>
        </View>
        <View className="detail-price-row" style={{ marginTop: "22px" }}>
          <Text className="detail-price">{formatPrice(price)}</Text>
          <Text className="detail-stock">库存 {stock}</Text>
        </View>
        {product.skus?.length ? (
          <>
            <Text className="section-caption">选择规格</Text>
            <View className="spec-list">
              {product.skus.map((sku) => (
                <Text
                  key={sku.id}
                  className={`spec-chip ${sku.id === skuId ? "is-active" : ""} ${sku.stock <= 0 ? "is-disabled" : ""}`}
                  onClick={() => { if (sku.stock > 0) setSkuId(sku.id); }}
                >
                  {sku.spec_text || sku.code}
                </Text>
              ))}
            </View>
          </>
        ) : <Text className="error-text" style={{ marginTop: "22px" }}>暂无可售规格</Text>}
        {product.description ? (
          <>
            <Text className="section-caption">商品说明</Text>
            <Text className="detail-desc">{product.description}</Text>
          </>
        ) : null}
      </View>
      {reviews.length ? (
        <>
          <Text className="section-caption">用户评价</Text>
          <View className="card" style={{ overflow: "hidden" }}>
            {reviews.slice(0, 5).map((review) => (
              <View key={review.id} className="line-item" style={{ display: "block" }}>
                <Text className="order-status">{"★".repeat(Math.max(1, Math.min(5, Number(review.rating) || 5)))}</Text>
                <Text className="address-text" style={{ color: "#334155", fontSize: "25px" }}>{review.content || "用户未填写文字评价"}</Text>
                {review.merchant_reply ? <Text className="address-text">商家回复：{review.merchant_reply}</Text> : null}
              </View>
            ))}
          </View>
        </>
      ) : null}
      <View className="fixed-bar">
        <Button className="secondary-button" disabled={adding} onClick={() => void add()}>加入购物车</Button>
        <Button className="primary-button" onClick={buyNow}>立即购买</Button>
      </View>
    </View>
  );
}
