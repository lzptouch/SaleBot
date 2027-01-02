import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad, useRouter, useShareAppMessage } from "@tarojs/taro";
import { useCallback, useState } from "react";

import {
  applyDistribution,
  bindDistribution,
  getDistributionBills,
  getDistributionCommissions,
  getDistributionOverview,
  getDistributionStatus,
  getDistributionTeam,
} from "@/shared/api";
import type {
  DistributionCommission,
  DistributionMonthBill,
  DistributionOverview,
  DistributionTeamItem,
} from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

function decode(value: string | undefined): string {
  if (!value) return "";
  try {
    return decodeURIComponent(value);
  } catch {
    return value;
  }
}

const APPLICATION_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "已通过",
  rejected: "已驳回",
};

const COMMISSION_LABELS: Record<string, string> = {
  pending: "待结算",
  settled: "已结算",
  invalid: "已失效",
};

export default function DistributionPage() {
  const router = useRouter();
  const [overview, setOverview] = useState<DistributionOverview | null>(null);
  const [latestApplication, setLatestApplication] = useState<{ status: string; reviewer_note?: string } | null>(null);
  const [team, setTeam] = useState<DistributionTeamItem[]>([]);
  const [commissions, setCommissions] = useState<DistributionCommission[]>([]);
  const [bills, setBills] = useState<DistributionMonthBill[]>([]);
  const [bindCode, setBindCode] = useState(decode(router.params.invite_code));
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");

  useShareAppMessage(() => ({
    title: "邀请你加入 SaleBot 优选商城",
    path: `/pages/distribution/index?invite_code=${encodeURIComponent(overview?.invite_code || "")}`,
  }));

  const load = useCallback(async () => {
    try {
      const [data, status] = await Promise.all([getDistributionOverview(), getDistributionStatus()]);
      setOverview(data);
      setLatestApplication(status.latest_application || null);
      if (data.enabled && data.member) {
        const [teamData, commissionData, billData] = await Promise.all([
          getDistributionTeam().catch(() => ({ items: [] })),
          getDistributionCommissions().catch(() => ({ items: [] })),
          getDistributionBills().catch(() => ({ items: [] })),
        ]);
        setTeam(teamData.items || []);
        setCommissions(commissionData.items || []);
        setBills(billData.items || []);
      }
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "分销信息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const apply = async () => {
    if (busy) return;
    setBusy("apply");
    setError("");
    try {
      const result = await applyDistribution();
      void Taro.showToast({ title: result.status === "approved" ? "已开通分销" : "申请已提交", icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "分销申请失败");
    } finally {
      setBusy("");
    }
  };

  const bind = async () => {
    if (busy) return;
    if (!bindCode.trim()) {
      setError("请输入邀请码");
      return;
    }
    setBusy("bind");
    setError("");
    try {
      await bindDistribution(bindCode.trim());
      setBindCode("");
      void Taro.showToast({ title: "邀请关系已绑定", icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "绑定邀请关系失败");
    } finally {
      setBusy("");
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载分销中心…</Text></View>;
  if (!overview) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "分销中心不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  const pendingApplication = latestApplication?.status === "pending";
  const isMember = Boolean(overview.member);
  const inviteCode = overview.invite_code || overview.member?.invite_code || "";
  const parentBound = Boolean(overview.parent_account_id || overview.member?.parent_account_id);

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">DISTRIBUTION</Text>
      <Text className="shop-title">分销中心</Text>
      <Text className="commerce-subtitle">分享推广、团队关系与佣金结算</Text>
      {!overview.enabled ? (
        <View className="card shop-notice"><Text>分销功能暂未开启，请联系运营。</Text></View>
      ) : null}

      {!isMember ? (
        <View className="profile-section card">
          <Text className="profile-section-title">申请分销资格</Text>
          <Text className="address-text">开通后可在个人中心推广商品，获得有效订单对应的佣金；佣金、提现与团队规则以平台审核和展示为准。</Text>
          {latestApplication ? (
            <Text className="address-text">最近申请：{APPLICATION_LABELS[latestApplication.status] || latestApplication.status}{latestApplication.reviewer_note ? ` · ${latestApplication.reviewer_note}` : ""}</Text>
          ) : null}
          <Button className="primary-button" style={{ marginTop: "20px" }} loading={busy === "apply"} disabled={Boolean(busy) || pendingApplication || !overview.enabled} onClick={() => void apply()}>
            {pendingApplication ? "申请审核中" : "申请开通分销"}
          </Button>
        </View>
      ) : null}

      {isMember ? (
        <>
          <View className="member-hero">
            <Text className="member-level">{overview.level?.name || overview.member?.level?.name || "分销会员"} · 佣金比例 {Number(overview.level?.ratio || overview.member?.level?.ratio || 0)}</Text>
            <Text className="member-growth">{formatPrice(overview.wallet.available)}</Text>
            <Text className="member-next">可提现余额 · 已结算 {formatPrice(overview.commission.settled)} · 待结算 {formatPrice(overview.commission.pending)}</Text>
            <Text className="member-next">订单 {overview.order_count} 笔 · 邀请 {overview.invite_count} 人 · 团队 {overview.fans.total} 人</Text>
          </View>
          <View className="cart-entry-row">
            <View className="cart-entry" onClick={() => void Taro.navigateTo({ url: "/pages/withdraw/index" })}>申请提现</View>
            <View className="cart-entry" onClick={() => void Taro.setClipboardData({ data: inviteCode })}>复制邀请码</View>
          </View>
          <Button className="primary-button" style={{ marginTop: "18px" }} openType="share">分享邀请小程序</Button>
          <Text className="auth-note">邀请码：{inviteCode}</Text>

          {!parentBound ? (
            <>
              <Text className="section-caption">绑定上级邀请码</Text>
              <View className="cart-entry-row">
                <Input className="field-input" value={bindCode} placeholder="填写邀请人邀请码" onInput={(event) => setBindCode(event.detail.value)} />
                <Button className="secondary-button" style={{ width: "200px" }} loading={busy === "bind"} disabled={Boolean(busy)} onClick={() => void bind()}>绑定</Button>
              </View>
            </>
          ) : null}

          <Text className="section-caption">团队成员</Text>
          {team.length ? (
            <View className="card" style={{ overflow: "hidden" }}>
              {team.slice(0, 20).map((member) => (
                <View key={`${member.account_id}-${member.depth}`} className="summary-line" style={{ padding: "18px 24px" }}>
                  <Text>{member.display_name || "团队成员"}</Text>
                  <Text className="address-text" style={{ marginTop: 0 }}>第 {member.depth} 级</Text>
                </View>
              ))}
            </View>
          ) : <Text className="address-text">暂无团队成员</Text>}

          <Text className="section-caption">佣金明细</Text>
          {commissions.length ? (
            <View className="card" style={{ overflow: "hidden" }}>
              {commissions.slice(0, 20).map((item) => (
                <View key={item.id} className="summary-line" style={{ padding: "18px 24px", alignItems: "flex-start" }}>
                  <View>
                    <Text style={{ display: "block", fontWeight: "600" }}>{item.item?.title || "分销订单"}</Text>
                    <Text style={{ display: "block", marginTop: "6px", color: "#94a3b8", fontSize: "21px" }}>{item.order?.order_no || ""}</Text>
                  </View>
                  <View style={{ textAlign: "right" }}>
                    <Text style={{ display: "block", color: "#059669", fontWeight: "800" }}>+{formatPrice(item.commission_amount)}</Text>
                    <Text style={{ display: "block", marginTop: "6px", color: "#94a3b8", fontSize: "21px" }}>{COMMISSION_LABELS[item.status] || item.status}</Text>
                  </View>
                </View>
              ))}
            </View>
          ) : <Text className="address-text">暂无佣金记录</Text>}

          <Text className="section-caption">月账单</Text>
          {bills.length ? (
            <View className="card" style={{ overflow: "hidden" }}>
              {bills.slice(0, 12).map((bill) => (
                <View key={bill.month} className="summary-line" style={{ padding: "18px 24px" }}>
                  <Text>{bill.month}</Text>
                  <Text>订单 {bill.order_count} · 佣金 {formatPrice(bill.commission_total)}</Text>
                </View>
              ))}
            </View>
          ) : <Text className="address-text">暂无月账单</Text>}
        </>
      ) : null}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
