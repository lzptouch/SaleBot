import { Button, Image, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useState } from "react";

import { createRefundRequest, getOrder, uploadReviewImage } from "@/shared/api";
import type { MallOrder } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice, resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function AfterSaleApplyPage() {
  const router = useRouter();
  const orderId = decode(router.params.order_id);
  const [order, setOrder] = useState<MallOrder | null>(null);
  const [itemId, setItemId] = useState("");
  const [type, setType] = useState<"refund_only" | "return_refund">("refund_only");
  const [amount, setAmount] = useState("");
  const [reason, setReason] = useState("");
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [images, setImages] = useState<string[]>([]);
  const [imageBusy, setImageBusy] = useState(false);
  const [error, setError] = useState("");

  useLoad(async () => {
    if (!requireLogin()) return;
    if (!orderId) {
      setError("缺少订单编号");
      setLoading(false);
      return;
    }
    try {
      const detail = await getOrder(orderId);
      setOrder(detail);
      const first = detail.items?.[0];
      if (first) {
        setItemId(first.id);
        setAmount(String(first.subtotal));
      }
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "订单加载失败");
    } finally {
      setLoading(false);
    }
  });

  const selectItem = (id: string, subtotal: number) => {
    setItemId(id);
    setAmount(String(subtotal));
  };

  const pickImage = async () => {
    if (imageBusy || images.length >= 9) return;
    setImageBusy(true);
    setError("");
    try {
      const picked = await Taro.chooseMedia({
        count: 1,
        mediaType: ["image"],
        sourceType: ["album", "camera"],
        sizeType: ["compressed"],
      });
      const file = picked.tempFiles?.[0];
      if (!file?.tempFilePath) return;
      const uploaded = await uploadReviewImage(file.tempFilePath, file.tempFilePath.split("/").pop() || "evidence.jpg");
      const url = uploaded.url || uploaded.file_path || "";
      if (url) setImages((current) => [...current, url].slice(0, 9));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "凭证图片上传失败");
    } finally {
      setImageBusy(false);
    }
  };

  const submit = async () => {
    if (submitting) return;
    if (!order || !itemId) {
      setError("请选择售后商品");
      return;
    }
    const numericAmount = Number(amount);
    if (!Number.isFinite(numericAmount) || numericAmount <= 0) {
      setError("请输入正确的退款金额");
      return;
    }
    if (!reason.trim()) {
      setError("请填写售后原因");
      return;
    }
    setSubmitting(true);
    setError("");
    try {
      const created = await createRefundRequest(order.id, {
        order_item_id: itemId,
        type,
        amount: numericAmount,
        reason: reason.trim(),
        quantity: 1,
        evidence_images: images,
      });
      void Taro.redirectTo({ url: `/pages/after-sales/detail/index?id=${encodeURIComponent(created.id)}` });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "售后申请提交失败");
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在准备售后申请…</Text></View>;
  if (!order) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "订单不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">APPLY</Text>
      <Text className="shop-title">申请售后</Text>
      <Text className="commerce-subtitle">仅退款或退货退款，金额与数量受服务端可退余额校验</Text>
      <Text className="section-caption">选择商品</Text>
      <View className="card" style={{ overflow: "hidden" }}>
        {(order.items || []).map((item) => (
          <View key={item.id} className={`line-item ${item.id === itemId ? "is-selected" : ""}`} onClick={() => selectItem(item.id, item.subtotal)}>
            <View className={`cart-check ${item.id === itemId ? "is-selected" : ""}`}><Text>{item.id === itemId ? "✓" : ""}</Text></View>
            <View className="line-main">
              <Text className="line-title">{item.title}</Text>
              <Text className="line-spec">{item.sku_title || "标准规格"} × {item.quantity}</Text>
              <Text className="line-price">{formatPrice(item.subtotal)}</Text>
            </View>
          </View>
        ))}
      </View>

      <Text className="section-caption">售后类型</Text>
      <View className="spec-list">
        <Text className={`spec-chip ${type === "refund_only" ? "is-active" : ""}`} onClick={() => setType("refund_only")}>仅退款</Text>
        <Text className={`spec-chip ${type === "return_refund" ? "is-active" : ""}`} onClick={() => setType("return_refund")}>退货退款</Text>
      </View>
      <Text className="section-caption">退款金额</Text>
      <Input className="field-input" type="digit" value={amount} placeholder="退款金额" onInput={(event) => setAmount(event.detail.value)} />
      <Text className="section-caption">售后原因</Text>
      <Input className="field-input" value={reason} placeholder="例如：商品破损、少件、不想要了" onInput={(event) => setReason(event.detail.value)} />
      <Text className="section-caption">凭证图片（选填，最多 9 张）</Text>
      <Button className="secondary-button" loading={imageBusy} disabled={imageBusy || images.length >= 9} onClick={() => void pickImage()}>
        {images.length >= 9 ? "已上传 9 张" : "上传凭证图片"}
      </Button>
      {images.length ? (
        <View className="spec-list">
          {images.map((url, index) => (
            <Image key={`${url}-${index}`} src={resolveAssetUrl(url)} mode="aspectFill" style={{ width: "180px", height: "180px", borderRadius: "18px" }} />
          ))}
        </View>
      ) : null}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="primary-button" style={{ marginTop: "28px" }} loading={submitting} disabled={submitting || !itemId} onClick={() => void submit()}>
        提交售后申请
      </Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
      <Text className="auth-note">请如实填写退款金额与原因；平台会根据凭证和订单状态审核。</Text>
    </View>
  );
}
