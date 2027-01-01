import { describe, expect, it } from "vitest";

import { WITHDRAW_STATUS_LABELS, withdrawStatusTone } from "./types";

describe("提现状态展示", () => {
  it("状态标签与色调", () => {
    expect(WITHDRAW_STATUS_LABELS.pending).toBe("待审核");
    expect(WITHDRAW_STATUS_LABELS.paid).toBe("已到账");
    expect(withdrawStatusTone("paid")).toBe("success");
    expect(withdrawStatusTone("pending")).toBe("warning");
    expect(withdrawStatusTone("failed")).toBe("danger");
    expect(withdrawStatusTone("cancelled")).toBe("default");
  });
});
