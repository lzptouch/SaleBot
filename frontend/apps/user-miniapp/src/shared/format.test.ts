import { describe, expect, it } from "vitest";

import { formatCount, formatPrice, resolveAssetUrl } from "./format";

describe("format helpers", () => {
  it("formats prices with two decimals", () => {
    expect(formatPrice(12.5)).toBe("¥12.50");
    expect(formatPrice("99")).toBe("¥99.00");
    expect(formatPrice(Number.NaN)).toBe("¥0.00");
  });

  it("formats sales count", () => {
    expect(formatCount(9999)).toBe("9999");
    expect(formatCount(12345)).toBe("1.2万");
    expect(formatCount(undefined)).toBe("0");
  });

  it("resolves relative image URLs against the API origin", () => {
    expect(resolveAssetUrl("/uploads/a.png")).toBe("http://127.0.0.1:8100/uploads/a.png");
    expect(resolveAssetUrl("https://cdn.example.com/a.png")).toBe("https://cdn.example.com/a.png");
    expect(resolveAssetUrl("")).toBe("");
  });
});
