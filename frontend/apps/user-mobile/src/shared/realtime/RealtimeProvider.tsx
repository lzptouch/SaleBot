import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AppState } from "react-native";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { MessageSummary } from "@salebot/types";

import { apiClient, buildWsUrl } from "../auth/authClient";
import { useAuth } from "../auth/AuthProvider";
import { MobileSocket, type RealtimeEvent, type RealtimeStatus } from "./MobileSocket";

type RealtimeContextValue = {
  status: RealtimeStatus;
  summary: MessageSummary | null;
  send: (type: string, domain: string, data?: Record<string, unknown>, ref?: Record<string, string>) => boolean;
  subscribe: (handler: (event: RealtimeEvent) => void) => () => void;
  refreshSummary: () => Promise<void>;
};

const RealtimeContext = createContext<RealtimeContextValue | null>(null);

const SUMMARY_INVALIDATING_EVENTS = new Set([
  "message.final",
  "message.replaced",
  "message.pushed",
  "notice",
  "handoff.updated",
  "handoff.cancelled",
  "session.closed",
  "candidate.pending",
  "message.recalled",
  "phase.changed",
  "agent.assigned",
]);

export function useRealtime(): RealtimeContextValue {
  const value = useContext(RealtimeContext);
  if (!value) throw new Error("useRealtime must be used inside RealtimeProvider");
  return value;
}

export function RealtimeProvider({ children }: { children: ReactNode }) {
  const { status: authStatus } = useAuth();
  const queryClient = useQueryClient();
  const socketRef = useRef<MobileSocket | null>(null);
  const subscribersRef = useRef(new Set<(event: RealtimeEvent) => void>());
  const [status, setStatus] = useState<RealtimeStatus>("offline");

  const summaryQuery = useQuery({
    queryKey: ["messages", "summary"],
    queryFn: () => apiClient.get<MessageSummary>("/api/v1/user/messages/summary"),
    enabled: authStatus === "authenticated",
    staleTime: 10_000,
  });

  const refreshSummary = useCallback(async () => {
    await queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
  }, [queryClient]);

  useEffect(() => {
    if (authStatus !== "authenticated") {
      socketRef.current?.close();
      socketRef.current = null;
      setStatus("offline");
      return;
    }

    const socket = new MobileSocket({
      getTicket: async () => {
        const data = await apiClient.post<{ ticket: string }>("/api/v1/auth/ws-ticket", {});
        return data.ticket;
      },
      buildUrl: buildWsUrl,
    });
    socketRef.current = socket;

    const unsubscribeStatus = socket.onStatus((next) => {
      setStatus(next);
      if (next === "online") {
        void queryClient.invalidateQueries({ queryKey: ["messages"] });
      }
    });
    const unsubscribeEvents = socket.on("*", (event) => {
      for (const handler of [...subscribersRef.current]) {
        try {
          handler(event);
        } catch {
          // 单个页面监听异常不能影响其他页面。
        }
      }
      if (SUMMARY_INVALIDATING_EVENTS.has(event.type)) {
        void queryClient.invalidateQueries({ queryKey: ["messages", "summary"] });
      }
    });
    socket.connect();

    const appStateSubscription = AppState.addEventListener("change", (next) => {
      if (next === "active") {
        socket.connect();
      } else if (next === "background" || next === "inactive") {
        socket.close();
      }
    });

    return () => {
      unsubscribeEvents();
      unsubscribeStatus();
      appStateSubscription.remove();
      socket.close();
      if (socketRef.current === socket) socketRef.current = null;
    };
  }, [authStatus, queryClient]);

  const send = useCallback((type: string, domain: string, data: Record<string, unknown> = {}, ref: Record<string, string> = {}) => {
    return socketRef.current?.send(type, domain, data, ref) ?? false;
  }, []);

  const subscribe = useCallback((handler: (event: RealtimeEvent) => void) => {
    subscribersRef.current.add(handler);
    return () => {
      subscribersRef.current.delete(handler);
    };
  }, []);

  const value = useMemo<RealtimeContextValue>(() => ({
    status,
    summary: summaryQuery.data ?? null,
    send,
    subscribe,
    refreshSummary,
  }), [refreshSummary, send, status, subscribe, summaryQuery.data]);

  return <RealtimeContext.Provider value={value}>{children}</RealtimeContext.Provider>;
}
