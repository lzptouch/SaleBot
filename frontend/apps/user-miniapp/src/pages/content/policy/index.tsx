import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useState } from "react";

import { getContentPolicy } from "@/shared/api";
import type { ContentPolicy } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function PolicyPage() {
  const router = useRouter();
  const type = decode(router.params.type) || "privacy";
  const [policy, setPolicy] = useState<ContentPolicy | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useLoad(() => {
    if (!requireLogin()) return;
    void (async () => {
      try {
        setPolicy(await getContentPolicy(type));
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 401) return;
        setError(cause instanceof Error ? cause.message : "政策加载失败");
      } finally {
        setLoading(false);
      }
    })();
  });

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载政策…</Text></View>;
  if (!policy) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "政策内容不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-title">{policy.title}</Text>
      <View className="card row-card">
        <Text className="address-text" style={{ color: "#334155", fontSize: "27px", lineHeight: "1.85", whiteSpace: "pre-wrap" }}>{policy.content}</Text>
      </View>
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
