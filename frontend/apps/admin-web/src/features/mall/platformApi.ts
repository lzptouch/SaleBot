import { api } from "@salebot/api-client";

type Data = Record<string, any>;
type Paged<T = Data> = { items: T[]; total: number; page: number; page_size: number };
const enc = encodeURIComponent;

/** 阶段 5/6 管理端接口封装（履约、自提、售后、面单打印、平台配置）。 */
export const fulfillmentApi = {
  freightTemplates: () => api.get<{ items: Data[] }>("/admin/mall/freight-templates"),
  createFreightTemplate: (body: Data) => api.post<Data>("/admin/mall/freight-templates", body),
  updateFreightTemplate: (id: string, body: Data) => api.patch<Data>(`/admin/mall/freight-templates/${enc(id)}`, body),
  deleteFreightTemplate: (id: string) => api.delete(`/admin/mall/freight-templates/${enc(id)}`),

  expressCompanies: () => api.get<{ items: Data[] }>("/admin/mall/express-companies"),
  createExpressCompany: (body: Data) => api.post<Data>("/admin/mall/express-companies", body),
  updateExpressCompany: (id: string, body: Data) => api.patch<Data>(`/admin/mall/express-companies/${enc(id)}`, body),
  deleteExpressCompany: (id: string) => api.delete(`/admin/mall/express-companies/${enc(id)}`),

  deliveries: (params: Data = {}) => api.get<Paged>(`/admin/mall/deliveries?page_size=30${params.order_id ? `&order_id=${enc(params.order_id)}` : ""}`),
  orderLogs: (orderId: string) => api.get<{ items: Data[] }>(`/admin/mall/orders/${enc(orderId)}/logs`),
  addOrderNote: (orderId: string, note: string) => api.post<Data>(`/admin/mall/orders/${enc(orderId)}/notes`, { note }),
  changeDelivery: (orderId: string, body: { company_code: string; tracking_no: string }) => api.post<Data>(`/admin/mall/orders/${enc(orderId)}/change-delivery`, body),
  deleteOrder: (orderId: string) => api.delete<Data>(`/admin/mall/orders/${enc(orderId)}`),
  restoreOrder: (orderId: string) => api.post<Data>(`/admin/mall/orders/${enc(orderId)}/restore`, {}),

  shops: () => api.get<{ items: Data[] }>("/admin/mall/selffetch/shops"),
  createShop: (body: Data) => api.post<Data>("/admin/mall/selffetch/shops", body),
  updateShop: (id: string, body: Data) => api.patch<Data>(`/admin/mall/selffetch/shops/${enc(id)}`, body),
  deleteShop: (id: string) => api.delete(`/admin/mall/selffetch/shops/${enc(id)}`),
  verifiers: () => api.get<{ items: Data[] }>("/admin/mall/selffetch/verifiers"),
  createVerifier: (body: Data) => api.post<Data>("/admin/mall/selffetch/verifiers", body),
  updateVerifier: (id: string, body: Data) => api.patch<Data>(`/admin/mall/selffetch/verifiers/${enc(id)}`, body),
  deleteVerifier: (id: string) => api.delete(`/admin/mall/selffetch/verifiers/${enc(id)}`),
  verifiableOrders: (shopId = "") => api.get<{ items: Data[]; total: number }>(`/admin/mall/selffetch/verifiable-orders${shopId ? `?shop_id=${enc(shopId)}` : ""}`),
  verifyOrder: (body: { code?: string; order_id?: string; note?: string }) => api.post<Data>("/admin/mall/selffetch/verify", body),
  verifications: () => api.get<Paged>("/admin/mall/verifications?page_size=30"),

  refundOrders: (params: Data = {}) => api.get<Paged>(`/admin/mall/refund-orders?page_size=30${params.status ? `&status=${enc(params.status)}` : ""}`),
  retryRefundOrder: (id: string) => api.post<Data>(`/admin/mall/refund-orders/${enc(id)}/retry`, {}),
  failRefundOrder: (id: string, reason: string) => api.post<Data>(`/admin/mall/refund-orders/${enc(id)}/fail`, { reason }),
  refundDetail: (id: string) => api.get<Data>(`/admin/mall/refund-requests/${enc(id)}`),
  rejectReceipt: (id: string, note: string) => api.post<Data>(`/admin/mall/refund-requests/${enc(id)}/reject-receipt`, { note }),

  senders: () => api.get<{ items: Data[] }>("/admin/mall/face-sheet/senders"),
  createSender: (body: Data) => api.post<Data>("/admin/mall/face-sheet/senders", body),
  updateSender: (id: string, body: Data) => api.patch<Data>(`/admin/mall/face-sheet/senders/${enc(id)}`, body),
  deleteSender: (id: string) => api.delete(`/admin/mall/face-sheet/senders/${enc(id)}`),
  faceTemplates: () => api.get<{ items: Data[] }>("/admin/mall/face-sheet/templates"),
  createFaceTemplate: (body: Data) => api.post<Data>("/admin/mall/face-sheet/templates", body),
  updateFaceTemplate: (id: string, body: Data) => api.patch<Data>(`/admin/mall/face-sheet/templates/${enc(id)}`, body),
  deleteFaceTemplate: (id: string) => api.delete(`/admin/mall/face-sheet/templates/${enc(id)}`),
  generateFaceSheet: (body: { order_id: string; sender_id?: string; request_id?: string }) => api.post<Data>("/admin/mall/face-sheet/generate", body),

  printers: () => api.get<{ items: Data[] }>("/admin/mall/printers"),
  createPrinter: (body: Data) => api.post<Data>("/admin/mall/printers", body),
  updatePrinter: (id: string, body: Data) => api.patch<Data>(`/admin/mall/printers/${enc(id)}`, body),
  deletePrinter: (id: string) => api.delete(`/admin/mall/printers/${enc(id)}`),
  printOrder: (printerId: string, body: { order_id: string; request_id: string }) => api.post<Data>(`/admin/mall/printers/${enc(printerId)}/print`, body),
  batchPrint: (printerId: string, body: { order_ids: string[]; request_id: string }) => api.post<Data>(`/admin/mall/printers/${enc(printerId)}/batch-print`, body),
  testPrinter: (printerId: string, content = "SaleBot 测试打印") => api.post<Data>(`/admin/mall/printers/${enc(printerId)}/test`, { content }),
  printLogs: () => api.get<Paged>("/admin/mall/print-logs?page_size=30"),
};

/** 阶段 6 平台配置、短信、微信/消息、统计、任务、日志接口。 */
export const platformApi = {
  settingsGroups: () => api.get<{ items: Data[] }>("/admin/mall/settings/groups"),
  settings: (group: string) => api.get<{ group: string; label: string; description: string; items: Data[]; values: Data }>(`/admin/mall/settings/${enc(group)}`),
  saveSettings: (group: string, values: Data) => api.put<Data>(`/admin/mall/settings/${enc(group)}`, { values }),
  smsConfig: () => api.get<Data>("/admin/mall/sms/config"),
  saveSmsConfig: (values: Data) => api.put<Data>("/admin/mall/sms/config", { values }),
  smsTest: (mobile: string) => api.post<Data>("/admin/mall/sms/test-send", { mobile }),
  smsLogs: (params: Data = {}) => api.get<Paged>(`/admin/mall/sms/logs?page_size=30${params.mobile ? `&mobile=${enc(params.mobile)}` : ""}${params.status ? `&status=${enc(params.status)}` : ""}`),
  storageConfig: () => api.get<Data>("/admin/mall/storage/config"),
  saveStorageConfig: (values: Data) => api.put<Data>("/admin/mall/storage/config", { values }),
  wechatStatus: () => api.get<Data>("/admin/mall/wechat/status"),
  wechatConfig: () => api.get<Data>("/admin/mall/wechat/config"),
  saveWechatConfig: (values: Data) => api.put<Data>("/admin/mall/wechat/config", { values }),
  messageTemplates: () => api.get<{ items: Data[] }>("/admin/mall/message-templates"),
  saveMessageTemplate: (body: Data) => api.post<Data>("/admin/mall/message-templates", body),
  updateMessageTemplate: (id: string, body: Data) => api.patch<Data>(`/admin/mall/message-templates/${enc(id)}`, body),
  deleteMessageTemplate: (id: string) => api.delete(`/admin/mall/message-templates/${enc(id)}`),
  notifyLogs: (params: Data = {}) => api.get<Paged>(`/admin/mall/notify-logs?page_size=30${params.scene ? `&scene=${enc(params.scene)}` : ""}${params.status ? `&status=${enc(params.status)}` : ""}`),
  testNotify: (body: Data) => api.post<{ items: Data[] }>("/admin/mall/notify-logs/test", body),
  statsOverview: (days = 30) => api.get<Data>(`/admin/mall/stats/overview?days=${days}`),
  logs: (params: Data = {}) => api.get<Paged>(`/admin/mall/logs?page_size=30${params.action ? `&action=${enc(params.action)}` : ""}`),
  cronJobs: () => api.get<{ items: Data[]; total: number; whitelist: string[] }>("/admin/mall/cron/jobs"),
  saveCronJob: (key: string, body: Data) => api.put<Data>(`/admin/mall/cron/jobs/${enc(key)}`, body),
  runCronJob: (key: string) => api.post<Data>(`/admin/mall/cron/jobs/${enc(key)}/run`, {}),
  clearCache: (namespace: string) => api.post<Data>("/admin/mall/cache/clear", { namespace }),
};
