import { Link, Stack } from "expo-router";
import { StyleSheet, Text, View } from "react-native";

import { colors, spacing } from "../src/shared/ui/theme";

export default function NotFoundRoute() {
  return (
    <>
      <Stack.Screen options={{ title: "页面不存在" }} />
      <View style={styles.screen}>
        <Text style={styles.title}>页面不存在</Text>
        <Text style={styles.description}>这个链接可能已失效，返回首页继续使用 SaleBot。</Text>
        <Link href="/" style={styles.link}>返回首页</Link>
      </View>
    </>
  );
}

const styles = StyleSheet.create({
  screen: {
    flex: 1,
    backgroundColor: colors.background,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: spacing.xxl,
    gap: spacing.md,
  },
  title: {
    color: colors.text,
    fontSize: 24,
    fontWeight: "800",
  },
  description: {
    color: colors.muted,
    fontSize: 14,
    lineHeight: 22,
    textAlign: "center",
  },
  link: {
    color: colors.primary,
    fontSize: 16,
    fontWeight: "700",
    marginTop: spacing.md,
  },
});
