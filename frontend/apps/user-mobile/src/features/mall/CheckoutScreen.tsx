import { useEffect, useMemo, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { CheckoutPreview, MallAddress, MallCart, MallOrder, MallUserCoupon } from "@salebot/types";
import { useLocalSearchParams, useRouter } from "expo-router";
import {
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { productImageSource } from "../../shared/media";
import { AppButton, Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader, SuccessBanner, TextField } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "./format";

type CheckoutSourceItem = { sku_id: string; product_id?: string; quantity: number };
type CheckoutPreviewData = CheckoutPreview & {
  points_use: number;
  points_discount: number;
  points_balance: number;
  member_discount?: number;
  coupon_discount?: number;
};
type PayMethod = { code: string; name: string; enabled?: boolean; description?: string };
type SelffetchShop = {
  id: string;
  name: string;
  address: string;
  phone: string;
  business_hours: string;
  status: string;
};
type AddressFormState = {
  receiver_name: string;
  receiver_phone: string;
  region: string;
  detail: string;
  is_default: boolean;
};

const EMPTY_ADDRESS: AddressFormState = { receiver_name: "", receiver_phone: "", region: "", detail: "", is_default: false };
const EXTERNAL_PAY_METHODS = new Set(["wechat", "alipay"]);

function newRequestId(): string {
  return `mob_${Date.now()}_${Math.random().toString(36).slice(2, 10)}`;
}

export function CheckoutScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const params = useLocalSearchParams<{
    mode?: string | string[];
    product_id?: string | string[];
    sku_id?: string | string[];
    quantity?: string | string[];
  }>();
  const mode = Array.isArray(params.mode) ? params.mode[0] : params.mode ?? "cart";
  const productId = Array.isArray(params.product_id) ? params.product_id[0] : params.product_id ?? "";
  const skuId = Array.isArray(params.sku_id) ? params.sku_id[0] : params.sku_id ?? "";
  const quantity = Math.max(1, Number(Array.isArray(params.quantity) ? params.quantity[0] : params.quantity ?? 1) || 1);
  const buyNow = mode === "buy_now";
  const requestId = useRef(newRequestId());

  const [addressId, setAddressId] = useState("");
  const [couponId, setCouponId] = useState("");
  const [usePoints, setUsePoints] = useState(false);
  const [remark, setRemark] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("");
  const [deliveryMode, setDeliveryMode] = useState<"express" | "selffetch">("express");
  const [shopId, setShopId] = useState("");
  const [showAddressList, setShowAddressList] = useState(false);
  const [showAddressForm, setShowAddressForm] = useState(false);
  const [addressForm, setAddressForm] = useState<AddressFormState>(EMPTY_ADDRESS);
  const [savingAddress, setSavingAddress] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const sourceKey = buyNow ? `${productId}:${skuId}:${quantity}` : "cart";
  const sourceQuery = useQuery({
    queryKey: ["mall", "checkout-source", sourceKey],
    enabled: buyNow ? !!skuId : true,
    queryFn: async (): Promise<CheckoutSourceItem[]> => {
      if (buyNow) {
        if (!skuId) throw new Error("未找到立即购买的商品规格");
        return [{ sku_id: skuId, product_id: productId || undefined, quantity }];
      }
      const cart = await apiClient.get<MallCart>("/api/v1/mall/cart");
      return (cart.items ?? [])
        .filter((item) => item.selected && item.valid !== false)
        .map((item) => ({ sku_id: item.sku_id, product_id: item.product_id, quantity: item.quantity }));
    },
  });
  const addressesQuery = useQuery({
    queryKey: ["mall", "addresses"],
    queryFn: () => apiClient.get<{ items: MallAddress[] }>("/api/v1/mall/addresses"),
  });
  const payMethodsQuery = useQuery({
    queryKey: ["mall", "pay-methods", "order"],
    queryFn: () => apiClient.get<{ items: PayMethod[] }>("/api/v1/mall/pay-methods?scene=order"),
  });
  const pointsQuery = useQuery({
    queryKey: ["mall", "points"],
    queryFn: () => apiClient.get<{ balance: number }>("/api/v1/mall/points"),
  });
  const shopsQuery = useQuery({
    queryKey: ["mall", "selffetch-shops"],
    queryFn: () =>
      apiClient.get<{ enabled: boolean; items: SelffetchShop[] }>("/api/v1/mall/selffetch/shops"),
  });

  const sourceItems = sourceQuery.data ?? [];
  const itemsKey = useMemo(() => sourceItems.map((item) => `${item.sku_id}:${item.quantity}`).join(","), [sourceItems]);
  const pointsBalance = pointsQuery.data?.balance ?? 0;
  const previewQuery = useQuery({
    queryKey: ["mall", "checkout-preview", itemsKey, addressId, couponId, usePoints, pointsBalance, deliveryMode, shopId],
    enabled: sourceItems.length > 0 && (deliveryMode !== "selffetch" || !!shopId),
    queryFn: () => apiClient.post<CheckoutPreviewData>("/api/v1/mall/checkout/preview", {
      items: sourceItems.map((item) => ({ sku_id: item.sku_id, product_id: item.product_id, quantity: item.quantity })),
      user_coupon_id: couponId || undefined,
      points_to_use: usePoints ? pointsBalance : 0,
      address_id: addressId || undefined,
      delivery_type: deliveryMode === "selffetch" ? "selffetch" : undefined,
      selffetch_shop_id: deliveryMode === "selffetch" ? shopId : undefined,
    }),
  });
  const preview = previewQuery.data;
  const addresses = addressesQuery.data?.items ?? [];
  const selectedAddress = addresses.find((item) => item.id === addressId) ?? null;
  const previewItems = preview?.items ?? [];
  const allPhysical = previewItems.length > 0 && previewItems.every((item) => item.delivery_type === "physical");
  const needsAddress = allPhysical && preview?.delivery_type !== "selffetch";
  const selffetchEnabled = shopsQuery.data?.enabled === true;
  const shops = shopsQuery.data?.items ?? [];
  const selffetchConfigured = selffetchEnabled && shops.length > 0;
  const payMethods = payMethodsQuery.data?.items ?? [];
  const usablePayMethods = payMethods.filter((item) => item.enabled !== false && !EXTERNAL_PAY_METHODS.has(item.code));
  const hasExternalPayMethods = payMethods.some((item) => item.enabled !== false && EXTERNAL_PAY_METHODS.has(item.code));

  useEffect(() => {
    if (addressId) return;
    const initial = addresses.find((item) => item.is_default) ?? addresses[0];
    if (initial) setAddressId(initial.id);
  }, [addressId, addresses]);

  useEffect(() => {
    if (paymentMethod || !usablePayMethods.length) return;
    setPaymentMethod(usablePayMethods[0].code);
  }, [paymentMethod, usablePayMethods]);

  useEffect(() => {
    if (!shops.length) {
      setShopId("");
      return;
    }
    if (shopId && shops.some((shop) => shop.id === shopId)) return;
    const preferred = shops.find((shop) => shop.status === "on") ?? shops[0];
    setShopId(preferred.id);
  }, [shopId, shops]);

  useEffect(() => {
    if (deliveryMode === "selffetch" && !selffetchConfigured) setDeliveryMode("express");
  }, [deliveryMode, selffetchConfigured]);

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/mall");
  }

  function chooseAddress(id: string) {
    setAddressId(id);
    setShowAddressList(false);
    setError("");
    setNotice("");
  }

  function chooseCoupon(id: string) {
    setCouponId((current) => current === id ? "" : id);
    setError("");
    setNotice("");
  }

  async function saveAddress() {
    if (savingAddress) return;
    if (!addressForm.receiver_name.trim() || !addressForm.receiver_phone.trim() || !addressForm.detail.trim()) {
      setError("请填写收货人、手机号与详细地址");
      return;
    }
    setSavingAddress(true);
    setError("");
    try {
      const created = await apiClient.post<MallAddress>("/api/v1/mall/addresses", {
        receiver_name: addressForm.receiver_name.trim(),
        receiver_phone: addressForm.receiver_phone.trim(),
        region: addressForm.region.trim(),
        detail: addressForm.detail.trim(),
        is_default: addressForm.is_default,
      });
      setAddressForm(EMPTY_ADDRESS);
      setShowAddressForm(false);
      setAddressId(created.id);
      setNotice("收货地址已保存");
      await addressesQuery.refetch();
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存地址失败");
    } finally {
      setSavingAddress(false);
    }
  }

  async function submit() {
    if (submitting) return;
    if (!sourceItems.length) {
      setError("没有可结算的商品");
      return;
    }
    if (needsAddress && !addressId) {
      setError("请先选择或新增收货地址");
      return;
    }
    if (!paymentMethod) {
      setError("请选择支付方式");
      return;
    }
    if (!preview) {
      setError("结算金额尚未准备好，请稍后重试");
      return;
    }
    if (preview.delivery_type === "selffetch" && !shopId) {
      setError("请选择自提门店");
      return;
    }
    setSubmitting(true);
    setError("");
    setNotice("");
    try {
      const created = await apiClient.post<{ order: MallOrder }>("/api/v1/mall/orders", {
        items: sourceItems.map((item) => ({ sku_id: item.sku_id, product_id: item.product_id, quantity: item.quantity })),
        request_id: requestId.current,
        address_id: needsAddress ? addressId : undefined,
        delivery_type: preview.delivery_type,
        selffetch_shop_id: preview.delivery_type === "selffetch" ? shopId : undefined,
        user_coupon_id: couponId || undefined,
        points_to_use: usePoints ? pointsBalance : undefined,
        remark: remark.trim() || undefined,
        order_source: "mobile",
      });
      const orderId = created.order.id;
      try {
        await apiClient.post(`/api/v1/mall/orders/${encodeURIComponent(orderId)}/pay`, { method: paymentMethod });
      } catch (caught) {
        setError(`订单 ${created.order.order_no} 已创建，但支付未完成：${caught instanceof Error ? caught.message : "请稍后重试"}`);
        return;
      }
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["mall", "cart"] }),
        queryClient.invalidateQueries({ queryKey: ["mall", "home"] }),
        queryClient.invalidateQueries({ queryKey: ["mall", "points"] }),
        queryClient.invalidateQueries({ queryKey: ["orders"] }),
      ]);
      router.replace(`/orders/${encodeURIComponent(orderId)}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "提交订单失败");
    } finally {
      setSubmitting(false);
    }
  }

  if (sourceQuery.isPending || payMethodsQuery.isPending) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="确认订单" onBack={back} />
        <LoadingView message="正在准备结算信息…" />
      </SafeAreaView>
    );
  }

  if (!sourceItems.length) {
    return (
      <SafeAreaView style={styles.safe} edges={["top"]}>
        <PageHeader title="确认订单" onBack={back} />
        <View style={styles.emptyState}>
          <EmptyHint>{sourceQuery.isError && !buyNow ? "购物车中没有已勾选的有效商品。" : "没有可结算的商品。"}</EmptyHint>
          <AppButton title="返回商城" onPress={() => router.replace("/mall")} />
        </View>
      </SafeAreaView>
    );
  }

  const payAmount = preview?.pay_amount ?? null;
  const couponCount = preview?.coupons?.length ?? 0;
  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader
        title="确认订单"
        subtitle={preview ? `共 ${preview.items?.reduce((sum, item) => sum + item.quantity, 0) ?? 0} 件` : "正在计算金额"}
        onBack={back}
      />
      {(error || notice) ? (
        <View style={styles.bannerArea}>
          {error ? <ErrorBanner message={error} /> : null}
          {notice ? <SuccessBanner message={notice} /> : null}
        </View>
      ) : null}
      <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
        <View style={styles.card}>
          <Text style={styles.sectionTitle}>商品明细</Text>
          {(preview?.items ?? []).map((item, index) => {
            const source = productImageSource(item.image_url);
            return (
              <View key={`${item.sku_id}-${index}`} style={styles.item}>
                {source ? <Image source={source} style={styles.itemImage} /> : <View style={[styles.itemImage, styles.placeholder]}><Text style={styles.placeholderText}>商</Text></View>}
                <View style={styles.itemMain}>
                  <Text style={styles.itemTitle} numberOfLines={2}>{item.title}</Text>
                  <Text style={styles.itemSpec}>{item.sku_title || "默认规格"}</Text>
                  <View style={styles.itemFoot}>
                    <Text style={styles.itemPrice}>¥{formatMoney(item.price)}</Text>
                    <Text style={styles.itemQty}>× {item.quantity}</Text>
                  </View>
                </View>
              </View>
            );
          })}
          {previewQuery.isPending ? (
            <View style={styles.calculating}><ActivityIndicator size="small" color={colors.primary} /><Text style={styles.calculatingText}>正在试算优惠…</Text></View>
          ) : null}
          {previewQuery.isError ? (
            <ErrorBanner
              message={previewQuery.error instanceof Error ? previewQuery.error.message : "优惠试算失败，请稍后重试。"}
              onRetry={() => void previewQuery.refetch()}
            />
          ) : null}
        </View>

        {needsAddress ? (
          <View style={styles.card}>
            <View style={styles.sectionRow}>
              <Text style={styles.sectionTitle}>收货地址</Text>
              {selectedAddress ? (
                <Pressable accessibilityRole="button" accessibilityLabel="更换收货地址" onPress={() => setShowAddressList((value) => !value)}>
                  <Text style={styles.linkText}>{showAddressList ? "收起" : "更换"}</Text>
                </Pressable>
              ) : null}
            </View>
            {selectedAddress ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="当前收货地址"
                onPress={() => setShowAddressList((value) => !value)}
                style={styles.selectedAddress}
              >
                <View style={styles.addressNameRow}>
                  <Text style={styles.addressName}>{selectedAddress.receiver_name}</Text>
                  <Text style={styles.addressPhone}>{selectedAddress.receiver_phone}</Text>
                  {selectedAddress.is_default ? <Badge label="默认" tone="success" /> : null}
                </View>
                <Text style={styles.addressText}>{selectedAddress.region}{selectedAddress.detail}</Text>
              </Pressable>
            ) : (
              <Text style={styles.muted}>还没有收货地址，请新增一个。</Text>
            )}
            {showAddressList || !selectedAddress ? (
              <View style={styles.addressList}>
                {addresses.map((address) => (
                  <Pressable
                    key={address.id}
                    accessibilityRole="button"
                    accessibilityLabel={`选择地址 ${address.receiver_name} ${address.region}${address.detail}`}
                    onPress={() => chooseAddress(address.id)}
                    style={[styles.addressRow, address.id === addressId && styles.addressRowActive]}
                  >
                    <View style={styles.radioOuter}>{address.id === addressId ? <View style={styles.radioInner} /> : null}</View>
                    <View style={styles.addressRowMain}>
                      <Text style={styles.addressName}>{address.receiver_name} · {address.receiver_phone}</Text>
                      <Text style={styles.addressText}>{address.region}{address.detail}</Text>
                    </View>
                  </Pressable>
                ))}
              </View>
            ) : null}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="新增收货地址"
              onPress={() => setShowAddressForm((value) => !value)}
              style={styles.addAddressButton}
            >
              <Text style={styles.addAddressText}>{showAddressForm ? "收起地址表单" : "＋ 新增收货地址"}</Text>
            </Pressable>
            {showAddressForm ? (
              <View style={styles.addressForm}>
                <TextField
                  label="收货人"
                  onChangeText={(value) => setAddressForm((current) => ({ ...current, receiver_name: value }))}
                  placeholder="请输入收货人姓名"
                  value={addressForm.receiver_name}
                />
                <TextField
                  keyboardType="phone-pad"
                  label="手机号"
                  onChangeText={(value) => setAddressForm((current) => ({ ...current, receiver_phone: value }))}
                  placeholder="请输入手机号"
                  value={addressForm.receiver_phone}
                />
                <TextField
                  label="所在地区（选填）"
                  onChangeText={(value) => setAddressForm((current) => ({ ...current, region: value }))}
                  placeholder="省 / 市 / 区"
                  value={addressForm.region}
                />
                <TextField
                  label="详细地址"
                  multiline
                  onChangeText={(value) => setAddressForm((current) => ({ ...current, detail: value }))}
                  placeholder="街道、门牌号等"
                  value={addressForm.detail}
                />
                <Pressable
                  accessibilityRole="checkbox"
                  accessibilityLabel="设为默认地址"
                  accessibilityState={{ checked: addressForm.is_default }}
                  onPress={() => setAddressForm((current) => ({ ...current, is_default: !current.is_default }))}
                  style={styles.defaultRow}
                >
                  <View style={[styles.checkbox, addressForm.is_default && styles.checkboxChecked]}>{addressForm.is_default ? <Text style={styles.checkmark}>✓</Text> : null}</View>
                  <Text style={styles.muted}>设为默认地址</Text>
                </Pressable>
                <View style={styles.formActions}>
                  <View style={styles.flex}><AppButton title="保存地址" loading={savingAddress} onPress={() => void saveAddress()} /></View>
                  <View style={styles.flex}><AppButton title="取消" variant="secondary" disabled={savingAddress} onPress={() => setShowAddressForm(false)} /></View>
                </View>
              </View>
            ) : null}
          </View>
        ) : null}

        {allPhysical && selffetchEnabled ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>配送方式</Text>
            <View style={styles.deliveryRow}>
              {[
                { value: "express" as const, label: "快递配送" },
                { value: "selffetch" as const, label: "门店自提" },
              ].map((option) => {
                const disabled = option.value === "selffetch" && !selffetchConfigured;
                const selected = deliveryMode === option.value;
                return (
                  <Pressable
                    key={option.value}
                    accessibilityRole="radio"
                    accessibilityLabel={`配送方式 ${option.label}`}
                    accessibilityState={{ selected, disabled }}
                    disabled={disabled}
                    onPress={() => {
                      setDeliveryMode(option.value);
                      setError("");
                      setNotice("");
                    }}
                    style={[styles.deliveryChip, selected && styles.deliveryChipActive, disabled && styles.deliveryChipDisabled]}
                  >
                    <Text style={[styles.deliveryChipText, selected && styles.deliveryChipTextActive]}>
                      {option.label}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            {!selffetchConfigured ? (
              <Text style={styles.muted}>暂无可用的自提门店，当前仅支持快递配送。</Text>
            ) : deliveryMode === "selffetch" ? (
              <>
                {shops.map((shop) => (
                  <Pressable
                    key={shop.id}
                    accessibilityRole="radio"
                    accessibilityLabel={`选择自提门店 ${shop.name}`}
                    accessibilityState={{ selected: shopId === shop.id }}
                    onPress={() => {
                      setShopId(shop.id);
                      setError("");
                      setNotice("");
                    }}
                    style={[styles.shopRow, shopId === shop.id && styles.shopRowActive]}
                  >
                    <View style={styles.radioOuter}>{shopId === shop.id ? <View style={styles.radioInner} /> : null}</View>
                    <View style={styles.flex}>
                      <Text style={styles.shopName}>{shop.name}</Text>
                      <Text style={styles.muted}>{shop.address || "地址待补充"}</Text>
                      <Text style={styles.muted}>
                        {shop.business_hours ? `营业时间 ${shop.business_hours}` : ""}
                        {shop.phone ? ` · 电话 ${shop.phone}` : ""}
                      </Text>
                    </View>
                  </Pressable>
                ))}
                <Text style={styles.muted}>门店自提订单支付后，可在订单详情查看自提码并由门店核销。</Text>
              </>
            ) : (
              <Text style={styles.muted}>可选择自提门店免运费自提，下单支付后在订单详情查看自提码。</Text>
            )}
          </View>
        ) : null}

        {couponCount ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>优惠券</Text>
            <ScrollView horizontal showsHorizontalScrollIndicator={false} contentContainerStyle={styles.couponRow}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="不使用优惠券"
                onPress={() => setCouponId("")}
                style={[styles.couponChip, couponId === "" && styles.couponChipActive]}
              >
                <Text style={[styles.couponText, couponId === "" && styles.couponTextActive]}>不使用</Text>
              </Pressable>
              {(preview?.coupons ?? []).map((coupon) => (
                <Pressable
                  key={coupon.id}
                  accessibilityRole="button"
                  accessibilityLabel={`使用优惠券 ${coupon.coupon?.title ?? "优惠券"}`}
                  onPress={() => chooseCoupon(coupon.id)}
                  style={[styles.couponChip, couponId === coupon.id && styles.couponChipActive]}
                >
                  <Text style={[styles.couponText, couponId === coupon.id && styles.couponTextActive]} numberOfLines={2}>
                    {coupon.coupon?.title ?? "优惠券"}{"\n"}
                    {coupon.coupon?.type === "cash"
                      ? `满 ${formatMoney(coupon.coupon.threshold_amount)} 减 ${formatMoney(coupon.coupon.discount_amount)}`
                      : `${Number(coupon.coupon?.discount_rate ?? 0) * 10} 折`}
                  </Text>
                </Pressable>
              ))}
            </ScrollView>
          </View>
        ) : null}

        {pointsBalance > 0 ? (
          <View style={styles.card}>
            <Pressable
              accessibilityRole="checkbox"
              accessibilityLabel="使用积分抵扣"
              accessibilityState={{ checked: usePoints }}
              onPress={() => setUsePoints((value) => !value)}
              style={styles.pointsRow}
            >
              <View style={[styles.checkbox, usePoints && styles.checkboxChecked]}>{usePoints ? <Text style={styles.checkmark}>✓</Text> : null}</View>
              <View style={styles.flex}>
                <Text style={styles.pointsTitle}>使用积分抵扣</Text>
                <Text style={styles.muted}>可用 {pointsBalance} 积分{preview ? `，本单抵扣 ${preview.points_use} 积分` : ""}</Text>
              </View>
            </Pressable>
          </View>
        ) : null}

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>支付方式</Text>
          {usablePayMethods.map((method) => (
            <Pressable
              key={method.code}
              accessibilityRole="button"
              accessibilityLabel={`选择支付方式 ${method.name}`}
              onPress={() => setPaymentMethod(method.code)}
              style={[styles.payRow, paymentMethod === method.code && styles.payRowActive]}
            >
              <View style={styles.radioOuter}>{paymentMethod === method.code ? <View style={styles.radioInner} /> : null}</View>
              <View style={styles.flex}>
                <Text style={styles.payName}>{method.name}</Text>
                {method.description ? <Text style={styles.muted}>{method.description}</Text> : null}
              </View>
            </Pressable>
          ))}
          {!usablePayMethods.length ? <Text style={styles.muted}>当前没有可用的原生支付方式。</Text> : null}
          {hasExternalPayMethods ? (
            <Text style={styles.paymentHint}>微信支付 / 支付宝需接入原生支付 SDK；当前版本仅展示可选的原生可用渠道。</Text>
          ) : null}
        </View>

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>备注</Text>
          <TextField
            label="订单备注（选填）"
            multiline
            onChangeText={setRemark}
            placeholder="如有特殊配送要求可以填写"
            value={remark}
          />
        </View>

        <View style={styles.card}>
          <Text style={styles.sectionTitle}>费用明细</Text>
          <InfoRow label="商品总额" value={`¥${formatMoney(preview?.total_amount ?? 0)}`} />
          <InfoRow label="运费" value={`¥${formatMoney(preview?.shipping_fee ?? 0)}`} />
          <InfoRow label="优惠抵扣" value={`- ¥${formatMoney(preview?.discount_amount ?? 0)}`} />
          {preview && preview.points_discount > 0 ? <InfoRow label="其中积分抵扣" value={`- ¥${formatMoney(preview.points_discount)}`} /> : null}
          <View style={styles.totalRow}>
            <Text style={styles.totalLabel}>实付金额</Text>
            <Text style={styles.totalValue}>¥{payAmount === null ? "--" : formatMoney(payAmount)}</Text>
          </View>
          {addressesQuery.isError ? <ErrorBanner message="收货地址加载失败，无法结算。" onRetry={() => void addressesQuery.refetch()} /> : null}
        </View>
      </ScrollView>

      <View style={styles.bottomBar}>
        <View style={styles.bottomTotal}>
          <Text style={styles.totalLabel}>实付</Text>
          <Text style={styles.totalValue}>¥{payAmount === null ? "--" : formatMoney(payAmount)}</Text>
        </View>
        <View style={styles.submitButton}>
          <AppButton
            title="提交订单并支付"
            loading={submitting}
            disabled={!preview || submitting}
            onPress={() => void submit()}
          />
        </View>
      </View>
    </SafeAreaView>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.infoRow}>
      <Text style={styles.infoLabel}>{label}</Text>
      <Text style={styles.infoValue}>{value}</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  bannerArea: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    gap: spacing.sm,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingTop: spacing.sm,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  card: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  sectionTitle: {
    color: colors.text,
    fontSize: 15,
    fontWeight: "700",
  },
  sectionRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  item: {
    flexDirection: "row",
    gap: spacing.md,
  },
  itemImage: {
    width: 60,
    height: 60,
    borderRadius: radii.sm,
    backgroundColor: colors.subtle,
  },
  placeholder: {
    alignItems: "center",
    justifyContent: "center",
  },
  placeholderText: {
    color: colors.muted,
    fontSize: 20,
  },
  itemMain: {
    flex: 1,
    gap: 4,
  },
  itemTitle: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
    lineHeight: 20,
  },
  itemSpec: {
    color: colors.muted,
    fontSize: 12,
  },
  itemFoot: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
  },
  itemPrice: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "700",
  },
  itemQty: {
    color: colors.muted,
    fontSize: 12,
  },
  calculating: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  calculatingText: {
    color: colors.muted,
    fontSize: 12,
  },
  muted: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  linkText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  selectedAddress: {
    gap: spacing.xs,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colors.primarySoft,
  },
  addressNameRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    flexWrap: "wrap",
  },
  addressName: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
  },
  addressPhone: {
    color: colors.muted,
    fontSize: 13,
  },
  addressText: {
    color: colors.text,
    fontSize: 13,
    lineHeight: 20,
  },
  addressList: {
    gap: spacing.sm,
  },
  addressRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
    borderRadius: radii.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    padding: spacing.md,
  },
  addressRowActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  addressRowMain: {
    flex: 1,
    gap: 3,
  },
  deliveryRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  deliveryChip: {
    minHeight: 38,
    paddingHorizontal: spacing.lg,
    justifyContent: "center",
    borderRadius: radii.pill,
    borderWidth: 1,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  deliveryChipActive: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
  },
  deliveryChipDisabled: {
    opacity: 0.45,
  },
  deliveryChipText: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
  },
  deliveryChipTextActive: {
    color: colors.white,
  },
  shopRow: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
    borderRadius: radii.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    padding: spacing.md,
  },
  shopRowActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  shopName: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
  },
  radioOuter: {
    width: 20,
    height: 20,
    borderRadius: 10,
    borderWidth: 1.5,
    borderColor: "#98A2B3",
    alignItems: "center",
    justifyContent: "center",
    marginTop: 2,
  },
  radioInner: {
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: colors.primary,
  },
  addAddressButton: {
    paddingVertical: spacing.sm,
  },
  addAddressText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "700",
  },
  addressForm: {
    gap: spacing.md,
    paddingTop: spacing.sm,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  defaultRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  checkbox: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: "#98A2B3",
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
  },
  checkboxChecked: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  checkmark: {
    color: colors.white,
    fontSize: 14,
    fontWeight: "800",
    lineHeight: 16,
  },
  formActions: {
    flexDirection: "row",
    gap: spacing.md,
  },
  flex: {
    flex: 1,
  },
  couponRow: {
    gap: spacing.sm,
  },
  couponChip: {
    minWidth: 118,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  couponChipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  couponText: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  couponTextActive: {
    color: colors.primary,
    fontWeight: "700",
  },
  pointsRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
  },
  pointsTitle: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
  },
  payRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
  },
  payRowActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primarySoft,
  },
  payName: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  paymentHint: {
    color: colors.muted,
    fontSize: 11,
    lineHeight: 17,
  },
  infoRow: {
    flexDirection: "row",
    justifyContent: "space-between",
    gap: spacing.md,
  },
  infoLabel: {
    color: colors.muted,
    fontSize: 13,
  },
  infoValue: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
  },
  totalRow: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingTop: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
  },
  totalLabel: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
  },
  totalValue: {
    color: colors.danger,
    fontSize: 23,
    fontWeight: "800",
  },
  bottomBar: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    backgroundColor: colors.surface,
  },
  bottomTotal: {
    flex: 1,
    flexDirection: "row",
    alignItems: "baseline",
    gap: spacing.sm,
  },
  submitButton: {
    minWidth: 160,
  },
  emptyState: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    padding: spacing.xxl,
    gap: spacing.lg,
  },
});
