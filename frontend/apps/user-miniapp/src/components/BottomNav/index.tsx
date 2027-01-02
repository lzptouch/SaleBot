import { Text, View } from "@tarojs/components";
import Taro from "@tarojs/taro";

import "./index.scss";

type NavKey = "mall" | "messages" | "profile";

const ITEMS: Array<{ key: NavKey; label: string; glyph: string; url: string }> = [
  { key: "mall", label: "商城", glyph: "商", url: "/pages/mall/index" },
  { key: "messages", label: "消息", glyph: "讯", url: "/pages/messages/index" },
  { key: "profile", label: "我的", glyph: "我", url: "/pages/profile/index" },
];

export function BottomNav({ active }: { active: NavKey }) {
  const go = (item: (typeof ITEMS)[number]) => {
    if (item.key === active) return;
    void Taro.redirectTo({ url: item.url });
  };

  return (
    <View className="bottom-nav">
      {ITEMS.map((item) => (
        <View
          key={item.key}
          className={`bottom-nav__item ${item.key === active ? "is-active" : ""}`}
          onClick={() => go(item)}
        >
          <View className="bottom-nav__glyph">
            <Text>{item.glyph}</Text>
          </View>
          <Text className="bottom-nav__label">{item.label}</Text>
        </View>
      ))}
    </View>
  );
}
