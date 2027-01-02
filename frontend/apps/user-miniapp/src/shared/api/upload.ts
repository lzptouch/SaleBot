import Taro from "@tarojs/taro";

import { API_BASE_URL } from "../config";
import { readSession } from "../auth/session";
import { ApiError } from "./clients";

/** 小程序 multipart 上传：使用 wx.uploadFile（Taro.uploadFile），不依赖浏览器 FormData/fetch。 */
export async function uploadMultipart<T>(
  path: string,
  filePath: string,
  formData: Record<string, string> = {},
  fileName?: string,
): Promise<T> {
  const session = readSession();
  if (!session) throw new ApiError(401, "AUTH_REQUIRED", "请先登录");
  const response = await Taro.uploadFile({
    url: `${API_BASE_URL}${path}`,
    filePath,
    name: "file",
    header: {
      Authorization: `Bearer ${session.accessToken}`,
      ...(fileName ? { "X-File-Name": encodeURIComponent(fileName) } : {}),
    },
    formData,
  });
  let body: { code?: string | number; message?: string; data?: T };
  try {
    body = JSON.parse(String(response.data));
  } catch {
    throw new ApiError(response.statusCode, "RESPONSE_INVALID", "上传响应格式异常，请稍后重试");
  }
  if (response.statusCode === 401) {
    throw new ApiError(401, "AUTH_REQUIRED", "登录状态已过期，请重新登录");
  }
  if (!(body?.code === 1 || body?.code === "1")) {
    throw new ApiError(response.statusCode, String(body?.code ?? "UPLOAD_FAILED"), String(body?.message ?? "上传失败"));
  }
  return body.data as T;
}
