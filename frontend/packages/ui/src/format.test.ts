import { describe, expect, it } from "vitest";
import { statusText } from "./format";

describe("statusText", () => {
  it("统一常见后台状态的中文文案", () => {
    expect(statusText("approved")).toBe("已通过");
    expect(statusText("pending")).toBe("待处理");
    expect(statusText("delivered")).toBe("已投递");
    expect(statusText("running")).toBe("运行中");
    expect(statusText("healthy")).toBe("健康");
    expect(statusText("recalled")).toBe("已撤回");
  });

  it("保留未知状态并优先使用业务定制文案", () => {
    expect(statusText("new_backend_state")).toBe("new_backend_state");
    expect(statusText("open", { open: "拼团中" })).toBe("拼团中");
    expect(statusText(undefined)).toBe("—");
  });
});
