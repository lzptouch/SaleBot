import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { getPointFlows, getPoints } from "@/shared/api";
import type { PointAccount, PointFlow } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

const REASON_LABELS: Record<string, string> = {
  order_pay: "订单支付奖励",
  points_refund: "退款扣回积分",
  sign: "每日签到",
  luckdraw: "积分抽奖",
  points_redeem: "订单抵扣",
};

export default function PointsPage() {
  const [account, setAccount] = useState<PointAccount | null>(null);
  const [flows, setFlows] = useState<PointFlow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      const [summary, records] = await Promise.all([getPoints(), getPointFlows()]);
      setAccount(summary);
      setFlows(records.items || []);
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "积分信息加载失败");
    } finally {
      setLoading(false);
    }
  });

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载积分…</Text></View>;
  if (!account) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "积分信息不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">POINTS</Text>
      <Text className="shop-title">积分明细</Text>
      <Text className="commerce-subtitle">积分可抵扣订单金额，具体比例以结算页为准</Text>
      <View className="member-hero">
        <Text className="member-level">可用积分</Text>
        <Text className="member-growth">{account.balance}</Text>
        <Text className="member-next">累计获得 {account.total_earned} 积分 · 当前等级 {account.level}</Text>
        {account.next_level ? <Text className="member-next">距 {account.next_level.name} 还需 {account.next_level.gap} 分</Text> : null}
      </View>
      <Text className="section-caption">积分流水</Text>
      {flows.length ? (
        <View className="card" style={{ overflow: "hidden" }}>
          {flows.map((flow) => (
            <View key={flow.id} className="summary-line" style={{ padding: "20px 24px", alignItems: "flex-start" }}>
              <View>
                <Text style={{ display: "block", color: "#0f172a", fontWeight: "600" }}>{REASON_LABELS[flow.reason] || flow.reason}</Text>
                <Text style={{ display: "block", marginTop: "6px", color: "#94a3b8", fontSize: "21px" }}>{flow.created_at?.slice(0, 16).replace("T", " ") || ""}</Text>
              </View>
              <View style={{ textAlign: "right" }}>
                <Text style={{ display: "block", color: flow.change >= 0 ? "#059669" : "#dc2626", fontWeight: "800", fontSize: "28px" }}>{flow.change >= 0 ? "+" : ""}{flow.change}</Text>
                <Text style={{ display: "block", marginTop: "6px", color: "#94a3b8", fontSize: "21px" }}>余额 {flow.balance_after}</Text>
              </View>
            </View>
          ))}
        </View>
      ) : (
        <View className="card empty-box"><Text>暂无积分流水</Text></View>
      )}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
