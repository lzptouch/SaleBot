import { afterEach, describe, expect, it, vi } from "vitest";

import { MobileSocket } from "./MobileSocket";

class FakeSocket {
  readyState = 0;
  sent: string[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  onclose: ((event: { code: number }) => void) | null = null;
  onerror: ((event: unknown) => void) | null = null;

  constructor(public readonly url: string) {}

  open() {
    this.readyState = 1;
    this.onopen?.();
  }

  receive(message: unknown) {
    this.onmessage?.({ data: JSON.stringify(message) });
  }

  send(data: string) {
    this.sent.push(data);
  }

  close(code = 1000) {
    this.readyState = 3;
    this.onclose?.({ code });
  }
}

async function flushAsync() {
  await Promise.resolve();
  await Promise.resolve();
}

afterEach(() => {
  vi.useRealTimers();
});

describe("MobileSocket", () => {
  it("使用一次性 ticket 建连、发送事件，并按事件 id 去重", async () => {
    const created: FakeSocket[] = [];
    const statuses: string[] = [];
    const socket = new MobileSocket({
      getTicket: async () => "ticket-1",
      buildUrl: (ticket) => `ws://test/ws?ticket=${ticket}`,
      socketFactory: (url) => {
        const fake = new FakeSocket(url);
        created.push(fake);
        return fake;
      },
      onStatus: (status) => statuses.push(status),
    });
    const finalHandler = vi.fn();
    const deltaHandler = vi.fn();
    socket.on("message.final", finalHandler);
    socket.on("message.delta", deltaHandler);

    socket.connect();
    await flushAsync();
    expect(created).toHaveLength(1);
    expect(created[0].url).toBe("ws://test/ws?ticket=ticket-1");
    created[0].open();
    expect(statuses).toEqual(["connecting", "online"]);

    created[0].receive({ type: "message.final", id: "e1", data: { text: "a" } });
    created[0].receive({ type: "message.final", id: "e1", data: { text: "a" } });
    created[0].receive({ type: "message.delta", id: "d1", data: { content: "a" } });
    created[0].receive({ type: "message.delta", id: "d1", data: { content: "b" } });
    created[0].receive({ type: "pong" });

    expect(finalHandler).toHaveBeenCalledTimes(1);
    expect(deltaHandler).toHaveBeenCalledTimes(2);
    expect(socket.send("message.send", "service", { text: "hi" }, { session_id: "s1" })).toBe(true);
    expect(JSON.parse(created[0].sent[0])).toMatchObject({
      type: "message.send",
      domain: "service",
      data: { text: "hi" },
      ref: { session_id: "s1" },
    });
    socket.close();
    expect(socket.send("ping", "system")).toBe(false);
    expect(statuses.at(-1)).toBe("offline");
  });

  it("服务端断开后自动重连，用户主动关闭后不重连", async () => {
    vi.useFakeTimers();
    const created: FakeSocket[] = [];
    const socket = new MobileSocket({
      getTicket: async () => `ticket-${created.length + 1}`,
      buildUrl: (ticket) => `ws://test/ws?ticket=${ticket}`,
      socketFactory: (url) => {
        const fake = new FakeSocket(url);
        created.push(fake);
        return fake;
      },
      random: () => 0,
    });

    socket.connect();
    await flushAsync();
    created[0].open();
    created[0].close(1006);
    await vi.advanceTimersByTimeAsync(999);
    expect(created).toHaveLength(1);
    await vi.advanceTimersByTimeAsync(1);
    await flushAsync();
    expect(created).toHaveLength(2);
    expect(created[1].url).toBe("ws://test/ws?ticket=ticket-2");
    created[1].open();

    socket.close();
    await vi.advanceTimersByTimeAsync(60_000);
    expect(created).toHaveLength(2);
  });
});
