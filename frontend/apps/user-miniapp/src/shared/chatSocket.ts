import Taro from "@tarojs/taro";

import { request } from "./api/clients";
import { API_BASE_URL } from "./config";

export type ChatSocketEvent = { type?: string; domain?: string; ref?: Record<string, string>; data?: Record<string, unknown> };
export type ChatSocketStatus = "connecting" | "online" | "offline";

/** 小程序 WebSocket 适配：ticket 一次性使用，断开/票据过期时按 3 秒退避重连。 */
export function openChatSocket(
  onEvent: (event: ChatSocketEvent) => void,
  onStatus?: (status: ChatSocketStatus) => void,
): {
  close: () => void;
  send: (type: string, data?: Record<string, unknown>, ref?: Record<string, string>, domain?: string) => boolean;
} {
  let disposed = false;
  let task: Taro.SocketTask | null = null;
  let timer: ReturnType<typeof setTimeout> | null = null;

  const schedule = () => {
    if (disposed) return;
    onStatus?.("offline");
    if (timer) clearTimeout(timer);
    timer = setTimeout(() => void connect(), 3000);
  };

  const connect = async () => {
    if (disposed) return;
    onStatus?.("connecting");
    try {
      const { ticket } = await request<{ ticket: string }>("/api/v1/auth/ws-ticket", { method: "POST" });
      if (disposed) return;
      const base = API_BASE_URL.replace(/^http/i, "ws");
      const socket = await Taro.connectSocket({
        url: `${base}/ws?app=user&ticket=${encodeURIComponent(ticket)}`,
      });
      task = socket;
      socket.onOpen(() => onStatus?.("online"));
      socket.onMessage((message) => {
        try {
          const frame = JSON.parse(String(message.data)) as ChatSocketEvent;
          if (frame?.type) onEvent(frame);
        } catch {
          // 非 JSON 或异常帧忽略，不能中断后续重连。
        }
      });
      socket.onClose(() => {
        if (task === socket) task = null;
        schedule();
      });
      socket.onError(() => {
        if (task === socket) task = null;
        schedule();
      });
    } catch {
      schedule();
    }
  };

  void connect();
  return {
    send: (type, data = {}, ref = {}, domain = "service") => {
      if (!task) return false;
      try {
        task.send({
          data: JSON.stringify({
            v: 1,
            id: `mini_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
            type,
            domain,
            data,
            ref,
            ts: Date.now(),
          }),
        });
        return true;
      } catch {
        return false;
      }
    },
    close: () => {
      disposed = true;
      if (timer) clearTimeout(timer);
      timer = null;
      try {
        void task?.close({});
      } catch {
        // 连接可能已关闭。
      }
      task = null;
      onStatus?.("offline");
    },
  };
}
