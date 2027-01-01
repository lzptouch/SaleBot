export type RealtimeEvent = {
  v?: number;
  id?: string;
  type: string;
  domain?: string;
  ts?: number;
  data?: any;
  ref?: Record<string, string>;
};

export type RealtimeStatus = "connecting" | "online" | "offline";

type EventHandler = (event: RealtimeEvent) => void;
type StatusHandler = (status: RealtimeStatus) => void;

type SocketLike = {
  readyState: number;
  send(data: string): void;
  close(code?: number, reason?: string): void;
  onopen: (() => void) | null;
  onmessage: ((event: { data: string }) => void) | null;
  onclose: ((event: { code: number }) => void) | null;
  onerror: ((event: unknown) => void) | null;
};

type MobileSocketOptions = {
  getTicket: () => Promise<string>;
  buildUrl: (ticket: string) => string;
  socketFactory?: (url: string) => SocketLike;
  onStatus?: (status: RealtimeStatus) => void;
  random?: () => number;
};

const OPEN = 1;
const HEARTBEAT_INTERVAL_MS = 25_000;
const PONG_TIMEOUT_MS = 60_000;
const SEEN_CACHE_SIZE = 500;

export class MobileSocket {
  private socket: SocketLike | null = null;
  private handlers = new Map<string, Set<EventHandler>>();
  private statusHandlers = new Set<StatusHandler>();
  private seenIds = new Set<string>();
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null;
  private pingTimer: ReturnType<typeof setInterval> | null = null;
  private pongTimer: ReturnType<typeof setTimeout> | null = null;
  private attempts = 0;
  private closedByUser = false;
  private connecting = false;
  private readonly socketFactory: (url: string) => SocketLike;
  private readonly random: () => number;

  constructor(private readonly options: MobileSocketOptions) {
    this.socketFactory = options.socketFactory ?? ((url) => new WebSocket(url) as unknown as SocketLike);
    this.random = options.random ?? Math.random;
  }

  connect(): void {
    this.closedByUser = false;
    if (this.socket || this.connecting) return;
    this.clearReconnect();
    void this.open();
  }

  close(): void {
    this.closedByUser = true;
    this.connecting = false;
    this.clearReconnect();
    this.clearHeartbeat();
    const socket = this.socket;
    this.socket = null;
    try {
      socket?.close(1000, "client closed");
    } catch {
      // 连接可能已经断开，关闭失败不影响本地清理。
    }
    this.emitStatus("offline");
  }

  send(type: string, domain: string, data: Record<string, unknown> = {}, ref: Record<string, string> = {}): boolean {
    if (!this.socket || this.socket.readyState !== OPEN) return false;
    try {
      this.socket.send(JSON.stringify({
        v: 1,
        id: `evt_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`,
        type,
        domain,
        ts: Date.now(),
        data,
        ref,
      }));
      return true;
    } catch {
      return false;
    }
  }

  on(type: string, handler: EventHandler): () => void {
    if (!this.handlers.has(type)) this.handlers.set(type, new Set());
    this.handlers.get(type)!.add(handler);
    return () => this.handlers.get(type)?.delete(handler);
  }

  onStatus(handler: StatusHandler): () => void {
    this.statusHandlers.add(handler);
    return () => this.statusHandlers.delete(handler);
  }

  private emitStatus(status: RealtimeStatus): void {
    this.options.onStatus?.(status);
    this.statusHandlers.forEach((handler) => handler(status));
  }

  private emit(event: RealtimeEvent): void {
    for (const handler of [...(this.handlers.get(event.type) ?? []), ...(this.handlers.get("*") ?? [])]) {
      try {
        handler(event);
      } catch {
        // 单个订阅者异常不能阻断其他会话/角标监听器。
      }
    }
  }

  private async open(): Promise<void> {
    if (this.closedByUser || this.connecting || this.socket) return;
    this.connecting = true;
    this.emitStatus("connecting");
    let url: string;
    try {
      const ticket = await this.options.getTicket();
      url = this.options.buildUrl(ticket);
    } catch {
      this.connecting = false;
      this.emitStatus("offline");
      this.scheduleReconnect();
      return;
    }
    if (this.closedByUser) {
      this.connecting = false;
      return;
    }

    let socket: SocketLike;
    try {
      socket = this.socketFactory(url);
    } catch {
      this.connecting = false;
      this.emitStatus("offline");
      this.scheduleReconnect();
      return;
    }
    this.socket = socket;
    socket.onopen = () => {
      if (this.socket !== socket) return;
      this.connecting = false;
      this.attempts = 0;
      this.emitStatus("online");
      this.startHeartbeat();
    };
    socket.onmessage = (message) => {
      if (this.socket !== socket) return;
      let event: RealtimeEvent;
      try {
        event = JSON.parse(message.data) as RealtimeEvent;
      } catch {
        return;
      }
      if (!event.type) return;
      if (event.type === "pong") {
        if (this.pongTimer) clearTimeout(this.pongTimer);
        this.pongTimer = null;
        return;
      }
      if (event.id && event.type !== "message.delta") {
        if (this.seenIds.has(event.id)) return;
        this.seenIds.add(event.id);
        if (this.seenIds.size > SEEN_CACHE_SIZE) {
          const oldest = this.seenIds.values().next().value;
          if (oldest) this.seenIds.delete(oldest);
        }
      }
      this.emit(event);
    };
    socket.onclose = () => {
      if (this.socket === socket) this.socket = null;
      this.connecting = false;
      this.clearHeartbeat();
      this.emitStatus("offline");
      if (!this.closedByUser) this.scheduleReconnect();
    };
    socket.onerror = () => {
      try {
        socket.close();
      } catch {
        // onclose 会负责重连，这里只确保连接被关闭。
      }
    };
  }

  private scheduleReconnect(): void {
    if (this.closedByUser || this.reconnectTimer) return;
    const delay = Math.min(30_000, 1_000 * 2 ** this.attempts) + Math.floor(this.random() * 300);
    this.attempts += 1;
    this.reconnectTimer = setTimeout(() => {
      this.reconnectTimer = null;
      void this.open();
    }, delay);
  }

  private clearReconnect(): void {
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
    this.reconnectTimer = null;
  }

  private startHeartbeat(): void {
    this.clearHeartbeat();
    this.pingTimer = setInterval(() => {
      if (!this.socket || this.socket.readyState !== OPEN) return;
      const sent = this.send("ping", "system");
      if (!sent) return;
      if (this.pongTimer) clearTimeout(this.pongTimer);
      this.pongTimer = setTimeout(() => {
        try {
          this.socket?.close();
        } catch {
          // onclose 处理重连。
        }
      }, PONG_TIMEOUT_MS);
    }, HEARTBEAT_INTERVAL_MS);
  }

  private clearHeartbeat(): void {
    if (this.pingTimer) clearInterval(this.pingTimer);
    if (this.pongTimer) clearTimeout(this.pongTimer);
    this.pingTimer = null;
    this.pongTimer = null;
  }
}
