import { Button, Image, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useRef, useState } from "react";

import {
  createOrder,
  getAddresses,
  getBootstrap,
  getCart,
  getSelffetchShops,
  previewCheckout,
  saveAddress,
} from "@/shared/api";
import type { Bootstrap, CheckoutPreview, MallAddress, SelffetchShop } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { payOrderWithWechat } from "@/shared/payment";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

type SourceItem = { sku_id: string; product_id: string; quantity: number };

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

const EMPTY_ADDRESS = { receiver_name: "", receiver_phone: "", region: "", detail: "", is_default: false };

export default function CheckoutPage() {
  const router = useRouter();
  const mode = decode(router.params.mode) || "cart";
  const [sourceItems, setSourceItems] = useState<SourceItem[]>([]);
  const [addresses, setAddresses] = useState<MallAddress[]>([]);
  const [addressId, setAddressId] = useState("");
  const [preview, setPreview] = useState<CheckoutPreview | null>(null);
  const [bootstrap, setBootstrap] = useState<Bootstrap | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [showAddressForm, setShowAddressForm] = useState(false);
  const [addressForm, setAddressForm] = useState(EMPTY_ADDRESS);
  const [shops, setShops] = useState<SelffetchShop[]>([]);
  const [shopsEnabled, setShopsEnabled] = useState(false);
  const [deliveryMode, setDeliveryMode] = useState<"express" | "selffetch">("express");
  const [shopId, setShopId] = useState("");
  const requestId = useRef(`mini-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`);

  const loadPreview = async (
    items: SourceItem[],
    selectedAddress: string,
    nextMode: "express" | "selffetch" = deliveryMode,
    nextShop: string = shopId,
  ) => {
    setPreview(await previewCheckout({
      items,
      address_id: nextMode === "express" ? selectedAddress || undefined : undefined,
      delivery_type: nextMode === "selffetch" ? "selffetch" : undefined,
      selffetch_shop_id: nextMode === "selffetch" ? nextShop || undefined : undefined,
    }));
  };

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      let items: SourceItem[];
      if (mode === "buy") {
        const productId = decode(router.params.product_id);
        const skuId = decode(router.params.sku_id);
        const quantity = Math.max(1, Number(decode(router.params.quantity) || 1));
        if (!productId || !skuId) throw new Error("缺少商品或规格信息");
        items = [{ product_id: productId, sku_id: skuId, quantity }];
      } else {
        const cart = await getCart();
        items = cart.items
          .filter((item) => item.selected && item.valid !== false)
          .map((item) => ({ product_id: item.product_id, sku_id: item.sku_id, quantity: item.quantity }));
      }
      if (!items.length) throw new Error("没有可结算的商品");
      setSourceItems(items);
      const [addressResult, config, shopResult] = await Promise.all([getAddresses(), getBootstrap(), getSelffetchShops()]);
      const nextAddresses = addressResult.items || [];
      setAddresses(nextAddresses);
      setBootstrap(config);
      setShopsEnabled(Boolean(shopResult.enabled));
      setShops(shopResult.items || []);
      const initial = nextAddresses.find((item) => item.is_default) || nextAddresses[0];
      const selected = initial?.id || "";
      setAddressId(selected);
      const defaultShop = shopResult.items?.[0]?.id || "";
      setShopId(defaultShop);
      await loadPreview(items, selected, "express", defaultShop);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "结算信息加载失败");
    } finally {
      setLoading(false);
    }
  });

  const allPhysical = Boolean(preview?.items.length) && preview!.items.every((item) => item.delivery_type === "physical");
  const canSelfpickup = allPhysical && shopsEnabled && shops.length > 0;
  const needsAddress = allPhysical && deliveryMode === "express";

  const switchDelivery = async (nextMode: "express" | "selffetch") => {
    if (nextMode === "selffetch" && !canSelfpickup) {
      setError("当前没有可用的自提门店");
      return;
    }
    setError("");
    setDeliveryMode(nextMode);
    try {
      await loadPreview(sourceItems, addressId, nextMode, shopId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "配送方式切换失败");
    }
  };

  const chooseShop = async (nextShop: string) => {
    setShopId(nextShop);
    setError("");
    try {
      await loadPreview(sourceItems, addressId, "selffetch", nextShop);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "自提门店试算失败");
    }
  };

  const chooseAddress = async (id: string) => {
    setAddressId(id);
    try {
      await loadPreview(sourceItems, id, deliveryMode, shopId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "配送信息计算失败");
    }
  };

  const addAddress = async () => {
    if (!addressForm.receiver_name.trim() || !addressForm.receiver_phone.trim() || !addressForm.detail.trim()) {
      setError("请填写收货人、手机号和详细地址");
      return;
    }
    setError("");
    try {
      const created = await saveAddress({
        receiver_name: addressForm.receiver_name.trim(),
        receiver_phone: addressForm.receiver_phone.trim(),
        region: addressForm.region.trim(),
        detail: addressForm.detail.trim(),
        is_default: addressForm.is_default || addresses.length === 0,
      });
      setAddresses((current) => [...current, created]);
      setAddressId(created.id);
      setShowAddressForm(false);
      setAddressForm(EMPTY_ADDRESS);
      await loadPreview(sourceItems, created.id, deliveryMode, shopId);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "地址保存失败");
    }
  };

  const submit = async () => {
    if (submitting || !preview || !bootstrap) return;
    if (!bootstrap.wechat_pay.available) {
      setError("微信支付尚未配置完成，暂时无法提交支付");
      return;
    }
    if (needsAddress && !addressId) {
      setError("请选择或新增收货地址");
      return;
    }
    if (deliveryMode === "selffetch" && !shopId) {
      setError("请选择自提门店");
      return;
    }
    setError("");
    setSubmitting(true);
    try {
      const created = await createOrder({
        items: sourceItems,
        request_id: requestId.current,
        address_id: needsAddress ? addressId : undefined,
        delivery_type: deliveryMode === "selffetch" ? "selffetch" : undefined,
        selffetch_shop_id: deliveryMode === "selffetch" ? shopId : undefined,
        order_source: "wechat_mini",
      });
      try {
        const paid = await payOrderWithWechat(created.order.id);
        if (!paid.paid) {
          void Taro.showToast({ title: paid.cancelled ? "支付未完成，可在订单中继续支付" : "支付结果确认中", icon: "none" });
        }
      } catch (cause) {
        void Taro.showToast({ title: cause instanceof Error ? cause.message : "支付未完成，可在订单中重试", icon: "none" });
      }
      void Taro.redirectTo({ url: `/pages/order/index?id=${encodeURIComponent(created.order.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "订单提交失败");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return <View className="commerce-page"><Text className="shop-subtitle">正在准备结算信息…</Text></View>;
  }
  if (!preview) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "结算信息不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page">
      <Text className="shop-eyebrow">CHECKOUT</Text>
      <Text className="shop-title">确认订单</Text>
      <Text className="commerce-subtitle">金额、库存与优惠以服务端试算为准</Text>

      {allPhysical && shopsEnabled ? (
        <>
          <Text className="section-caption">配送方式</Text>
          <View className="spec-list">
            <Text className={`spec-chip ${deliveryMode === "express" ? "is-active" : ""}`} onClick={() => void switchDelivery("express")}>快递配送</Text>
            <Text className={`spec-chip ${deliveryMode === "selffetch" ? "is-active" : ""} ${!canSelfpickup ? "is-disabled" : ""}`} onClick={() => void switchDelivery("selffetch")}>门店自提</Text>
          </View>
        </>
      ) : null}
      {allPhysical && deliveryMode === "express" ? (
      <View className="card address-card">
        <View className="order-head" style={{ paddingBottom: "0", borderBottom: "0" }}>
          <Text className="order-status">收货信息</Text>
          <Text className="inline-link" onClick={() => setShowAddressForm((value) => !value)}>
            {showAddressForm ? "收起" : "新增地址"}
          </Text>
        </View>
        {addresses.length ? (
          <View className="address-list">
            {addresses.map((address) => (
              <View
                key={address.id}
                className={`address-option ${address.id === addressId ? "is-selected" : ""}`}
                onClick={() => void chooseAddress(address.id)}
              >
                <Text className="address-name">
                  {address.receiver_name} {address.receiver_phone} {address.is_default ? "默认" : ""}
                </Text>
                <Text className="address-text">{address.region}{address.detail}</Text>
              </View>
            ))}
          </View>
        ) : (
          <Text className="address-text">还没有收货地址，请先新增地址。</Text>
        )}
        {showAddressForm ? (
          <View style={{ marginTop: "20px" }}>
            <Text className="field-label">收货人</Text>
            <Input className="field-input" value={addressForm.receiver_name} placeholder="姓名" onInput={(event) => setAddressForm((value) => ({ ...value, receiver_name: event.detail.value }))} />
            <Text className="field-label" style={{ marginTop: "16px" }}>手机号</Text>
            <Input className="field-input" type="number" value={addressForm.receiver_phone} placeholder="手机号" onInput={(event) => setAddressForm((value) => ({ ...value, receiver_phone: event.detail.value }))} />
            <Text className="field-label" style={{ marginTop: "16px" }}>省市区</Text>
            <Input className="field-input" value={addressForm.region} placeholder="省 / 市 / 区" onInput={(event) => setAddressForm((value) => ({ ...value, region: event.detail.value }))} />
            <Text className="field-label" style={{ marginTop: "16px" }}>详细地址</Text>
            <Input className="field-input" value={addressForm.detail} placeholder="街道、门牌号" onInput={(event) => setAddressForm((value) => ({ ...value, detail: event.detail.value }))} />
            <View className="cart-entry-row">
              <Button className="secondary-button" onClick={() => setAddressForm((value) => ({ ...value, is_default: !value.is_default }))}>
                {addressForm.is_default ? "已设为默认" : "设为默认"}
              </Button>
              <Button className="primary-button" onClick={() => void addAddress()}>保存地址</Button>
            </View>
          </View>
        ) : null}
      </View>
      ) : null}
      {allPhysical && deliveryMode === "selffetch" ? (
        <View className="card address-card">
          <Text className="order-status">选择自提门店</Text>
          <View className="address-list">
            {shops.map((shop) => (
              <View
                key={shop.id}
                className={`address-option ${shop.id === shopId ? "is-selected" : ""}`}
                onClick={() => void chooseShop(shop.id)}
              >
                <Text className="address-name">{shop.name}</Text>
                <Text className="address-text">{shop.address}</Text>
                {shop.business_hours ? <Text className="address-text">营业时间：{shop.business_hours}</Text> : null}
              </View>
            ))}
          </View>
        </View>
      ) : null}

      <Text className="section-caption">商品清单</Text>
      <View className="card" style={{ overflow: "hidden" }}>
        {preview.items.map((item) => (
          <View key={`${item.sku_id}-${item.product_id}`} className="line-item">
            <View className="line-cover">
              {item.image_url ? <Image className="line-cover-image" src={resolveAssetUrl(item.image_url)} mode="aspectFill" /> : <Text>暂无图</Text>}
            </View>
            <View className="line-main">
              <Text className="line-title">{item.title}</Text>
              <Text className="line-spec">{item.sku_title || "标准规格"} × {item.quantity}</Text>
              <View className="line-bottom">
                <Text className="line-price">{formatPrice(item.subtotal)}</Text>
                <Text className="line-spec">{item.delivery_type === "physical" ? (deliveryMode === "selffetch" ? "门店自提" : "快递配送") : "虚拟发货"}</Text>
              </View>
            </View>
          </View>
        ))}
      </View>

      <View className="row-card card">
        <View className="summary-line"><Text>商品金额</Text><Text>{formatPrice(preview.total_amount)}</Text></View>
        <View className="summary-line"><Text>优惠金额</Text><Text>-{formatPrice(preview.discount_amount)}</Text></View>
        <View className="summary-line"><Text>配送费</Text><Text>{formatPrice(preview.shipping_fee || 0)}</Text></View>
        <View className="summary-line is-total"><Text>应付金额</Text><Text className="summary-value">{formatPrice(preview.pay_amount)}</Text></View>
      </View>

      <View className="card shop-notice">
        <Text>支付方式：{bootstrap?.wechat_pay.available ? "微信支付（真实渠道）" : "微信支付尚未配置，当前不能提交订单"}</Text>
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}

      <View className="fixed-bar">
        <View className="fixed-bar__info">
          <Text className="fixed-bar__label">应付金额</Text>
          <Text className="fixed-bar__amount">{formatPrice(preview.pay_amount)}</Text>
        </View>
        <Button
          className="primary-button"
          loading={submitting}
          disabled={submitting || !bootstrap?.wechat_pay.available || (needsAddress && !addressId) || (deliveryMode === "selffetch" && !shopId)}
          onClick={() => void submit()}
        >
          提交订单并支付
        </Button>
      </View>
    </View>
  );
}
