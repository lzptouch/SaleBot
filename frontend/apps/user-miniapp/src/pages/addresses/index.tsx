import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getAddresses, saveAddress } from "@/shared/api";
import type { MallAddress } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";

const EMPTY = { receiver_name: "", receiver_phone: "", region: "", detail: "", is_default: false };

export default function AddressesPage() {
  const [items, setItems] = useState<MallAddress[]>([]);
  const [form, setForm] = useState(EMPTY);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setItems((await getAddresses()).items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "地址加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const submit = async () => {
    if (busy) return;
    if (!form.receiver_name.trim() || !form.receiver_phone.trim() || !form.detail.trim()) {
      setError("请填写收货人、手机号和详细地址");
      return;
    }
    setBusy(true);
    setError("");
    try {
      await saveAddress({
        receiver_name: form.receiver_name.trim(),
        receiver_phone: form.receiver_phone.trim(),
        region: form.region.trim(),
        detail: form.detail.trim(),
        is_default: form.is_default || items.length === 0,
      });
      setForm(EMPTY);
      await load();
      void Taro.showToast({ title: "地址已保存", icon: "success" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "地址保存失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">ADDRESSES</Text>
      <Text className="shop-title">收货地址</Text>
      <Text className="commerce-subtitle">拼团、砍价和普通订单都会使用这里的默认收货地址</Text>
      {loading ? (
        <View className="loading-box"><Text>正在加载地址…</Text></View>
      ) : (
        <>
          {items.length ? (
            <View className="card" style={{ marginTop: "24px", overflow: "hidden" }}>
              {items.map((address) => (
                <View key={address.id} className="line-item">
                  <View className="line-main">
                    <Text className="address-name">{address.receiver_name} {address.receiver_phone} {address.is_default ? "默认" : ""}</Text>
                    <Text className="address-text">{address.region}{address.detail}</Text>
                  </View>
                </View>
              ))}
            </View>
          ) : <View className="card shop-notice" style={{ marginTop: "24px" }}><Text>还没有收货地址</Text></View>}

          <Text className="section-caption">新增地址</Text>
          <View className="card row-card" style={{ marginTop: 0 }}>
            <Text className="field-label">收货人</Text>
            <Input className="field-input" value={form.receiver_name} placeholder="姓名" onInput={(event) => setForm((value) => ({ ...value, receiver_name: event.detail.value }))} />
            <Text className="field-label" style={{ marginTop: "16px" }}>手机号</Text>
            <Input className="field-input" type="number" value={form.receiver_phone} placeholder="手机号" onInput={(event) => setForm((value) => ({ ...value, receiver_phone: event.detail.value }))} />
            <Text className="field-label" style={{ marginTop: "16px" }}>省市区</Text>
            <Input className="field-input" value={form.region} placeholder="省 / 市 / 区" onInput={(event) => setForm((value) => ({ ...value, region: event.detail.value }))} />
            <Text className="field-label" style={{ marginTop: "16px" }}>详细地址</Text>
            <Input className="field-input" value={form.detail} placeholder="街道、门牌号" onInput={(event) => setForm((value) => ({ ...value, detail: event.detail.value }))} />
            <Button className="ghost-button" style={{ marginTop: "20px" }} onClick={() => setForm((value) => ({ ...value, is_default: !value.is_default }))}>
              {form.is_default || items.length === 0 ? "将设为默认地址" : "设为默认地址"}
            </Button>
            <Button className="primary-button" style={{ marginTop: "16px" }} loading={busy} disabled={busy} onClick={() => void submit()}>保存地址</Button>
          </View>
        </>
      )}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
