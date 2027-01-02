import { Button, Image, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useState } from "react";

import { getArticle } from "@/shared/api";
import type { ContentArticle } from "@/shared/api/types";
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

export default function ArticlePage() {
  const router = useRouter();
  const articleId = decode(router.params.id);
  const [article, setArticle] = useState<ContentArticle | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useLoad(() => {
    if (!requireLogin()) return;
    if (!articleId) {
      setError("缺少文章编号");
      setLoading(false);
      return;
    }
    void (async () => {
      try {
        setArticle(await getArticle(articleId));
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 401) return;
        setError(cause instanceof Error ? cause.message : "文章加载失败");
      } finally {
        setLoading(false);
      }
    })();
  });

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载文章…</Text></View>;
  if (!article) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "文章不存在"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">{article.category || "ARTICLE"}</Text>
      <Text className="shop-title">{article.title}</Text>
      {article.cover_url ? <Image src={resolveAssetUrl(article.cover_url)} mode="widthFix" style={{ width: "100%", marginTop: "24px", borderRadius: "24px" }} /> : null}
      <View className="card row-card">
        <Text className="address-text" style={{ color: "#334155", fontSize: "27px", lineHeight: "1.85", whiteSpace: "pre-wrap" }}>{article.content || "暂无内容"}</Text>
      </View>
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
