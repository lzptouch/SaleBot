import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  DRAFT_TTL_MS,
  clearDraft,
  createDraftBinding,
  deleteDraftsByPrefix,
  listDraftKeys,
  loadDraft,
  saveDraft,
  sweepDrafts,
} from "./draft";

describe("draft storage（无 IndexedDB 时降级内存态）", () => {
  beforeEach(() => {
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
  });

  it("保存、读取与清除草稿", async () => {
    await saveDraft("service:s1", "我想查物流");
    expect(await loadDraft("service:s1")).toBe("我想查物流");
    await clearDraft("service:s1");
    expect(await loadDraft("service:s1")).toBe("");
  });

  it("按会话隔离并 300ms 防抖写入", async () => {
    let current = "";
    const binding = createDraftBinding((text) => { current = text; });
    binding.switchKey("service:s1");
    await vi.runAllTimersAsync();
    binding.update("第一段");
    binding.update("第二段");
    expect(await loadDraft("service:s1")).toBe("");
    await vi.advanceTimersByTimeAsync(300);
    expect(await loadDraft("service:s1")).toBe("第二段");

    binding.switchKey("service:s2");
    await vi.runAllTimersAsync();
    expect(current).toBe("");
    binding.update("会话二草稿");
    await vi.advanceTimersByTimeAsync(300);
    binding.switchKey("service:s1");
    await vi.runAllTimersAsync();
    expect(current).toBe("第二段");
    binding.clear();
    await vi.runAllTimersAsync();
    expect(await loadDraft("service:s1")).toBe("");
    expect(await loadDraft("service:s2")).toBe("会话二草稿");
    binding.dispose();
  });

  it("异步草稿返回前用户已输入时不覆盖输入", async () => {
    let loaded: string | null = null;
    let resolveLoad!: (value: string) => void;
    const binding = createDraftBinding(
      (text) => { loaded = text; },
      300,
      () => new Promise<string>((resolve) => { resolveLoad = resolve; }),
    );
    binding.switchKey("sales:u1");
    binding.update("你好");
    resolveLoad("");
    await Promise.resolve();
    await Promise.resolve();
    expect(loaded).toBeNull();
    binding.dispose();
  });

  it("草稿超过 TTL 后读取自动清除", async () => {
    vi.setSystemTime(new Date("2027-01-01T00:00:00Z"));
    const key = "user:ttl-user:sales:ttl-thread";
    await saveDraft(key, "过期草稿");
    vi.setSystemTime(new Date(Date.now() + DRAFT_TTL_MS + 1));
    expect(await loadDraft(key)).toBe("");
    expect(await listDraftKeys("user:ttl-user:")).not.toContain(key);
  });

  it("按账号前缀清理草稿，不影响其他账号并清除旧格式键", async () => {
    const ownKey = "user:clear-user:sales:clear-thread";
    const otherKey = "user:keep-user:sales:clear-thread";
    await saveDraft(ownKey, "自己的草稿");
    await saveDraft(otherKey, "别人的草稿");
    await saveDraft("service:legacy-session", "旧格式草稿");
    expect(await deleteDraftsByPrefix("user:clear-user:")).toBe(1);
    expect(await loadDraft(ownKey)).toBe("");
    expect(await loadDraft(otherKey)).toBe("别人的草稿");
    expect(await sweepDrafts()).toBeGreaterThanOrEqual(1);
    expect(await loadDraft("service:legacy-session")).toBe("");
  });
});
