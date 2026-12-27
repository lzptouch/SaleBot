import { formatTime, MarkdownText } from "@salebot/ui";
import type { Message } from "@salebot/types";

export type AnyRecord = Record<string, any>;
export { errorText, formatTime, statusText, StatusBadge, ErrorMessage, SuccessMessage } from "@salebot/ui";

export function MessageItem({ message }: { message: Message }) {
  const mine = message.type === "human_sent" || message.sender_role === "agent";
  const user = message.type === "user_message" || message.sender_role === "user";
  const role = mine ? "我（客服）" : user ? "客户" : message.type === "system" ? "系统" : "智能助手";
  return (
    <article className={`message-row ${mine ? "message-mine" : ""}`}>
      <div className="message-meta"><strong>{role}</strong><time>{formatTime(message.created_at)}</time></div>
      <div className={`message-bubble ${message.recalled ? "message-recalled" : ""}`}>
        {message.recalled ? "该回复已撤回" : <MarkdownText text={message.content ?? ""} />}
        {!!message.citations?.length && <div className="message-citations">引用 {message.citations.length} 条资料</div>}
      </div>
    </article>
  );
}
