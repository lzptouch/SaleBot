import { api, downloadFile } from "@salebot/api-client";

export const serviceApi = {
  conversations: (domain: "service" | "sales") => api.get<Record<string, unknown>[]>(`/admin/conversations?domain=${domain}`),
  session: (id: string) => api.get<Record<string, unknown>>(`/admin/service/sessions/${encodeURIComponent(id)}`),
  sessionAction: (id: string, action: "messages" | "force-close" | "transfer" | "return-ai", body: Record<string, unknown> = {}) =>
    api.post(`/admin/service/sessions/${encodeURIComponent(id)}/${action}`, body),
  tickets: () => api.get<Record<string, unknown>[]>("/admin/tickets"),
  assignments: {
    list: () => api.get<Record<string, unknown>[]>("/admin/assignments"),
    stats: () => api.get<Record<string, unknown>>("/admin/assignments/stats"),
    load: () => api.get<Record<string, unknown>[]>("/admin/assignments/load"),
    strategy: () => api.get<Record<string, unknown>>("/admin/assignments/strategy"),
    saveStrategy: (body: Record<string, unknown>) => api.put("/admin/assignments/strategy", body),
    reassign: (sessionId: string, targetId: string) => api.post(`/admin/assignments/${encodeURIComponent(sessionId)}/reassign`, { target_id: targetId }),
  },
  help: {
    articles: () => api.get<Record<string, unknown>[]>("/admin/help/articles"),
    saveArticle: (id: string | undefined, body: Record<string, unknown>) => id ? api.patch(`/admin/help/articles/${encodeURIComponent(id)}`, body) : api.post("/admin/help/articles", body),
    deleteArticle: (id: string) => api.delete(`/admin/help/articles/${encodeURIComponent(id)}`),
    slaPolicy: () => api.get<Record<string, number>>("/admin/sla/policy"),
    saveSlaPolicy: (body: Record<string, number>) => api.put("/admin/sla/policy", body),
    scanSla: () => api.post("/admin/sla/scan", {}),
  },
  csat: {
    summary: () => api.get<Record<string, unknown>>("/admin/csat/summary"),
    responses: () => api.get<Record<string, unknown>[]>("/admin/csat/responses"),
    agentStats: () => api.get<Record<string, unknown>[]>("/admin/csat/agents/stats"),
  },
  monitor: {
    dashboard: () => api.get<Record<string, unknown>>("/admin/monitor/dashboard"),
    onlineAgents: () => api.get<Record<string, unknown>[]>("/admin/monitor/online-agents"),
    sessions: () => api.get<Record<string, unknown>[]>("/admin/monitor/sessions"),
    messages: (id: string) => api.get<Record<string, unknown>[]>(`/admin/monitor/sessions/${encodeURIComponent(id)}/messages`),
  },
};

export { downloadFile };
