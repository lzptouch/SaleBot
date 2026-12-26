import { describe, expect, it } from "vitest";
import { remainingSeconds } from "./AssignmentDialog";

describe("remainingSeconds", () => {
  it("按服务端截止时间向上取整剩余秒数", () => {
    const now = Date.parse("2026-12-13T12:00:00Z");
    expect(remainingSeconds("2026-12-13T12:00:10Z", now)).toBe(10);
    expect(remainingSeconds("2026-12-13T12:00:10.200Z", now)).toBe(11);
  });

  it("已过期返回 0，非法时间回退默认秒数", () => {
    const now = Date.parse("2026-12-13T12:00:12Z");
    expect(remainingSeconds("2026-12-13T12:00:10Z", now)).toBe(0);
    expect(remainingSeconds("not-a-date", now)).toBe(60);
  });
});
