import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { SaleBotSocket } from "./index";

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onmessage: ((ev: { data: string }) => void) | null = null;
  onclose: ((ev: { code: number }) => void) | null = null;
  onerror: (() => void) | null = null;
  sent: string[] = [];
  closed = false;

  constructor(public url: string) {
    MockWebSocket.instances.push(this);
  }
  send(data: string) { this.sent.push(data); }
  close(code = 1000) { this.closed = true; this.readyState = 3; this.onclose?.({ code }); }
  emitOpen() { this.readyState = 1; this.onopen?.(); }
  emitMessage(data: unknown) { this.onmessage?.({ data: JSON.stringify(data) }); }
}

describe("SaleBotSocket", () => {
  beforeEach(() => {
    vi.useFakeTimers();
    MockWebSocket.instances = [];
    vi.stubGlobal("WebSocket", MockWebSocket);
    vi.stubGlobal("window", {
      location: { protocol: "http:", host: "localhost:5273", port: "5273" },
      setInterval: globalThis.setInterval,
      clearInterval: globalThis.clearInterval,
      setTimeout: globalThis.setTimeout,
      clearTimeout: globalThis.clearTimeout,
      dispatchEvent: vi.fn(),
    });
  });
  afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

  it("连接地址自动携带 app 参数", () => {
    const s = new SaleBotSocket();
    s.connect();
    expect(MockWebSocket.instances[0].url).toContain("app=user");
    s.close();
  });

  it("25s 发送 ping，收到 pong 后清除看门狗", () => {
    const s = new SaleBotSocket();
    s.connect();
    const ws = MockWebSocket.instances[0];
    ws.emitOpen();
    vi.advanceTimersByTime(25_000);
    expect(ws.sent.some((x) => JSON.parse(x).type === "ping")).toBe(true);
    ws.emitMessage({ type: "pong" });
    vi.advanceTimersByTime(60_000);
    expect(ws.closed).toBe(false);
    s.close();
  });

  it("非流式事件按 id 去重", () => {
    const s = new SaleBotSocket();
    const handler = vi.fn();
    s.on("message.final", handler);
    s.connect();
    const ws = MockWebSocket.instances[0];
    ws.emitOpen();
    const frame = { id: "evt_1", type: "message.final", data: {} };
    ws.emitMessage(frame);
    ws.emitMessage(frame);
    expect(handler).toHaveBeenCalledTimes(1);
    s.close();
  });

  it("4001 关闭码停止重连并派发未授权事件", () => {
    const s = new SaleBotSocket();
    s.connect();
    const ws = MockWebSocket.instances[0];
    ws.emitOpen();
    ws.close(4001);
    vi.advanceTimersByTime(60_000);
    expect(MockWebSocket.instances).toHaveLength(1);
    expect(window.dispatchEvent).toHaveBeenCalled();
  });
});
