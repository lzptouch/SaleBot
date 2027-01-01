import { useCallback, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallCart, MallCartItem } from "@salebot/types";
import { useFocusEffect, useRouter } from "expo-router";
import { Image, Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { productImageSource } from "../../shared/media";
import { AppButton, Badge, EmptyHint, ErrorBanner, LoadingView, PageHeader, SuccessBanner } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { formatMoney } from "./format";
import { QuantityStepper } from "./components/QuantityStepper";

function CheckBox({
  checked,
  disabled = false,
  onPress,
  label,
}: {
  checked: boolean;
  disabled?: boolean;
  onPress: () => void;
  label: string;
}) {
  return (
    <Pressable
      accessibilityRole="checkbox"
      accessibilityLabel={label}
      accessibilityState={{ checked, disabled }}
      disabled={disabled}
      hitSlop={6}
      onPress={onPress}
      style={[styles.checkbox, checked && styles.checkboxChecked, disabled && styles.checkboxDisabled]}
    >
      {checked ? <Text style={styles.checkmark}>✓</Text> : null}
    </Pressable>
  );
}

export function CartScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const cartQuery = useQuery({
    queryKey: ["mall", "cart"],
    queryFn: () => apiClient.get<MallCart>("/api/v1/mall/cart"),
  });
  const cart = cartQuery.data;
  const items = cart?.items ?? [];
  const validItems = items.filter((item) => item.valid !== false);
  const invalidItems = items.filter((item) => item.valid === false);
  const allSelected = validItems.length > 0 && validItems.every((item) => item.selected);

  useFocusEffect(
    useCallback(() => {
      void queryClient.invalidateQueries({ queryKey: ["mall", "cart"] });
    }, [queryClient]),
  );

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/mall");
  }

  async function mutate(action: () => Promise<unknown>, successText = "") {
    if (busy) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
      if (successText) setNotice(successText);
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["mall", "cart"] }),
        queryClient.invalidateQueries({ queryKey: ["mall", "home"] }),
      ]);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "购物车操作失败");
    } finally {
      setBusy(false);
    }
  }

  function updateItem(item: MallCartItem, body: { quantity?: number; selected?: boolean }) {
    void mutate(() => apiClient.patch(`/api/v1/mall/cart/${encodeURIComponent(item.id)}`, body));
  }

  function checkout() {
    setError("");
    if (!validItems.some((item) => item.selected)) {
      setError("请先勾选要结算的有效商品");
      return;
    }
    router.push("/mall/checkout");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader
        title="购物车"
        subtitle={items.length ? `${items.length} 件商品` : "勾选商品后结算"}
        onBack={back}
        right={
          invalidItems.length ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="清空失效商品"
              disabled={busy}
              onPress={() => void mutate(() => apiClient.delete("/api/v1/mall/cart/invalid"), "已清空失效商品")}
              style={styles.headerButton}
            >
              <Text style={styles.headerButtonText}>清空失效</Text>
            </Pressable>
          ) : null
        }
      />
      {(error || notice) ? (
        <View style={styles.bannerArea}>
          {error ? <ErrorBanner message={error} /> : null}
          {notice ? <SuccessBanner message={notice} /> : null}
        </View>
      ) : null}
      <ScrollView
        style={styles.list}
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={cartQuery.isRefetching}
            onRefresh={() => void cartQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {cartQuery.isPending ? (
          <LoadingView message="正在加载购物车…" />
        ) : cartQuery.isError && !cart ? (
          <ErrorBanner
            message={cartQuery.error instanceof Error ? cartQuery.error.message : "购物车加载失败"}
            onRetry={() => void cartQuery.refetch()}
          />
        ) : items.length ? (
          <>
            <View style={styles.toolbar}>
              <View style={styles.selectAllRow}>
                <CheckBox
                  checked={allSelected}
                  disabled={busy || !validItems.length}
                  label="全选有效商品"
                  onPress={() => void mutate(() => apiClient.post("/api/v1/mall/cart/select-all", { selected: !allSelected }))}
                />
                <Text style={styles.selectAllText}>全选</Text>
                <Text style={styles.countText}>{validItems.length} 件可选</Text>
              </View>
              {invalidItems.length ? <Badge label={`${invalidItems.length} 件失效`} tone="danger" /> : null}
            </View>

            {items.map((item) => {
              const invalid = item.valid === false;
              const source = productImageSource(item.image_url);
              return (
                <View key={item.id} style={[styles.itemCard, invalid && styles.itemCardInvalid]}>
                  <CheckBox
                    checked={item.selected && !invalid}
                    disabled={busy || invalid}
                    label={`${invalid ? "已失效" : item.selected ? "取消选中" : "选中"} ${item.title || "商品"}`}
                    onPress={() => updateItem(item, { selected: !item.selected })}
                  />
                  {source ? (
                    <Image source={source} style={styles.itemImage} resizeMode="cover" />
                  ) : (
                    <View style={[styles.itemImage, styles.itemPlaceholder]}><Text style={styles.itemPlaceholderText}>商</Text></View>
                  )}
                  <View style={styles.itemMain}>
                    <Text style={styles.itemTitle} numberOfLines={2}>{item.title || "商品"}</Text>
                    <Text style={styles.itemSpec} numberOfLines={1}>{item.spec_text || "默认规格"}</Text>
                    {invalid ? (
                      <Badge label="已失效（下架或库存不足）" tone="danger" />
                    ) : (
                      <Text style={styles.itemPrice}>¥{formatMoney(item.price)}</Text>
                    )}
                    <View style={styles.itemActions}>
                      {!invalid ? (
                        <QuantityStepper
                          value={item.quantity}
                          max={Math.max(1, item.stock)}
                          disabled={busy}
                          onChange={(next) => updateItem(item, { quantity: next })}
                        />
                      ) : null}
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`移除 ${item.title || "商品"}`}
                        disabled={busy}
                        onPress={() => void mutate(() => apiClient.delete(`/api/v1/mall/cart/${encodeURIComponent(item.id)}`), "已移除商品")}
                        style={styles.removeButton}
                      >
                        <Text style={styles.removeText}>移除</Text>
                      </Pressable>
                    </View>
                  </View>
                </View>
              );
            })}
          </>
        ) : (
          <View style={styles.empty}>
            <Text style={styles.emptyTitle}>购物车还是空的</Text>
            <EmptyHint>去商城逛逛，把喜欢的商品加入购物车吧。</EmptyHint>
            <AppButton title="去商城逛逛" onPress={() => router.replace("/mall")} />
          </View>
        )}
      </ScrollView>

      {items.length ? (
        <View style={styles.bottomBar}>
          <View style={styles.totalBlock}>
            <Text style={styles.totalLabel}>合计</Text>
            <Text style={styles.totalValue}>¥{formatMoney(cart?.selected_amount ?? 0)}</Text>
            <Text style={styles.totalHint}>已选 {cart?.selected_count ?? 0} 件</Text>
          </View>
          <View style={styles.checkoutButton}>
            <AppButton
              title="去结算"
              disabled={busy || !validItems.some((item) => item.selected)}
              onPress={checkout}
            />
          </View>
        </View>
      ) : null}
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  list: {
    flex: 1,
  },
  headerButton: {
    minHeight: 36,
    justifyContent: "center",
    paddingHorizontal: spacing.sm,
  },
  headerButtonText: {
    color: colors.danger,
    fontSize: 12,
    fontWeight: "700",
  },
  bannerArea: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.sm,
    gap: spacing.sm,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.xxl,
    gap: spacing.md,
  },
  toolbar: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    paddingVertical: spacing.sm,
  },
  selectAllRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  selectAllText: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  countText: {
    color: colors.muted,
    fontSize: 12,
  },
  checkbox: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: "#98A2B3",
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
  },
  checkboxChecked: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  checkboxDisabled: {
    opacity: 0.35,
  },
  checkmark: {
    color: colors.white,
    fontSize: 14,
    fontWeight: "800",
    lineHeight: 16,
  },
  itemCard: {
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.md,
    padding: spacing.md,
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  itemCardInvalid: {
    opacity: 0.65,
  },
  itemImage: {
    width: 68,
    height: 68,
    borderRadius: radii.sm,
    backgroundColor: colors.subtle,
  },
  itemPlaceholder: {
    alignItems: "center",
    justifyContent: "center",
  },
  itemPlaceholderText: {
    color: colors.muted,
    fontSize: 22,
  },
  itemMain: {
    flex: 1,
    gap: 5,
    minWidth: 0,
  },
  itemTitle: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
    lineHeight: 20,
  },
  itemSpec: {
    color: colors.muted,
    fontSize: 12,
  },
  itemPrice: {
    color: colors.danger,
    fontSize: 15,
    fontWeight: "800",
  },
  itemActions: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    marginTop: 2,
  },
  removeButton: {
    paddingVertical: 6,
    paddingHorizontal: 4,
  },
  removeText: {
    color: colors.danger,
    fontSize: 12,
    fontWeight: "600",
  },
  bottomBar: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    backgroundColor: colors.surface,
  },
  totalBlock: {
    flex: 1,
    flexDirection: "row",
    alignItems: "baseline",
    flexWrap: "wrap",
    gap: 4,
  },
  totalLabel: {
    color: colors.text,
    fontSize: 13,
  },
  totalValue: {
    color: colors.danger,
    fontSize: 21,
    fontWeight: "800",
  },
  totalHint: {
    color: colors.muted,
    fontSize: 11,
    flexBasis: "100%",
  },
  checkoutButton: {
    minWidth: 116,
  },
  empty: {
    alignItems: "center",
    paddingVertical: spacing.xxl,
    gap: spacing.md,
  },
  emptyTitle: {
    color: colors.text,
    fontSize: 18,
    fontWeight: "700",
  },
});
