import { beforeEach, describe, expect, it, vi } from "vitest";

const storage = vi.hoisted(() => ({ value: null as string | null }));

vi.mock("../storage/secureValue", () => ({
  readSecureValue: vi.fn(async () => storage.value),
  writeSecureValue: vi.fn(async (_key: string, value: string) => {
    storage.value = value;
  }),
  removeSecureValue: vi.fn(async () => {
    storage.value = null;
  }),
}));

import {
  acceptPrivacyConsent,
  getPrivacyConsent,
  hasCurrentPrivacyConsent,
  PRIVACY_CONSENT_VERSION,
} from "./consent";

describe("隐私同意记录", () => {
  beforeEach(() => {
    storage.value = null;
    vi.clearAllMocks();
  });

  it("首次启动没有记录，接受后保存版本与时间", async () => {
    expect(await getPrivacyConsent()).toBeNull();
    expect(await hasCurrentPrivacyConsent()).toBe(false);

    const accepted = await acceptPrivacyConsent();
    expect(accepted.version).toBe(PRIVACY_CONSENT_VERSION);
    expect(Number.isNaN(Date.parse(accepted.acceptedAt))).toBe(false);
    expect(await hasCurrentPrivacyConsent()).toBe(true);
  });

  it("旧版本需要重新同意", async () => {
    storage.value = JSON.stringify({ version: "old-v0", acceptedAt: "2026-01-01T00:00:00.000Z" });
    expect(await hasCurrentPrivacyConsent()).toBe(false);
  });

  it("损坏的记录会清除并重新进入同意流程", async () => {
    storage.value = "{not-json";
    expect(await getPrivacyConsent()).toBeNull();
    expect(storage.value).toBeNull();
  });
});
