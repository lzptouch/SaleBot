import { api, downloadFile } from "@salebot/api-client";

export const platformApi = {
  accounts: () => api.get<Record<string, unknown>[]>("/admin/accounts"),
  roles: () => api.get<Record<string, unknown>[]>("/admin/roles"),
  memory: {
    timeline: (refId: string) => api.get<Record<string, unknown>[]>(`/admin/memory/timeline?ref_id=${encodeURIComponent(refId)}`),
    recall: (query: string, scope: string) => api.get<Record<string, unknown>[]>(`/admin/memory/recall?q=${encodeURIComponent(query)}&${scope}`),
    query: (accountId: string) => api.get<Record<string, unknown>>(`/admin/memory/query?account_id=${encodeURIComponent(accountId)}`),
  },
  notices: () => api.get<Record<string, unknown>[]>("/admin/notices"),
  publishNotice: (body: Record<string, unknown>) => api.post("/admin/notices", body),
  revokeNotice: (id: string) => api.post(`/admin/notices/${encodeURIComponent(id)}/revoke`, {}),
  knowledge: {
    documents: () => api.get<Record<string, unknown>[]>("/admin/knowledge/documents"),
    health: () => api.get<Record<string, unknown>>("/admin/knowledge/health"),
    graphStats: () => api.get<Record<string, unknown>>("/admin/knowledge/graph/stats"),
  },
  audit: {
    logs: (query: string) => api.get<Record<string, unknown>[]>(`/admin/audit/logs${query ? `?${query}` : ""}`),
    stats: () => api.get<Record<string, unknown>>("/admin/audit/stats"),
  },
  privacy: {
    export: (accountId: string) => api.get<Record<string, unknown>>(`/admin/privacy/export?account_id=${encodeURIComponent(accountId)}`),
    erase: (accountId: string, confirmToken: string) => api.post("/admin/privacy/erase", { account_id: accountId, confirm_token: confirmToken }),
  },
  configs: () => api.get<Record<string, unknown>[]>("/admin/configs"),
  reports: {
    trend: () => api.get<Record<string, unknown>>("/admin/reports/trend"),
    snapshot: () => api.get<Record<string, unknown>>("/admin/reports/snapshot"),
    funnel: () => api.get<Record<string, unknown>>("/admin/reports/funnel"),
    period: (period: string) => api.get<Record<string, unknown>>(`/admin/reports/period?period=${period}`),
    exportCsv: () => downloadFile("/admin/reports/export", "salebot-report.csv"),
  },
  tools: () => api.get<Record<string, unknown>[]>("/admin/tools"),
  runtime: {
    health: () => api.get<Record<string, unknown>[]>("/admin/llm/health"),
    usage: () => api.get<Record<string, unknown>[]>("/admin/llm/usage"),
  },
};
