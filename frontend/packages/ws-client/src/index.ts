export type WsEvent = {
  v?: number;
  id?: string;
  type: string;
  domain?: string;
  ts?: number;
  data?: any;
  ref?: Record<string, string>;
};

export type WsStatus = "connecting" | "online" | "offline";

type Handler = (event: WsEvent) => void;
type StatusHandler = (status: WsStatus) => void;

import { getClientApp } from "@salebot/api-client";

const HEARTBEAT_INTERVAL_MS = 25_000;
const PONG_TIMEOUT_MS = 60_000;
const SEEN_CACHE_SIZE = 500;

export class SaleBotSocket {
  private socket: WebSocket | null = null;
  private handlers = new Map<string, Set<Handler>>();
  private statusHandlers = new Set<StatusHandler>();
  private attempts = 0;
  private closedByUser = false;
  private timer: number | undefined;
  private pingTimer: number | undefined;
  private pongTimer: number | undefined;
  private seenIds = new Set<string>();

  constructor(private readonly path = "/ws") {}

  private emitStatus(status: WsStatus) {
    this.statusHandlers.forEach((handler) => handler(status));
  }

  private clearHeartbeat() {
    if (this.pingTimer) window.clearInterval(this.pingTimer);
    if (this.pongTimer) window.clearTimeout(this.pongTimer);
    this.pingTimer = undefined;
    this.pongTimer = undefined;
  }

  private startHeartbeat() {
    this.clearHeartbeat();
    this.pingTimer = window.setInterval(() => {
      if (this.socket?.readyState !== WebSocket.OPEN) return;
      this.send("ping", "system");
      if (this.pongTimer) window.clearTimeout(this.pongTimer);
      this.pongTimer = window.setTimeout(() => {
        this.socket?.close();
      }, PONG_TIMEOUT_MS);
    }, HEARTBEAT_INTERVAL_MS);
  }

  connect() {
    this.closedByUser = false;
    this.emitStatus("connecting");
    const protocol = window.location.protocol === "https:" ? "wss" : "ws";
    const sep = this.path.includes("?") ? "&" : "?";
    this.socket = new WebSocket(`${protocol}://${window.location.host}${this.path}${sep}app=${encodeURIComponent(getClientApp())}`);
    this.socket.onopen = () => {
      this.attempts = 0;
      this.emitStatus("online");
      this.startHeartbeat();
    };
    this.socket.onmessage = (message) => {
      try {
        const event = JSON.parse(message.data) as WsEvent;
        if (event.type === "pong") {
          if (this.pongTimer) window.clearTimeout(this.pongTimer);
          this.pongTimer = undefined;
          return;
        }
        if (event.id && event.type !== "message.delta") {
          if (this.seenIds.has(event.id)) return;
          this.seenIds.add(event.id);
          if (this.seenIds.size > SEEN_CACHE_SIZE) {
            const oldest = this.seenIds.values().next().value;
            if (oldest !== undefined) this.seenIds.delete(oldest);
          }
        }
        this.handlers.get(event.type)?.forEach((handler) => handler(event));
        this.handlers.get("*")?.forEach((handler) => handler(event));
      } catch { /* ignore malformed frames */ }
    };
    this.socket.onclose = (event) => {
      this.clearHeartbeat();
      this.emitStatus("offline");
      if (this.closedByUser) return;
      if (event.code === 4001) {
        this.closedByUser = true;
        window.dispatchEvent(new CustomEvent("salebot:unauthorized"));
        return;
      }
      const jitter = Math.floor(Math.random() * 301);
      const delay = Math.min(30000, 1000 * 2 ** this.attempts++) + jitter;
      this.timer = window.setTimeout(() => this.connect(), delay);
    };
    this.socket.onerror = () => this.socket?.close();
  }

  on(type: string, handler: Handler) {
    if (!this.handlers.has(type)) this.handlers.set(type, new Set());
    this.handlers.get(type)!.add(handler);
    return () => this.handlers.get(type)?.delete(handler);
  }

  onStatus(handler: StatusHandler) {
    this.statusHandlers.add(handler);
    return () => this.statusHandlers.delete(handler);
  }

  send(type: string, domain: string, data: any = {}, ref: Record<string, string> = {}) {
    if (this.socket?.readyState !== WebSocket.OPEN) return false;
    this.socket.send(JSON.stringify({ v: 1, id: `evt_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`, type, domain, ts: Date.now(), data, ref }));
    return true;
  }

  close() {
    this.closedByUser = true;
    if (this.timer) window.clearTimeout(this.timer);
    this.clearHeartbeat();
    this.socket?.close();
    this.emitStatus("offline");
  }
}
