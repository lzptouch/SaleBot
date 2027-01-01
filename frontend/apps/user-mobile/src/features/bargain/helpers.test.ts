import { describe, expect, it } from "vitest";

import { effectiveBargainStatus, bargainStatusTone } from "./types";

describe("砍价发起状态展示", () => {
  it("进行中的发起已超过截止时间时显示为已过期", () => {
    expect(effectiveBargainStatus({ status: "ongoing", expired: true })).toBe("expired");
    expect(effectiveBargainStatus({ status: "ongoing", expired: false })).toBe("ongoing");
    expect(effectiveBargainStatus({ status: "success", expired: true })).toBe("success");
  });

  it("状态色调", () => {
    expect(bargainStatusTone("success")).toBe("success");
    expect(bargainStatusTone("ongoing")).toBe("primary");
    expect(bargainStatusTone("expired")).toBe("default");
  });
});
