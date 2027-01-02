import { describe, expect, it } from "vitest";

import { afterSaleStatusLabel, afterSaleTypeLabel, canReapplyAfterSale, needsReturnLogistics } from "./aftersale";

describe("after-sale helpers", () => {
  it("maps status and type labels", () => {
    expect(afterSaleStatusLabel("applied")).toBe("待审核");
    expect(afterSaleStatusLabel("refunded")).toBe("已退款");
    expect(afterSaleTypeLabel("return_refund")).toBe("退货退款");
    expect(afterSaleTypeLabel("refund_only")).toBe("仅退款");
  });

  it("decides when reapply and return logistics are allowed", () => {
    expect(canReapplyAfterSale("rejected")).toBe(true);
    expect(canReapplyAfterSale("applied")).toBe(false);
    expect(needsReturnLogistics("return_refund", "approved")).toBe(true);
    expect(needsReturnLogistics("refund_only", "approved")).toBe(false);
    expect(needsReturnLogistics("return_refund", "applied")).toBe(false);
  });
});
