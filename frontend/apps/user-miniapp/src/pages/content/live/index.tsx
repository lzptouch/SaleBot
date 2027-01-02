import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useState } from "react";

import { getLiveRoom } from "@/shared/api";
import type { LiveRoom } from "@/shared/api/types";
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

export default function LivePage() {
  const router = useRouter();
  const roomId = decode(router.params.id);
  const [room, setRoom] = useState<LiveRoom | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useLoad(() => {
    if (!requireLogin()) return;
    void (async () => {
      try {
        setRoom(await getLiveRoom(roomId));
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 401) return;
        setError(cause instanceof Error ? cause.message : "直播间加载失败");
      } finally {
        setLoading(false);
      }
    })();
  });

  const copy = () => {
    if (!room?.room_url) return;
    void Taro.setClipboardData({ data: room.room_url });
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载直播间…</Text></View>;
  if (!room) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "直播间不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">LIVE</Text>
      <Text className="shop-title">{room.title}</Text>
      <Text className="commerce-subtitle">{room.anchor_name ? `主播：${room.anchor_name} · ` : ""}状态：{room.status}</Text>
      {room.cover_url ? <Image src={resolveAssetUrl(room.cover_url)} mode="widthFix" style={{ width: "100%", marginTop: "24px", borderRadius: "24px" }} /> : null}
      {room.room_url ? (
        <>
          <Button
            className="primary-button"
            style={{ marginTop: "24px" }}
            onClick={() => void Taro.navigateTo({ url: `/pages/content/webview/index?url=${encodeURIComponent(room.room_url || "")}` })}
          >
            打开直播间
          </Button>
          <Button className="secondary-button" style={{ marginTop: "16px" }} onClick={copy}>复制直播间链接</Button>
        </>
      ) : (
        <View className="card shop-notice"><Text>该直播间尚未配置外部直播源，当前仅展示预告信息。</Text></View>
      )}
      {(room.products || []).length ? (
        <>
          <Text className="section-caption">关联商品</Text>
          <View className="card">
            {(room.products || []).map((product) => (
              <View key={product.id} className="order-item-row" style={{ padding: "18px 24px" }} onClick={() => void Taro.navigateTo({ url: `/pages/product/index?id=${encodeURIComponent(product.id)}` })}>
                <Text className="order-item-title">{product.title}</Text>
                <Text>{formatPrice(product.price)}</Text>
              </View>
            ))}
          </View>
        </>
      ) : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
