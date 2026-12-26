import { api } from "@salebot/api-client";

export const reviewerApi = {
  queue: (status = "pending") => api.get<Record<string, unknown>[]>(`/reviewer/candidates?status=${status}`),
  detail: (id: string) => api.get<Record<string, unknown>>(`/reviewer/candidates/${encodeURIComponent(id)}`),
  claim: (id: string) => api.post(`/reviewer/candidates/${encodeURIComponent(id)}/claim`, {}),
  release: (id: string) => api.post(`/reviewer/candidates/${encodeURIComponent(id)}/release`, {}),
  approve: (id: string, editedContent = "") => api.post(`/reviewer/candidates/${encodeURIComponent(id)}/approve`, { edited_content: editedContent }),
  reject: (id: string, reason: string) => api.post(`/reviewer/candidates/${encodeURIComponent(id)}/reject`, { reason }),
  qa: (id: string, verdict: "pass" | "fail") => api.post(`/reviewer/candidates/${encodeURIComponent(id)}/qa`, { verdict }),
};
