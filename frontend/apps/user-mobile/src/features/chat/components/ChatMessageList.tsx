import { useRef } from "react";
import { ActivityIndicator, FlatList, StyleSheet, Text, View } from "react-native";

import { EmptyHint, LoadingView } from "../../../shared/ui/components";
import { colors, spacing } from "../../../shared/ui/theme";
import type { ChatMessage, FeedbackRating } from "../types";
import { MessageBubble } from "./MessageBubble";
import { messageKey } from "../utils";

type ChatMessageListProps = {
  messages: ChatMessage[];
  streaming?: string;
  typing?: boolean;
  footerText?: string;
  loading?: boolean;
  emptyText: string;
  allowFeedback?: boolean;
  onFeedback?: (message: ChatMessage, rating: FeedbackRating) => Promise<void>;
};

export function ChatMessageList({
  messages,
  streaming = "",
  typing = false,
  footerText = "",
  loading = false,
  emptyText,
  allowFeedback = false,
  onFeedback,
}: ChatMessageListProps) {
  const listRef = useRef<FlatList<ChatMessage>>(null);
  if (loading && !messages.length) return <LoadingView message="正在加载消息…" />;

  const data: ChatMessage[] = streaming
    ? [...messages, { id: "__streaming__", sender_role: "bot", content: streaming, created_at: new Date().toISOString() }]
    : messages;

  return (
    <FlatList
      ref={listRef}
      data={data}
      style={styles.list}
      contentContainerStyle={[styles.content, !data.length && styles.emptyContent]}
      keyExtractor={(item, index) => messageKey(item, index)}
      keyboardShouldPersistTaps="handled"
      keyboardDismissMode="interactive"
      showsVerticalScrollIndicator={false}
      onContentSizeChange={() => listRef.current?.scrollToEnd({ animated: true })}
      ListEmptyComponent={<EmptyHint>{emptyText}</EmptyHint>}
      ListFooterComponent={
        typing || footerText ? (
          <View style={styles.footer}>
            {typing ? <ActivityIndicator size="small" color={colors.primary} /> : null}
            <Text style={styles.footerText}>{typing ? "智能客服正在回复…" : footerText}</Text>
          </View>
        ) : undefined
      }
      renderItem={({ item }) => (
        <MessageBubble
          message={item}
          allowFeedback={allowFeedback}
          onFeedback={onFeedback}
        />
      )}
    />
  );
}

const styles = StyleSheet.create({
  list: {
    flex: 1,
  },
  content: {
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
    paddingBottom: spacing.sm,
  },
  emptyContent: {
    flexGrow: 1,
    justifyContent: "center",
    alignItems: "center",
    paddingHorizontal: spacing.xl,
  },
  footer: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.xs,
  },
  footerText: {
    color: colors.muted,
    fontSize: 13,
    lineHeight: 19,
  },
});
