import { api } from "@salebot/api-client";

export const salesApi = {
  thread: (id: string) => api.get<Record<string, unknown>>(`/admin/sales/threads/${encodeURIComponent(id)}`),
  threadAction: (id: string, body: Record<string, unknown>) => api.post(`/admin/sales/threads/${encodeURIComponent(id)}/messages`, body),
  candidates: (status = "") => api.get<Record<string, unknown>[]>(`/admin/candidates${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  candidateAction: (id: string, action: "approve" | "reject" | "recall" | "redeliver", body: Record<string, unknown> = {}) =>
    api.post(`/admin/candidates/${encodeURIComponent(id)}/${action}`, body),
  salesAction: (kind: "quotes" | "followups" | "appointments", body: Record<string, unknown>) => api.post(`/admin/sales/${kind}`, body),
  eval: {
    results: () => api.get<Record<string, unknown>>("/admin/eval/results"),
    scenes: () => api.get<Record<string, unknown>[]>("/admin/eval/scenes"),
    cases: () => api.get<Record<string, unknown>[]>("/admin/eval/cases"),
    history: () => api.get<Record<string, unknown>>("/admin/eval/history"),
  },
  compliance: {
    reviews: () => api.get<Record<string, unknown>[]>("/admin/compliance/reviews"),
    stats: () => api.get<Record<string, unknown>>("/admin/compliance/stats"),
    rules: () => api.get<Record<string, unknown>[]>("/admin/compliance/rules"),
  },
};
