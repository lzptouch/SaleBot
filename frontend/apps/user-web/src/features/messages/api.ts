import { api } from "@salebot/api-client";
import type { HotProductBoard, MessageSummary, ServiceSession, UserMessage } from "@salebot/types";

export type MessagePage = { items: UserMessage[]; has_more: boolean; next_cursor: string };

export const messagesApi = {
  /** 站内消息列表（支持 category 过滤与游标分页）。 */
  list: (params: { limit?: number; only_unread?: boolean; category?: string; before?: string; paged?: boolean } = {}) => {
    const search = new URLSearchParams();
    if (params.limit) search.set("limit", String(params.limit));
    if (params.only_unread) search.set("only_unread", "true");
    if (params.category) search.set("category", params.category);
    if (params.before) search.set("before", params.before);
    if (params.paged) search.set("paged", "true");
    const text = search.toString();
    return api.get<UserMessage[] | MessagePage>(`/user/messages${text ? `?${text}` : ""}`);
  },
  /** 三类会话未读聚合与最后一条消息预览。 */
  summary: () => api.get<MessageSummary>("/user/messages/summary"),
  /** 标记某类站内消息全部已读。 */
  readAll: (category: "system" | "promotion") =>
    api.post<{ category: string; updated: number }>("/user/messages/read-all", { category }),
  /** 标记单条消息已读。 */
  markRead: (id: string) => api.post<{ id: string; read: boolean }>(`/user/messages/${encodeURIComponent(id)}/read`, {}),
  /** 客服会话列表（含未读数与最后一条消息摘要）。 */
  serviceSessions: () => api.get<ServiceSession[]>("/user/service/sessions"),
  createServiceSession: () => api.post<ServiceSession>("/user/service/sessions", {}),
  /** 当前生效的昨日热销榜。 */
  hotProducts: () => api.get<HotProductBoard>("/user/messages/hot-products"),
};
