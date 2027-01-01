import { describe, expect, it } from "vitest";

import {
  commissionStatusTone,
  distributionLevelCondition,
  type DistributionLevel,
} from "./types";

const baseLevel: DistributionLevel = {
  id: "mdlvl_test",
  name: "L1",
  level: 1,
  ratio: 0.05,
  condition_type: "none",
  condition_value: 0,
  status: "on",
};

describe("分销展示辅助", () => {
  it("佣金状态色调区分已结算、待结算和失效", () => {
    expect(commissionStatusTone("settled")).toBe("success");
    expect(commissionStatusTone("pending")).toBe("warning");
    expect(commissionStatusTone("invalid")).toBe("danger");
  });

  it("各等级升级条件文案", () => {
    expect(distributionLevelCondition(baseLevel)).toBe("无升级条件");
    expect(distributionLevelCondition({ ...baseLevel, condition_type: "order_count", condition_value: 3 })).toContain("3");
    expect(distributionLevelCondition({ ...baseLevel, condition_type: "invite_count", condition_value: 10 })).toContain("邀请人数");
    expect(distributionLevelCondition({ ...baseLevel, condition_type: "commission", condition_value: 100 })).toContain("¥100");
  });
});
