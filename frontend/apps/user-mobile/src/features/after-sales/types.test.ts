import { describe, expect, it } from "vitest";

import {
  AFTER_SALE_STATUS_LABELS,
  REAPPLY_STATUSES,
  afterSaleStatusTone,
  refundTypeLabel,
} from "./types";

describe("售后状态展示", () => {
  it("区分仅退款、退货退款与可重提状态", () => {
    expect(refundTypeLabel("refund_only")).toBe("仅退款");
    expect(refundTypeLabel("return_refund")).toBe("退货退款");
    expect(REAPPLY_STATUSES).toEqual(["rejected", "cancelled", "receipt_rejected"]);
  });

  it("退款完成显示成功，失败或拒绝显示危险色", () => {
    expect(AFTER_SALE_STATUS_LABELS.refunded).toBe("已退款");
    expect(AFTER_SALE_STATUS_LABELS.receipt_rejected).toBe("商家拒绝收货");
    expect(afterSaleStatusTone("refunded")).toBe("success");
    expect(afterSaleStatusTone("receipt_rejected")).toBe("danger");
    expect(afterSaleStatusTone("approved")).toBe("warning");
    expect(afterSaleStatusTone("settled")).toBe("default");
  });
});
