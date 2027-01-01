import { useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "expo-router";
import { KeyboardAvoidingView, Platform, Pressable, ScrollView, StyleSheet, Text, View } from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { apiClient } from "../../shared/auth/authClient";
import { statusLabel } from "../../shared/format";
import { AppButton, ErrorBanner, PageHeader, TextField } from "../../shared/ui/components";
import { colors, radii, spacing } from "../../shared/ui/theme";
import type { TicketItem } from "./types";

const PRIORITIES = ["low", "normal", "high", "urgent"] as const;

export function NewTicketScreen() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [priority, setPriority] = useState<string>("normal");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");

  function back() {
    if (router.canGoBack()) router.back();
    else router.replace("/support/tickets");
  }

  async function submit() {
    if (!title.trim() || submitting) return;
    setSubmitting(true);
    setError("");
    try {
      const ticket = await apiClient.post<TicketItem>("/api/v1/user/tickets", {
        title: title.trim(),
        content,
        priority,
        domain: "service",
      });
      await queryClient.invalidateQueries({ queryKey: ["tickets"] });
      router.replace(`/support/tickets/${encodeURIComponent(ticket.id)}`);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "工单创建失败");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <SafeAreaView style={styles.safe} edges={["top", "bottom"]}>
      <PageHeader title="新建工单" subtitle="说明问题现象、订单号与期望处理方式" onBack={back} />
      <KeyboardAvoidingView style={styles.flex} behavior={Platform.OS === "ios" ? "padding" : undefined}>
        <ScrollView contentContainerStyle={styles.content} keyboardShouldPersistTaps="handled">
          {error ? <ErrorBanner message={error} /> : null}
          <TextField
            label="问题标题"
            maxLength={80}
            onChangeText={setTitle}
            placeholder="简要描述需要协助的问题"
            value={title}
          />
          <View style={styles.field}>
            <Text style={styles.label}>优先级</Text>
            <View style={styles.priorityRow}>
              {PRIORITIES.map((value) => (
                <Pressable
                  key={value}
                  accessibilityRole="button"
                  accessibilityLabel={`${statusLabel(value)}优先级`}
                  accessibilityState={{ selected: priority === value }}
                  onPress={() => setPriority(value)}
                  style={[styles.priorityChip, priority === value && styles.priorityChipActive]}
                >
                  <Text style={[styles.priorityText, priority === value && styles.priorityTextActive]}>
                    {statusLabel(value)}
                  </Text>
                </Pressable>
              ))}
            </View>
          </View>
          <TextField
            label="详细说明"
            hint="请尽量提供订单号、发生时间与已经尝试过的处理步骤。"
            multiline
            onChangeText={setContent}
            placeholder="请提供订单号、问题现象及期望处理方式"
            value={content}
          />
          <AppButton
            title="提交工单"
            loading={submitting}
            disabled={!title.trim()}
            onPress={() => void submit()}
          />
        </ScrollView>
      </KeyboardAvoidingView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  safe: {
    flex: 1,
    backgroundColor: colors.background,
  },
  flex: {
    flex: 1,
  },
  content: {
    padding: spacing.xl,
    gap: spacing.lg,
  },
  field: {
    gap: spacing.sm,
  },
  label: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "600",
  },
  priorityRow: {
    flexDirection: "row",
    flexWrap: "wrap",
    gap: spacing.sm,
  },
  priorityChip: {
    minWidth: 62,
    minHeight: 38,
    paddingHorizontal: spacing.md,
    alignItems: "center",
    justifyContent: "center",
    borderRadius: radii.pill,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    backgroundColor: colors.surface,
  },
  priorityChipActive: {
    borderColor: colors.primary,
    backgroundColor: colors.primary,
  },
  priorityText: {
    color: colors.text,
    fontSize: 13,
    fontWeight: "600",
  },
  priorityTextActive: {
    color: colors.white,
  },
});
