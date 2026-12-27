import type { ReactNode } from "react";
import { Button, Empty, formatTime, MarkdownText } from "@salebot/ui";
import type { Message } from "@salebot/types";

export type AnyRecord = Record<string, any>;
export { errorText, formatTime, statusText, StatusBadge, ErrorMessage, SuccessMessage } from "@salebot/ui";

export function messageRole(message: Message) {
  if (message.type === "user_message" || message.sender_role === "user") return "我";
  if (message.type === "human_sent" || message.sender_role === "agent") return "人工客服";
  if (message.type === "system" || message.sender_role === "system") return "系统";
  return "SaleBot 智能助手";
}

export type MessageCard = Record<string, any>;

function OrderCardView({ card }: { card: MessageCard }) {
  return (
    <div className="message-order-card">
      <div className="message-order-card-top">
        <strong>{card.kind === "refund" ? "退款进度" : "订单"} · {card.order_no ?? ""}</strong>
        <span className="message-order-status">{card.status_label ?? card.status ?? ""}</span>
      </div>
      <div className="app-small app-muted">
        {typeof card.pay_amount === "number" ? `实付 ¥${card.pay_amount.toFixed(2)}` : null}
        {card.pay_amount ? " · " : ""}
        {card.logistics_no ? `物流单号 ${card.logistics_no}` : ""}
        {card.logistics_no && card.shipped_at ? " · " : ""}
        {card.shipped_at ? `发货 ${formatTime(card.shipped_at)}` : ""}
        {card.refunded_at ? `退款完成 ${formatTime(card.refunded_at)}` : ""}
      </div>
      {card.pay_url ? <a className="app-link" href={card.pay_url}>去支付 / 查看订单</a> : null}
    </div>
  );
}

function ProductCardView({ card, onQuickBuy }: { card: MessageCard; onQuickBuy?: (card: MessageCard) => void }) {
  return (
    <div className="message-order-card">
      <div className="message-order-card-top">
        <strong>{card.title ?? "商品"}</strong>
        <span className="message-order-status">¥{typeof card.price === "number" ? card.price.toFixed(2) : card.price}</span>
      </div>
      <div className="app-small app-muted">
        {typeof card.stock === "number" ? `库存 ${card.stock}` : ""}
        {typeof card.sales === "number" ? ` · 已售 ${card.sales}` : ""}
      </div>
      <div className="app-actions">
        {card.product_url ? <a className="app-link" href={card.product_url}>查看详情</a> : null}
        {onQuickBuy ? <Button type="button" onClick={() => onQuickBuy(card)}>去购买</Button> : null}
      </div>
    </div>
  );
}

export function MessageItem({ message, extra, onQuickBuy }: { message: Message; extra?: ReactNode; onQuickBuy?: (card: MessageCard) => void }) {
  const mine = message.type === "user_message" || message.sender_role === "user";
  return (
    <article className={`message-row ${mine ? "message-mine" : ""}`}>
      <div className="message-meta"><strong>{messageRole(message)}</strong><time>{formatTime(message.created_at)}</time></div>
      <div className={`message-bubble ${message.recalled ? "message-recalled" : ""}`}>
        {message.recalled ? "该回复已撤回" : <MarkdownText text={message.display_text ?? message.content ?? ""} />}
        {!message.recalled && message.attachments?.map((att, index) => att.mime?.startsWith("image/") && <img key={index} src={att.url} alt={att.filename ?? "图片"} style={{ maxWidth: 260, maxHeight: 200, borderRadius: 8, display: "block", margin: "6px 0" }} />)}
        {!message.recalled && message.cards?.filter((card) => card.kind === "image").map((card, index) => <img key={`card-${index}`} src={card.url} alt={card.filename ?? "图片"} style={{ maxWidth: 260, maxHeight: 200, borderRadius: 8, display: "block", margin: "6px 0" }} />)}
        {!message.recalled && message.cards?.filter((card) => card.kind === "order" || card.kind === "refund").map((card, index) => <OrderCardView key={`order-${index}`} card={card} />)}
        {!message.recalled && message.cards?.filter((card) => card.kind === "product").map((card, index) => <ProductCardView key={`product-${index}`} card={card} onQuickBuy={onQuickBuy} />)}
        {!message.recalled && message.ocr_text && <div className="message-citations">图片文字：{message.ocr_text}</div>}
        {!message.recalled && !!message.citations?.length && <div className="message-citations">参考：{message.citations.map((item, index) => <span key={index}>{typeof item === "string" ? item : item.title ?? item.source ?? `资料 ${index + 1}`}</span>)}</div>}
        {extra}
      </div>
    </article>
  );
}

export function MessageList({ messages, empty = "暂无消息，发送一条开始咨询吧" }: { messages: Message[]; empty?: string }) {
  return <div className="message-list">{messages.length ? messages.map((message, index) => <MessageItem key={message.id ?? message.msg_id ?? index} message={message} />) : <Empty>{empty}</Empty>}</div>;
}
