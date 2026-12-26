import { api } from "@salebot/api-client";

export const profileApi = {
  changePassword: (body: { old_password: string; new_password: string }) => api.post("/auth/change-password", body),
};
