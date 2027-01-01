import { resolveApiUrl } from "../../shared/auth/authClient";
import { formatDateTime } from "../../shared/format";
import type { ChatMessage, MessageCard } from "./types";

export function isOwnMessage(message: ChatMessage): boolean {
  return message.type === "user_message" || message.type === "image_message" || message.sender_role === "user";
}

export function messageAuthor(message: ChatMessage): string {
  if (isOwnMessage(message)) return "我";
  if (message.type === "human_sent" || message.sender_role === "agent") return "人工客服";
  if (message.type === "system" || message.sender_role === "system") return "系统";
  return "SaleBot 智能助手";
}

export function messageText(message: ChatMessage): string {
  const raw = message.display_text ?? message.content ?? "";
  const hasImageCard = (message.cards ?? []).some((card) => card.kind === "image");
  if (hasImageCard && raw.includes("【图片类型】")) {
    return raw.split("【图片类型】")[0].trim();
  }
  return raw;
}

export function messageKey(message: ChatMessage, index?: number): string {
  return message.msg_id ?? message.id ?? `message-${message.created_at ?? ""}-${index ?? 0}`;
}

export function messageTime(message: ChatMessage): string {
  return formatDateTime(message.created_at);
}

export function imageUrl(card: MessageCard): string {
  return resolveApiUrl(String(card.url ?? card.image_url ?? ""));
}

export function attachmentImageUrls(message: ChatMessage): string[] {
  return (message.attachments ?? [])
    .filter((item) => !item.mime || item.mime.startsWith("image/"))
    .map((item) => resolveApiUrl(item.url))
    .filter(Boolean);
}

export function messageImageCards(message: ChatMessage): MessageCard[] {
  return (message.cards ?? []).filter((card) => card.kind === "image");
}

export function messageContentCards(message: ChatMessage): MessageCard[] {
  return (message.cards ?? []).filter((card) => card.kind && card.kind !== "image");
}

export function canGiveFeedback(message: ChatMessage): boolean {
  return !message.recalled && (message.type === "ai_sent" || message.type === "human_sent");
}

export function citationLabel(citation: unknown, index: number): string {
  if (typeof citation === "string") return citation;
  if (citation && typeof citation === "object") {
    const record = citation as Record<string, any>;
    return String(record.title ?? record.source ?? record.name ?? `资料 ${index + 1}`);
  }
  return `资料 ${index + 1}`;
}
