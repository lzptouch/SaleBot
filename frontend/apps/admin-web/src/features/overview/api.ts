import { api } from "@salebot/api-client";

export const overviewApi = {
  dashboard: () => api.get<Record<string, unknown>>("/admin/dashboard"),
};
