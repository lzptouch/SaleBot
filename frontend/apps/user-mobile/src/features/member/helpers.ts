import type { LuckdrawRecord, MemberProfile } from "./types";

/** 会员等级进度：从当前等级门槛到下一等级门槛的完成比例。 */
export function memberProgress(profile: MemberProfile): number {
  if (!profile.next_level) return 1;
  const start = Number(profile.level?.growth_threshold ?? 0);
  const end = Number(profile.next_level.growth_threshold ?? 0);
  if (end <= start) return 0;
  return Math.max(0, Math.min(1, (Number(profile.growth_value ?? 0) - start) / (end - start)));
}

export function levelDiscountLabel(discountRate?: number | null): string {
  const rate = Number(discountRate ?? 1);
  if (!Number.isFinite(rate) || rate >= 1) return "无折扣";
  return `${(rate * 10).toFixed(1)} 折`;
}

export function luckdrawResultMessage(record: Pick<LuckdrawRecord, "result" | "prize_type" | "prize_name">): string {
  if (record.result === "none") return "谢谢参与，下次再试试～";
  if (record.prize_type === "integral") return `恭喜获得 ${record.prize_name}！`;
  if (record.prize_type === "coupon") return `恭喜获得优惠券：${record.prize_name}，已放入「我的优惠券」`;
  if (record.prize_type === "product") return `恭喜获得商品：${record.prize_name}，工作人员将尽快联系发货`;
  return `恭喜获得 ${record.prize_name}`;
}
