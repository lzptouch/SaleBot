import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter } from "@tarojs/taro";
import { useState } from "react";

import { getHelpArticle } from "@/shared/api";
import type { HelpArticle } from "@/shared/api/types";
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

export default function HelpDetailPage() {
  const router = useRouter();
  const slug = decode(router.params.slug);
  const [article, setArticle] = useState<HelpArticle | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  useLoad(() => {
    if (!requireLogin()) return;
    if (!slug) {
      setError("缺少帮助文章标识");
      setLoading(false);
      return;
    }
    void (async () => {
      try {
        setArticle(await getHelpArticle(slug));
      } catch (cause) {
        if (cause instanceof ApiError && cause.status === 401) return;
        setError(cause instanceof Error ? cause.message : "帮助文章加载失败");
      } finally {
        setLoading(false);
      }
    })();
  });

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载…</Text></View>;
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
      <Text className="shop-eyebrow">{article.category || "HELP"}</Text>
      <Text className="shop-title">{article.title}</Text>
      {article.summary ? <Text className="commerce-subtitle">{article.summary}</Text> : null}
      <View className="card row-card">
        <Text className="address-text" style={{ color: "#334155", fontSize: "27px", lineHeight: "1.8", whiteSpace: "pre-wrap" }}>{article.content || "暂无内容"}</Text>
      </View>
      <Button className="secondary-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateTo({ url: "/pages/tickets/new/index" })}>仍需帮助，提交工单</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
