import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getCart, removeCartItem, selectAllCart, updateCartItem } from "@/shared/api";
import type { MallCart } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

export default function CartPage() {
  const [cart, setCart] = useState<MallCart | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");

  const load = useCallback(async () => {
    setError("");
    try {
      setCart(await getCart());
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "购物车加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const mutate = async (key: string, action: () => Promise<unknown>) => {
    if (busy) return;
    setBusy(key);
    try {
      await action();
      await load();
    } catch (cause) {
      if (!(cause instanceof ApiError && cause.status === 401)) {
        void Taro.showToast({ title: cause instanceof Error ? cause.message : "操作失败", icon: "none" });
      }
    } finally {
      setBusy("");
    }
  };

  const items = cart?.items || [];
  const allSelected = items.length > 0 && items.every((item) => item.selected);

  return (
    <View className="commerce-page">
      <Text className="shop-eyebrow">CART</Text>
      <Text className="shop-title">购物车</Text>
      <Text className="commerce-subtitle">{cart ? `已选 ${cart.selected_count} 件` : "你的商品清单"}</Text>

      {loading ? (
        <View className="loading-box"><Text>正在加载购物车…</Text></View>
      ) : error && !cart ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load()}>重新加载</Button>
        </View>
      ) : items.length ? (
        <>
          <View className="card" style={{ marginTop: "24px", overflow: "hidden" }}>
            <View className="line-item">
              <View className={`cart-check ${allSelected ? "is-selected" : ""}`} onClick={() => void mutate("all", () => selectAllCart(!allSelected))}>
                <Text>{allSelected ? "✓" : ""}</Text>
              </View>
              <Text className="line-title" style={{ lineHeight: "36px" }}>{allSelected ? "取消全选" : "全选"}</Text>
              <Text className="inline-link" onClick={() => void Taro.navigateBack()}>继续选购</Text>
            </View>
            {items.map((item) => (
              <View key={item.id} className="line-item">
                <View
                  className={`cart-check ${item.selected ? "is-selected" : ""}`}
                  onClick={() => void mutate(`sel:${item.id}`, () => updateCartItem(item.id, { selected: !item.selected }))}
                >
                  <Text>{item.selected ? "✓" : ""}</Text>
                </View>
                <View className="line-cover">
                  {item.image_url ? <Image className="line-cover-image" src={resolveAssetUrl(item.image_url)} mode="aspectFill" /> : <Text>暂无图</Text>}
                </View>
                <View className="line-main">
                  <Text className="line-title">{item.title}</Text>
                  <Text className="line-spec">{item.spec_text || "标准规格"}</Text>
                  <View className="line-bottom">
                    <Text className="line-price">{formatPrice(item.price)}</Text>
                    <View className="qty-control">
                      <View
                        className="qty-button"
                        onClick={() => { if (item.quantity > 1) void mutate(`qty:${item.id}`, () => updateCartItem(item.id, { quantity: item.quantity - 1 })); }}
                      >
                        <Text>−</Text>
                      </View>
                      <Text className="qty-value">{item.quantity}</Text>
                      <View
                        className="qty-button"
                        onClick={() => { if (item.quantity < item.stock) void mutate(`qty:${item.id}`, () => updateCartItem(item.id, { quantity: item.quantity + 1 })); }}
                      >
                        <Text>＋</Text>
                      </View>
                    </View>
                  </View>
                  <Text className="inline-link" style={{ marginTop: "14px", color: "#b91c1c" }} onClick={() => void mutate(`del:${item.id}`, () => removeCartItem(item.id))}>
                    移除
                  </Text>
                </View>
              </View>
            ))}
          </View>
          <View className="fixed-bar">
            <View className="fixed-bar__info">
              <Text className="fixed-bar__label">已选合计</Text>
              <Text className="fixed-bar__amount">{formatPrice(cart?.selected_amount || 0)}</Text>
            </View>
            <Button
              className="primary-button"
              disabled={!cart?.selected_count || Boolean(busy)}
              onClick={() => void Taro.navigateTo({ url: "/pages/checkout/index?mode=cart" })}
            >
              去结算
            </Button>
          </View>
        </>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}>
          <Text>购物车还是空的</Text>
          <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>去逛逛</Button>
        </View>
      )}
    </View>
  );
}
