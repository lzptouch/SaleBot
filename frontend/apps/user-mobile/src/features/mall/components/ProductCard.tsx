import type { MallProduct } from "@salebot/types";
import { Image, Pressable, StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import { productImageSource } from "../../../shared/media";
import { colors, radii, spacing } from "../../../shared/ui/theme";
import { formatMoney } from "../format";

export function ProductCard({
  product,
  onPress,
  style,
}: {
  product: MallProduct;
  onPress: () => void;
  style?: StyleProp<ViewStyle>;
}) {
  const image = productImageSource(product.image_url || product.gallery?.[0]);
  const price = Number(product.min_price ?? product.price ?? 0);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`查看商品 ${product.title}`}
      onPress={onPress}
      style={({ pressed }) => [styles.card, pressed && styles.cardPressed, style]}
    >
      <View style={styles.imageWrap}>
        {image ? <Image source={image} style={styles.image} resizeMode="cover" /> : <Text style={styles.placeholder}>商</Text>}
        {product.is_best ? <Text style={styles.badge}>热销</Text> : null}
      </View>
      <View style={styles.body}>
        <Text style={styles.title} numberOfLines={2}>{product.title}</Text>
        {product.subtitle ? <Text style={styles.subtitle} numberOfLines={1}>{product.subtitle}</Text> : null}
        <View style={styles.priceRow}>
          <Text style={styles.price}>¥{formatMoney(price)}</Text>
          <Text style={styles.sales}>已售 {product.sales ?? 0}</Text>
        </View>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flex: 1,
    borderRadius: radii.lg,
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    overflow: "hidden",
  },
  cardPressed: {
    opacity: 0.8,
  },
  imageWrap: {
    width: "100%",
    aspectRatio: 4 / 3,
    backgroundColor: colors.subtle,
    alignItems: "center",
    justifyContent: "center",
  },
  image: {
    width: "100%",
    height: "100%",
  },
  placeholder: {
    color: colors.muted,
    fontSize: 28,
    fontWeight: "700",
  },
  badge: {
    position: "absolute",
    left: spacing.sm,
    top: spacing.sm,
    paddingHorizontal: 6,
    paddingVertical: 3,
    borderRadius: radii.sm,
    backgroundColor: colors.danger,
    color: colors.white,
    fontSize: 10,
    fontWeight: "700",
    overflow: "hidden",
  },
  body: {
    padding: spacing.md,
    gap: 4,
  },
  title: {
    color: colors.text,
    fontSize: 14,
    lineHeight: 20,
    fontWeight: "700",
    minHeight: 40,
  },
  subtitle: {
    color: colors.muted,
    fontSize: 11,
  },
  priceRow: {
    flexDirection: "row",
    alignItems: "baseline",
    justifyContent: "space-between",
    marginTop: 2,
  },
  price: {
    color: colors.danger,
    fontSize: 17,
    fontWeight: "800",
  },
  sales: {
    color: colors.muted,
    fontSize: 10,
  },
});
