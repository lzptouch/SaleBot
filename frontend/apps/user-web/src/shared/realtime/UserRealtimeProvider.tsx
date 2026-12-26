import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import { SaleBotSocket, type WsEvent, type WsStatus } from "@salebot/ws-client";
import type { MessageSummary } from "@salebot/types";
import { messagesApi } from "../../features/messages/api";

type ToastState = { title: string; content: string; tab: string } | null;

type RealtimeContextValue = {
  summary: MessageSummary | null;
  status: WsStatus;
  refreshSummary: () => Promise<void>;
  subscribe: (handler: (event: WsEvent) => void) => () => void;
  send: (type: string, domain: string, data: Record<string, unknown>, ref?: Record<string, string>) => boolean;
};

const RealtimeContext = createContext<RealtimeContextValue>({
  summary: null,
  status: "offline",
  refreshSummary: async () => {},
  subscribe: () => () => {},
  send: () => false,
});

export function useUserRealtime() {
  return useContext(RealtimeContext);
}

export default function UserRealtimeProvider({ children }: { children: ReactNode }) {
  const [summary, setSummary] = useState<MessageSummary | null>(null);
  const [status, setStatus] = useState<WsStatus>("offline");
  const [toast, setToast] = useState<ToastState>(null);
  const socketRef = useRef<SaleBotSocket | null>(null);
  const listenersRef = useRef(new Set<(event: WsEvent) => void>());
  const navigate = useNavigate();
  const location = useLocation();
  const pathRef = useRef(location.pathname);
  pathRef.current = location.pathname;

  const refreshSummary = useCallback(async () => {
    try {
      setSummary(await messagesApi.summary());
    } catch {
      // 摘要失败不影响主页面使用，下次事件或切页时再试
    }
  }, []);

  const subscribe = useCallback((handler: (event: WsEvent) => void) => {
    listenersRef.current.add(handler);
    return () => {
      listenersRef.current.delete(handler);
    };
  }, []);

  useEffect(() => {
    void refreshSummary();
    const socket = new SaleBotSocket();
    socketRef.current = socket;
    socket.onStatus(setStatus);
    const onRealtime = (event: WsEvent) => {
      if (event.type === "message.pushed") {
        const category = event.data?.category ?? "system";
        if (pathRef.current !== "/messages") {
          setToast({ title: event.data?.title ?? "新消息", content: event.data?.content ?? "", tab: category });
        }
        void refreshSummary();
      } else if (event.type === "notice") {
        if (pathRef.current !== "/messages") {
          setToast({ title: event.data?.title ?? "系统公告", content: event.data?.content ?? "", tab: "system" });
        }
        void refreshSummary();
      } else if (["message.final", "handoff.updated", "session.closed", "phase.changed"].includes(event.type)) {
        void refreshSummary();
      }
      listenersRef.current.forEach((handler) => handler(event));
    };
    socket.on("*", onRealtime);
    socket.connect();
    return () => {
      socket.close();
      socketRef.current = null;
    };
  }, [refreshSummary]);

  const send = useCallback((type: string, domain: string, data: Record<string, unknown>, ref?: Record<string, string>) => {
    return socketRef.current?.send(type, domain, data, ref) ?? false;
  }, []);

  const value = useMemo(() => ({ summary, status, refreshSummary, subscribe, send }), [summary, status, refreshSummary, subscribe, send]);

  return (
    <RealtimeContext.Provider value={value}>
      {children}
      {toast ? (
        <div className="app-toast" role="status">
          <div className="app-toast-body">
            <strong>{toast.title}</strong>
            <p>{toast.content.slice(0, 80)}</p>
          </div>
          <div className="app-actions">
            <button
              type="button"
              className="app-toast-link"
              onClick={() => {
                setToast(null);
                navigate(`/messages?tab=${toast.tab === "promotion" ? "promotion" : "system"}`);
              }}
            >
              查看
            </button>
            <button type="button" className="app-toast-close" aria-label="关闭提醒" onClick={() => setToast(null)}>
              ×
            </button>
          </div>
        </div>
      ) : null}
    </RealtimeContext.Provider>
  );
}
