import { Redirect, Tabs } from "expo-router";
import { StyleSheet, Text, type ColorValue } from "react-native";

import { useAuth } from "../../src/shared/auth/AuthProvider";
import { useRealtime } from "../../src/shared/realtime/RealtimeProvider";
import { LoadingScreen } from "../../src/shared/ui/components";
import { colors } from "../../src/shared/ui/theme";

function TabGlyph({ glyph, color }: { glyph: string; color: ColorValue }) {
  return <Text style={[styles.glyph, { color }]}>{glyph}</Text>;
}

export default function TabsLayout() {
  const { status } = useAuth();
  const { summary } = useRealtime();
  const totalUnread = summary?.total_unread ?? 0;

  if (status === "loading") return <LoadingScreen message="正在恢复登录状态…" />;
  if (status === "error") return <Redirect href="/" />;
  if (status !== "authenticated") return <Redirect href="/login" />;

  return (
    <Tabs
      screenOptions={{
        headerShown: false,
        tabBarActiveTintColor: colors.primary,
        tabBarInactiveTintColor: colors.muted,
        tabBarLabelStyle: styles.tabLabel,
        tabBarStyle: styles.tabBar,
        sceneStyle: { backgroundColor: colors.background },
      }}
    >
      <Tabs.Screen
        name="index"
        options={{
          title: "商城",
          tabBarIcon: ({ color }) => <TabGlyph glyph="购" color={color} />,
        }}
      />
      <Tabs.Screen
        name="messages"
        options={{
          title: "消息",
          tabBarIcon: ({ color }) => <TabGlyph glyph="讯" color={color} />,
          tabBarBadge: totalUnread > 0 ? (totalUnread > 99 ? "99+" : totalUnread) : undefined,
          tabBarBadgeStyle: styles.badge,
        }}
      />
      <Tabs.Screen
        name="mall"
        options={{
          href: null,
        }}
      />
      <Tabs.Screen
        name="profile"
        options={{
          title: "我的",
          tabBarIcon: ({ color }) => <TabGlyph glyph="我" color={color} />,
        }}
      />
    </Tabs>
  );
}

const styles = StyleSheet.create({
  tabBar: {
    backgroundColor: colors.surface,
    borderTopColor: "#e7eef7",
    borderTopWidth: 1,
    height: 64,
    paddingTop: 6,
    paddingBottom: 8,
    shadowColor: "#0f172a",
    shadowOpacity: 0.06,
    shadowRadius: 12,
    shadowOffset: { width: 0, height: -4 },
    elevation: 12,
  },
  tabLabel: {
    fontSize: 12,
    fontWeight: "600",
  },
  glyph: {
    fontSize: 15,
    fontWeight: "800",
  },
  badge: {
    backgroundColor: colors.primary,
    color: colors.white,
    fontSize: 9,
    fontWeight: "700",
    minWidth: 17,
    height: 17,
    lineHeight: 16,
    paddingHorizontal: 4,
    borderRadius: 9,
    top: 3,
    right: -8,
    transform: [{ translateX: 12 }, { translateY: -2 }],
  },
});
