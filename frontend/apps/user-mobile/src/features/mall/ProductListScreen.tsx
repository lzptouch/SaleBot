import { useEffect, useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import type { MallProduct } from "@salebot/types";
import { useLocalSearchParams, useRouter } from "expo-router";
import {
  ActivityIndicator,
  FlatList,
  Pressable,
  RefreshControl,
  StyleSheet,
  Text,
  View,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { AppButton, EmptyHint, ErrorBanner, LoadingView, PageHeader, TextField } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import { ProductCard } from "./components/ProductCard";

type PagedProducts = { items: MallProduct[]; total: number; page: number; page_size: number };
const SORTS = [
  { value: "default", label: "综合" },
  { value: "sales", label: "销量" },
  { value: "price_asc", label: "价格升序" },
  { value: "price_desc", label: "价格降序" },
  { value: "newest", label: "最新" },
];

export function ProductListScreen() {
  const router = useRouter();
  const params = useLocalSearchParams<{ q?: string | string[]; category?: string | string[] }>();
  const initialCategory = Array.isArray(params.category) ? params.category[0] : params.category ?? "";
  const initialQuery = Array.isArray(params.q) ? params.q[0] : params.q ?? "";
  const [keyword, setKeyword] = useState(initialQuery);
  const [query, setQuery] = useState(initialQuery);
  const [category, setCategory] = useState(initialCategory);
  const [sort, setSort] = useState("default");

  useEffect(() => {
    setCategory(initialCategory);
  }, [initialCategory]);

  const products = useInfiniteQuery({
    queryKey: ["mall", "products", query, category, sort],
    initialPageParam: 1,
    queryFn: ({ pageParam }) =>
      apiClient.get<PagedProducts>(
        `/api/v1/mall/products?q=${encodeURIComponent(query)}&category=${encodeURIComponent(category)}&sort=${sort}&page=${pageParam}&page_size=12`,
      ),
    getNextPageParam: (lastPage) =>
      lastPage.page * lastPage.page_size < lastPage.total ? lastPage.page + 1 : undefined,
  });
  const items = products.data?.pages.flatMap((page) => page.items) ?? [];
  const total = products.data?.pages[0]?.total ?? 0;

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/mall");
  }

  function search() {
    setQuery(keyword.trim());
    if (keyword.trim() === query) void products.refetch();
  }

  function clearAll() {
    setKeyword("");
    setQuery("");
    setCategory("");
    setSort("default");
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title={category ? category : "全部商品"}
        subtitle={total ? `共 ${total} 件商品` : "搜索并浏览商品"}
        onBack={back}
      />
      <FlatList
        data={items}
        numColumns={2}
        keyExtractor={(item) => item.id}
        style={styles.list}
        contentContainerStyle={styles.content}
        keyboardShouldPersistTaps="handled"
        columnWrapperStyle={styles.column}
        refreshControl={
          <RefreshControl
            refreshing={products.isRefetching && !products.isFetchingNextPage}
            onRefresh={() => void products.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
        ListHeaderComponent={
          <View style={styles.headerArea}>
            <View style={styles.searchCard}>
              <TextField
                label="搜索商品"
                onChangeText={setKeyword}
                onSubmitEditing={search}
                placeholder="商品名、品牌或关键词"
                returnKeyType="search"
                value={keyword}
              />
              <View style={styles.searchButtons}>
                <View style={styles.flex}><AppButton title="搜索" onPress={search} /></View>
                <View style={styles.flex}><AppButton title="清空" variant="secondary" onPress={clearAll} /></View>
              </View>
            </View>
            {category ? (
              <View style={styles.filterLine}>
                <Text style={styles.filterLabel}>当前分类</Text>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`清除分类 ${category}`}
                  onPress={() => setCategory("")}
                  style={styles.filterChip}
                >
                  <Text style={styles.filterChipText}>{category} ×</Text>
                </Pressable>
              </View>
            ) : null}
            <View style={styles.sortRow}>
              {SORTS.map((option) => (
                <Pressable
                  key={option.value}
                  accessibilityRole="button"
                  accessibilityLabel={`按${option.label}排序`}
                  accessibilityState={{ selected: sort === option.value }}
                  onPress={() => setSort(option.value)}
                  style={[styles.sortChip, sort === option.value && styles.sortChipActive]}
                >
                  <Text style={[styles.sortText, sort === option.value && styles.sortTextActive]}>{option.label}</Text>
                </Pressable>
              ))}
            </View>
          </View>
        }
        ListEmptyComponent={
          products.isPending ? (
            <LoadingView message="正在加载商品…" />
          ) : products.isError ? (
            <ErrorBanner
              message={products.error instanceof Error ? products.error.message : "商品加载失败"}
              onRetry={() => void products.refetch()}
            />
          ) : (
            <View style={styles.empty}><EmptyHint>没有找到符合条件的商品，换个关键词试试。</EmptyHint></View>
          )
        }
        ListFooterComponent={
          products.hasNextPage ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="加载更多商品"
              disabled={products.isFetchingNextPage}
              onPress={() => void products.fetchNextPage()}
              style={styles.moreButton}
            >
              {products.isFetchingNextPage ? (
                <ActivityIndicator size="small" color={colors.primary} />
              ) : (
                <Text style={styles.moreText}>加载更多</Text>
              )}
            </Pressable>
          ) : undefined
        }
        renderItem={({ item }) => (
          <ProductCard
            product={item}
            onPress={() => router.push(`/mall/product/${encodeURIComponent(item.id)}`)}
            style={styles.card}
          />
        )}
      />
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
  flex: {
    flex: 1,
  },
  content: {
    paddingHorizontal: spacing.lg,
    paddingBottom: spacing.xxl,
  },
  headerArea: {
    gap: spacing.md,
    paddingBottom: spacing.md,
  },
  searchCard: {
    borderRadius: radii.lg,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
    padding: spacing.lg,
    gap: spacing.md,
  },
  searchButtons: {
    flexDirection: "row",
    gap: spacing.md,
  },
  filterLine: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
  },
  filterLabel: {
    color: colors.muted,
    fontSize: 12,
  },
  filterChip: {
    paddingHorizontal: spacing.md,
    paddingVertical: 5,
    borderRadius: radii.pill,
    backgroundColor: colors.primarySoft,
  },
  filterChipText: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "700",
  },
  sortRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  sortChip: {
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderRadius: radii.pill,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  sortChipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  sortText: {
    color: colors.muted,
    fontSize: 12,
    fontWeight: "600",
  },
  sortTextActive: {
    color: colors.white,
  },
  column: {
    gap: spacing.md,
    marginBottom: spacing.md,
  },
  card: {
    flex: 1,
  },
  empty: {
    alignItems: "center",
    paddingVertical: spacing.xxl,
  },
  moreButton: {
    minHeight: 44,
    alignItems: "center",
    justifyContent: "center",
  },
  moreText: {
    color: colors.primary,
    fontSize: 14,
    fontWeight: "700",
  },
});
