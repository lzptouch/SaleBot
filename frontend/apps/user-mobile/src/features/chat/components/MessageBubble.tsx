import { useState } from "react";
import { Image, Pressable, StyleSheet, Text, View } from "react-native";

import { colors, radii, spacing } from "../../../shared/ui/theme";
import type { ChatMessage, FeedbackRating, MessageCard } from "../types";
import {
  attachmentImageUrls,
  canGiveFeedback,
  citationLabel,
  imageUrl,
  isOwnMessage,
  messageAuthor,
  messageContentCards,
  messageImageCards,
  messageText,
  messageTime,
} from "../utils";

type MessageBubbleProps = {
  message: ChatMessage;
  allowFeedback?: boolean;
  onFeedback?: (message: ChatMessage, rating: FeedbackRating) => Promise<void>;
};

function avatarText(message: ChatMessage): string {
  if (message.type === "human_sent" || message.sender_role === "agent") return "客";
  if (message.type === "system" || message.sender_role === "system") return "系";
  return "S";
}

function CardView({ card }: { card: MessageCard }) {
  if (card.kind === "product") {
    return (
      <View style={styles.card}>
        <Text style={styles.cardTitle}>{String(card.title ?? "商品")}</Text>
        <Text style={styles.cardMeta}>
          ¥{typeof card.price === "number" ? card.price.toFixed(2) : card.price ?? "-"}
          {typeof card.stock === "number" ? ` · 库存 ${card.stock}` : ""}
          {typeof card.sales === "number" ? ` · 已售 ${card.sales}` : ""}
        </Text>
      </View>
    );
  }
  if (card.kind === "order" || card.kind === "refund") {
    const amount = card.pay_amount;
    return (
      <View style={styles.card}>
        <View style={styles.cardTitleLine}>
          <Text style={styles.cardTitle}>{card.kind === "refund" ? "退款进度" : "订单"} · {String(card.order_no ?? "")}</Text>
          <Text style={styles.cardStatus}>{String(card.status_label ?? card.status ?? "")}</Text>
        </View>
        <Text style={styles.cardMeta}>
          {typeof amount === "number" ? `实付 ¥${amount.toFixed(2)}` : null}
          {card.logistics_no ? ` · 物流单号 ${card.logistics_no}` : ""}
        </Text>
      </View>
    );
  }
  if (card.title) {
    return (
      <View style={styles.card}>
        <Text style={styles.cardTitle}>{String(card.title)}</Text>
        {card.subtitle ? <Text style={styles.cardMeta}>{String(card.subtitle)}</Text> : null}
      </View>
    );
  }
  return null;
}

export function MessageBubble({ message, allowFeedback = false, onFeedback }: MessageBubbleProps) {
  const own = isOwnMessage(message);
  const agent = message.type === "human_sent" || message.sender_role === "agent";
  const system = message.type === "system" || message.sender_role === "system";
  const text = messageText(message);
  const attachments = attachmentImageUrls(message);
  const images = [...attachments, ...messageImageCards(message).map(imageUrl)].filter(Boolean);
  const cards = messageContentCards(message);
  const [feedback, setFeedback] = useState<FeedbackRating | null>(null);
  const [feedbackBusy, setFeedbackBusy] = useState(false);
  const feedbackAvailable = allowFeedback && !!onFeedback && canGiveFeedback(message) && !!(message.msg_id || message.id);

  async function submitFeedback(rating: FeedbackRating) {
    if (!onFeedback || feedbackBusy || feedback) return;
    setFeedbackBusy(true);
    try {
      await onFeedback(message, rating);
      setFeedback(rating);
    } catch {
      // 错误由会话页面统一展示；气泡本身不重复弹错。
    } finally {
      setFeedbackBusy(false);
    }
  }

  return (
    <View style={[styles.row, own && styles.rowOwn]}>
      {!own ? (
        <View style={[styles.avatar, agent && styles.avatarAgent, system && styles.avatarSystem]}>
          <Text style={styles.avatarText}>{avatarText(message)}</Text>
        </View>
      ) : null}
      <View style={[styles.column, own && styles.columnOwn]}>
        <View style={[styles.meta, own && styles.metaOwn]}>
          <Text style={styles.author}>{messageAuthor(message)}</Text>
          <Text style={styles.time}>{messageTime(message)}</Text>
        </View>
        <View style={[
          styles.bubble,
          own && styles.bubbleOwn,
          agent && styles.bubbleAgent,
          system && styles.bubbleSystem,
        ]}>
          {message.recalled ? (
            <Text style={[styles.recalled, own && styles.textOwn]}>该回复已撤回</Text>
          ) : (
            <>
              {text ? <Text style={[styles.text, own && styles.textOwn]} selectable>{text}</Text> : null}
              {images.map((url, index) => (
                <Image
                  key={`${url}-${index}`}
                  accessibilityLabel={`消息图片 ${index + 1}`}
                  source={{ uri: url }}
                  style={styles.image}
                  resizeMode="contain"
                />
              ))}
              {cards.map((card, index) => <CardView key={`${card.kind ?? "card"}-${index}`} card={card} />)}
              {!own && message.ocr_text ? <Text style={styles.citation}>图片文字：{message.ocr_text}</Text> : null}
              {(message.citations ?? []).length ? (
                <Text style={styles.citation}>
                  参考：{(message.citations ?? []).map((citation, index) => citationLabel(citation, index)).join(" · ")}
                </Text>
              ) : null}
              {feedbackAvailable ? (
                <View style={styles.feedbackRow}>
                  {feedback ? (
                    <Text style={styles.feedbackDone}>{feedback === "up" ? "已记录：有帮助" : "已记录：需改进"}</Text>
                  ) : (
                    <>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel="有帮助"
                        disabled={feedbackBusy}
                        onPress={() => void submitFeedback("up")}
                        style={styles.feedbackButton}
                      >
                        <Text style={styles.feedbackText}>有帮助</Text>
                      </Pressable>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel="需改进"
                        disabled={feedbackBusy}
                        onPress={() => void submitFeedback("down")}
                        style={styles.feedbackButton}
                      >
                        <Text style={styles.feedbackText}>需改进</Text>
                      </Pressable>
                    </>
                  )}
                </View>
              ) : null}
            </>
          )}
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    width: "100%",
    flexDirection: "row",
    alignItems: "flex-start",
    gap: spacing.sm,
    marginBottom: spacing.md,
  },
  rowOwn: {
    justifyContent: "flex-end",
  },
  avatar: {
    width: 30,
    height: 30,
    borderRadius: 11,
    backgroundColor: colors.primarySoft,
    alignItems: "center",
    justifyContent: "center",
    marginTop: 18,
  },
  avatarAgent: {
    backgroundColor: "#F4F3FF",
  },
  avatarSystem: {
    backgroundColor: colors.subtle,
  },
  avatarText: {
    color: colors.primary,
    fontSize: 13,
    fontWeight: "800",
  },
  column: {
    maxWidth: "82%",
    alignItems: "flex-start",
  },
  columnOwn: {
    alignItems: "flex-end",
  },
  meta: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.sm,
    marginBottom: 4,
    paddingHorizontal: 2,
  },
  metaOwn: {
    justifyContent: "flex-end",
  },
  author: {
    color: colors.muted,
    fontSize: 12,
    fontWeight: "600",
  },
  time: {
    color: colors.muted,
    fontSize: 11,
  },
  bubble: {
    backgroundColor: colors.surface,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: colors.border,
    borderRadius: radii.lg,
    borderTopLeftRadius: 5,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm + 2,
    gap: spacing.sm,
  },
  bubbleOwn: {
    backgroundColor: colors.primary,
    borderColor: colors.primary,
    borderTopLeftRadius: radii.lg,
    borderTopRightRadius: 5,
  },
  bubbleAgent: {
    backgroundColor: "#F7F5FF",
    borderColor: "#E4DDFF",
  },
  bubbleSystem: {
    backgroundColor: colors.subtle,
  },
  text: {
    color: colors.text,
    fontSize: 15,
    lineHeight: 23,
  },
  textOwn: {
    color: colors.white,
  },
  recalled: {
    color: colors.muted,
    fontSize: 14,
    fontStyle: "italic",
  },
  image: {
    width: 210,
    height: 160,
    borderRadius: radii.md,
    backgroundColor: colors.subtle,
  },
  card: {
    borderRadius: radii.md,
    backgroundColor: colors.subtle,
    padding: spacing.md,
    gap: 5,
    minWidth: 200,
  },
  cardTitleLine: {
    flexDirection: "row",
    alignItems: "center",
    justifyContent: "space-between",
    gap: spacing.sm,
  },
  cardTitle: {
    color: colors.text,
    fontSize: 14,
    fontWeight: "700",
    flexShrink: 1,
  },
  cardStatus: {
    color: colors.muted,
    fontSize: 12,
  },
  cardMeta: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
  },
  citation: {
    color: colors.muted,
    fontSize: 12,
    lineHeight: 18,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
  },
  feedbackRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: spacing.md,
    borderTopWidth: StyleSheet.hairlineWidth,
    borderTopColor: colors.border,
    paddingTop: spacing.sm,
  },
  feedbackButton: {
    paddingVertical: 3,
  },
  feedbackText: {
    color: colors.primary,
    fontSize: 12,
    fontWeight: "700",
  },
  feedbackDone: {
    color: colors.muted,
    fontSize: 12,
  },
});
