import { Text, View, WebView } from "@tarojs/components";
import { useState } from "react";
import { useRouter } from "@tarojs/taro";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

export default function ContentWebViewPage() {
  const router = useRouter();
  const url = decode(router.params.url);
  const [error] = useState(/^https?:\/\//i.test(url) ? "" : "直播间链接无效");
  if (error || !url) {
    return (
      <View style={{ padding: "40px" }}>
        <Text className="error-text">{error || "缺少直播间链接"}</Text>
      </View>
    );
  }
  return <WebView src={url} />;
}
