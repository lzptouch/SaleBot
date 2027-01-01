import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MallAddress } from "@salebot/types";
import { useRouter } from "expo-router";
import { Pressable, RefreshControl, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import {
  AppButton,
  Badge,
  EmptyHint,
  ErrorBanner,
  LoadingView,
  PageHeader,
  SuccessBanner,
  TextField,
} from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";

type AddressFormState = {
  receiver_name: string;
  receiver_phone: string;
  region: string;
  detail: string;
  is_default: boolean;
};

const EMPTY_FORM: AddressFormState = {
  receiver_name: "",
  receiver_phone: "",
  region: "",
  detail: "",
  is_default: false,
};

export function AddressListScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [formOpen, setFormOpen] = useState(false);
  const [editingId, setEditingId] = useState("");
  const [form, setForm] = useState<AddressFormState>(EMPTY_FORM);
  const [saving, setSaving] = useState(false);
  const [deletingId, setDeletingId] = useState("");
  const [defaultingId, setDefaultingId] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const addressesQuery = useQuery({
    queryKey: ["addresses"],
    queryFn: () => apiClient.get<{ items: MallAddress[] }>("/api/v1/mall/addresses"),
  });
  const addresses = addressesQuery.data?.items ?? [];
  const busy = saving || !!deletingId || !!defaultingId;

  function openCreate() {
    setError("");
    setNotice("");
    setEditingId("");
    setForm(EMPTY_FORM);
    setFormOpen(true);
  }

  function openEdit(address: MallAddress) {
    setError("");
    setNotice("");
    setEditingId(address.id);
    setForm({
      receiver_name: address.receiver_name,
      receiver_phone: address.receiver_phone,
      region: address.region || "",
      detail: address.detail,
      is_default: address.is_default,
    });
    setFormOpen(true);
  }

  function closeForm() {
    setFormOpen(false);
    setEditingId("");
    setForm(EMPTY_FORM);
  }

  async function saveAddress() {
    if (busy) return;
    setError("");
    setNotice("");
    const payload = {
      receiver_name: form.receiver_name.trim(),
      receiver_phone: form.receiver_phone.trim(),
      region: form.region.trim(),
      detail: form.detail.trim(),
      is_default: form.is_default,
    };
    if (!payload.receiver_name || !payload.receiver_phone || !payload.detail) {
      setError("请填写收货人、手机号与详细地址");
      return;
    }
    setSaving(true);
    try {
      if (editingId) {
        await apiClient.patch<MallAddress>(`/api/v1/mall/addresses/${encodeURIComponent(editingId)}`, payload);
      } else {
        await apiClient.post<MallAddress>("/api/v1/mall/addresses", payload);
      }
      setNotice(editingId ? "收货地址已更新" : "收货地址已新增");
      closeForm();
      await queryClient.invalidateQueries({ queryKey: ["addresses"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "保存收货地址失败");
    } finally {
      setSaving(false);
    }
  }

  async function removeAddress(addressId: string) {
    if (busy) return;
    setError("");
    setNotice("");
    setDeletingId(addressId);
    try {
      await apiClient.delete(`/api/v1/mall/addresses/${encodeURIComponent(addressId)}`);
      setConfirmDeleteId("");
      setNotice("收货地址已删除");
      if (editingId === addressId) closeForm();
      await queryClient.invalidateQueries({ queryKey: ["addresses"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "删除收货地址失败");
    } finally {
      setDeletingId("");
    }
  }

  async function setDefault(address: MallAddress) {
    if (busy) return;
    setError("");
    setNotice("");
    setDefaultingId(address.id);
    try {
      // 后端按完整地址保存；仅切换默认地址时一并提交原字段，避免地区被清空。
      await apiClient.patch<MallAddress>(`/api/v1/mall/addresses/${encodeURIComponent(address.id)}`, {
        receiver_name: address.receiver_name,
        receiver_phone: address.receiver_phone,
        region: address.region || "",
        detail: address.detail,
        is_default: true,
      });
      setNotice("已设为默认收货地址");
      await queryClient.invalidateQueries({ queryKey: ["addresses"] });
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "设置默认地址失败");
    } finally {
      setDefaultingId("");
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top"]}>
      <PageHeader
        title="收货地址"
        subtitle="最多保存 20 条地址"
        onBack={() => {
          if (router.canGoBack()) router.back();
          else router.replace("/(tabs)/profile");
        }}
      />
      <ScrollView
        contentContainerStyle={styles.content}
        refreshControl={
          <RefreshControl
            refreshing={addressesQuery.isRefetching}
            onRefresh={() => void addressesQuery.refetch()}
            tintColor={colors.primary}
            colors={[colors.primary]}
          />
        }
      >
        {!formOpen ? (
          <AppButton title="＋ 新增收货地址" disabled={busy} onPress={openCreate} />
        ) : null}
        {error ? <ErrorBanner message={error} /> : null}
        {notice ? <SuccessBanner message={notice} /> : null}

        {formOpen ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>{editingId ? "编辑收货地址" : "新增收货地址"}</Text>
            <TextField
              label="收货人"
              placeholder="请输入收货人姓名"
              value={form.receiver_name}
              onChangeText={(value) => setForm((current) => ({ ...current, receiver_name: value }))}
            />
            <TextField
              label="手机号"
              placeholder="请输入手机号"
              keyboardType="phone-pad"
              value={form.receiver_phone}
              onChangeText={(value) => setForm((current) => ({ ...current, receiver_phone: value }))}
            />
            <TextField
              label="所在地区"
              placeholder="省 / 市 / 区（选填）"
              value={form.region}
              onChangeText={(value) => setForm((current) => ({ ...current, region: value }))}
            />
            <TextField
              label="详细地址"
              placeholder="街道、门牌号、楼栋与房间号"
              multiline
              value={form.detail}
              onChangeText={(value) => setForm((current) => ({ ...current, detail: value }))}
            />
            <Pressable
              accessibilityRole="checkbox"
              accessibilityLabel="设为默认地址"
              accessibilityState={{ checked: form.is_default }}
              onPress={() => setForm((current) => ({ ...current, is_default: !current.is_default }))}
              style={styles.defaultRow}
            >
              <View style={[styles.checkbox, form.is_default && styles.checkboxChecked]}>
                {form.is_default ? <Text style={styles.checkmark}>✓</Text> : null}
              </View>
              <Text style={styles.defaultText}>设为默认地址</Text>
            </Pressable>
            <View style={styles.formActions}>
              <View style={styles.flex}>
                <AppButton
                  title={editingId ? "保存修改" : "保存地址"}
                  loading={saving}
                  disabled={!!deletingId || !!defaultingId}
                  onPress={() => void saveAddress()}
                />
              </View>
              <View style={styles.flex}>
                <AppButton
                  title="取消"
                  variant="secondary"
                  disabled={saving}
                  onPress={closeForm}
                />
              </View>
            </View>
          </View>
        ) : null}

        {addressesQuery.isLoading ? (
          <LoadingView message="正在加载收货地址…" />
        ) : addressesQuery.isError ? (
          <ErrorBanner
            message={addressesQuery.error instanceof Error ? addressesQuery.error.message : "收货地址加载失败"}
            onRetry={() => void addressesQuery.refetch()}
          />
        ) : addresses.length ? (
          addresses.map((address) => (
            <View key={address.id} style={[styles.card, address.is_default && styles.defaultCard]}>
              <View style={styles.addressTop}>
                <Text style={styles.receiver}>
                  {address.receiver_name} · {address.receiver_phone}
                </Text>
                {address.is_default ? <Badge label="默认地址" tone="primary" /> : null}
              </View>
              <Text style={styles.addressText}>{address.region || "—"}</Text>
              <Text style={styles.addressText}>{address.detail}</Text>

              {confirmDeleteId === address.id ? (
                <View style={styles.confirmBox}>
                  <Text style={styles.confirmText}>确认删除该收货地址？删除后不可恢复。</Text>
                  <View style={styles.formActions}>
                    <View style={styles.flex}>
                      <AppButton
                        title="确认删除"
                        loading={deletingId === address.id}
                        disabled={busy}
                        onPress={() => void removeAddress(address.id)}
                      />
                    </View>
                    <View style={styles.flex}>
                      <AppButton
                        title="取消"
                        variant="secondary"
                        disabled={busy}
                        onPress={() => setConfirmDeleteId("")}
                      />
                    </View>
                  </View>
                </View>
              ) : (
                <View style={styles.actions}>
                  {!address.is_default ? (
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`设为默认 ${address.receiver_name}`}
                      disabled={busy}
                      onPress={() => void setDefault(address)}
                      style={styles.textAction}
                    >
                      <Text style={styles.primaryText}>
                        {defaultingId === address.id ? "设置中…" : "设为默认"}
                      </Text>
                    </Pressable>
                  ) : null}
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`编辑地址 ${address.receiver_name}`}
                    disabled={busy}
                    onPress={() => openEdit(address)}
                    style={styles.textAction}
                  >
                    <Text style={styles.primaryText}>编辑</Text>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`删除地址 ${address.receiver_name}`}
                    disabled={busy}
                    onPress={() => setConfirmDeleteId(address.id)}
                    style={styles.textAction}
                  >
                    <Text style={styles.dangerText}>删除</Text>
                  </Pressable>
                </View>
              )}
            </View>
          ))
        ) : (
          <EmptyHint>还没有收货地址，点击上方按钮新增。</EmptyHint>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: { flex: 1, backgroundColor: colors.background },
  content: { padding: spacing.xl, paddingBottom: spacing.xxl, gap: spacing.lg },
  card: {
    backgroundColor: colors.surface,
    borderWidth: 1,
    borderColor: colors.border,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.sm,
  },
  defaultCard: { borderColor: colors.primary },
  sectionTitle: { color: colors.text, fontSize: 16, fontWeight: "800", marginBottom: spacing.xs },
  addressTop: { flexDirection: "row", alignItems: "center", justifyContent: "space-between", gap: spacing.sm },
  receiver: { color: colors.text, fontSize: 15, fontWeight: "700", flex: 1 },
  addressText: { color: colors.muted, fontSize: 14, lineHeight: 21 },
  actions: {
    flexDirection: "row",
    justifyContent: "flex-end",
    gap: spacing.lg,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.md,
    marginTop: spacing.xs,
  },
  textAction: { minHeight: 36, paddingHorizontal: spacing.xs, justifyContent: "center" },
  primaryText: { color: colors.primary, fontSize: 14, fontWeight: "700" },
  dangerText: { color: colors.danger, fontSize: 14, fontWeight: "700" },
  defaultRow: { flexDirection: "row", alignItems: "center", gap: spacing.sm, minHeight: 44 },
  defaultText: { color: colors.text, fontSize: 14 },
  checkbox: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 1.5,
    borderColor: colors.muted,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: colors.surface,
  },
  checkboxChecked: { borderColor: colors.primary, backgroundColor: colors.primary },
  checkmark: { color: colors.white, fontSize: 14, fontWeight: "800" },
  formActions: { flexDirection: "row", gap: spacing.md },
  flex: { flex: 1 },
  confirmBox: { gap: spacing.md, borderTopWidth: StyleSheet.hairlineWidth, borderTopColor: colors.border, paddingTop: spacing.md },
  confirmText: { color: colors.text, fontSize: 14, lineHeight: 21 },
});
