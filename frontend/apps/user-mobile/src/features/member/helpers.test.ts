import { describe, expect, it } from "vitest";

import { levelDiscountLabel, luckdrawResultMessage, memberProgress } from "./helpers";
import type { MemberProfile } from "./types";

const profile = (growth: number, nextThreshold?: number): MemberProfile => ({
  account_id: "acc_test",
  growth_value: growth,
  total_consume: 0,
  level: { id: "l1", name: "银卡", growth_threshold: 100, discount_rate: 0.95 },
  next_level: nextThreshold
    ? { id: "l2", name: "金卡", growth_threshold: nextThreshold, gap: nextThreshold - growth }
    : null,
});

describe("会员等级进度", () => {
  it("计算当前等级到下一等级之间的进度并封顶", () => {
    expect(memberProgress(profile(100, 500))).toBe(0);
    expect(memberProgress(profile(300, 500))).toBe(0.5);
    expect(memberProgress(profile(700, 500))).toBe(1);
  });

  it("最高等级进度为 1", () => {
    expect(memberProgress(profile(999))).toBe(1);
  });
});

describe("会员与抽奖展示文案", () => {
  it("折扣与抽奖结果覆盖积分、优惠券、实物和未中奖", () => {
    expect(levelDiscountLabel(0.92)).toBe("9.2 折");
    expect(levelDiscountLabel(1)).toBe("无折扣");
    expect(luckdrawResultMessage({ result: "none", prize_type: "none", prize_name: "谢谢参与" })).toContain("谢谢参与");
    expect(luckdrawResultMessage({ result: "won", prize_type: "integral", prize_name: "50 积分" })).toBe("恭喜获得 50 积分！");
    expect(luckdrawResultMessage({ result: "won", prize_type: "coupon", prize_name: "满减券" })).toContain("我的优惠券");
    expect(luckdrawResultMessage({ result: "pending_fulfillment", prize_type: "product", prize_name: "键盘" })).toContain("发货");
  });
});
