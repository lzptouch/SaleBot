import { Button, Image, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useState } from "react";

import { getOrder, submitOrderReview, uploadReviewImage } from "@/shared/api";
import type { MallOrder } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { resolveAssetUrl } from "@/shared/format";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function NewReviewPage() {
  const router = useRouter();
  const orderId = decode(router.params.order_id);
  const itemId = decode(router.params.item_id);
  const [order, setOrder] = useState<MallOrder | null>(null);
  const [rating, setRating] = useState(5);
  const [content, setContent] = useState("");
  const [images, setImages] = useState<string[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useLoad(() => {
    if (!requireLogin()) return;
    void (async () => {
      try {
        setOrder(await getOrder(orderId));
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 401) return;
        setError(cause instanceof Error ? cause.message : "订单加载失败");
      } finally {
        setLoading(false);
      }
    })();
  });

  const pickImage = async () => {
    if (busy || images.length >= 9) return;
    setBusy("image");
    setError("");
    try {
      const picked = await Taro.chooseMedia({ count: 1, mediaType: ["image"], sourceType: ["album", "camera"], sizeType: ["compressed"] });
      const file = picked.tempFiles?.[0];
      if (!file?.tempFilePath) return;
      const uploaded = await uploadReviewImage(file.tempFilePath, file.tempFilePath.split("/").pop() || "review.jpg");
      const url = uploaded.url || uploaded.file_path || "";
      if (url) setImages((current) => [...current, url].slice(0, 9));
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "评价图片上传失败");
    } finally {
      setBusy("");
    }
  };

  const submit = async () => {
    if (busy) return;
    if (!content.trim()) {
      setError("请填写评价内容");
      return;
    }
    setBusy("submit");
    setError("");
    try {
      await submitOrderReview(orderId, {
        order_item_id: itemId,
        rating,
        content: content.trim(),
        images,
      });
      void Taro.showToast({ title: "评价已提交", icon: "success" });
      setTimeout(() => void Taro.navigateBack(), 400);
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "评价提交失败");
    } finally {
      setBusy("");
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载订单商品…</Text></View>;
  const item = order?.items?.find((entry) => entry.id === itemId);
  if (!order || !item) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "订单商品不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">REVIEW</Text>
      <Text className="shop-title">评价商品</Text>
      <Text className="commerce-subtitle">{item.title} · {item.sku_title || "标准规格"}</Text>
      <Text className="section-caption">评分</Text>
      <View className="spec-list">
        {[1, 2, 3, 4, 5].map((value) => (
          <Text key={value} className={`spec-chip ${rating === value ? "is-active" : ""}`} onClick={() => setRating(value)}>{value} 分</Text>
        ))}
      </View>
      <Text className="section-caption">评价内容</Text>
      <Input className="field-input" style={{ height: "240px", paddingTop: "18px" }} value={content} maxlength={1000} placeholder="分享商品质量、使用体验或售后感受（必填）" onInput={(event) => setContent(event.detail.value)} />
      <Text className="section-caption">评价图片（选填，最多 9 张）</Text>
      <Button className="secondary-button" loading={busy === "image"} disabled={Boolean(busy) || images.length >= 9} onClick={() => void pickImage()}>
        {images.length >= 9 ? "已上传 9 张" : "上传评价图片"}
      </Button>
      {images.length ? (
        <View className="spec-list">
          {images.map((url, index) => (
            <Image key={`${url}-${index}`} src={resolveAssetUrl(url)} mode="aspectFill" style={{ width: "180px", height: "180px", borderRadius: "18px" }} />
          ))}
        </View>
      ) : null}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="primary-button" style={{ marginTop: "26px" }} loading={busy === "submit"} disabled={Boolean(busy)} onClick={() => void submit()}>提交评价</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
