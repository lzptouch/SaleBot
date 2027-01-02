import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getSignCalendar, signToday } from "@/shared/api";
import type { SignCalendar } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

export default function SignPage() {
  const [calendar, setCalendar] = useState<SignCalendar | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      setCalendar(await getSignCalendar());
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "签到信息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const sign = async () => {
    if (busy || calendar?.signed_today) return;
    setBusy(true);
    setError("");
    try {
      const result = await signToday() as { already_signed?: boolean; reward_integral?: number; reward_growth?: number };
      void Taro.showToast({ title: result.already_signed ? "今日已签到" : `签到成功 +${result.reward_integral || 0} 积分`, icon: "none" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "签到失败");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载签到信息…</Text></View>;
  if (!calendar) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "签到信息不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">DAILY CHECK-IN</Text>
      <Text className="shop-title">每日签到</Text>
      <Text className="commerce-subtitle">{calendar.month} · 连续 {calendar.continuous_days} 天 · 累计 {calendar.total_days} 天</Text>
      <View className="member-hero">
        <Text className="member-level">今日 {calendar.signed_today ? "已签到" : "尚未签到"}</Text>
        <Text className="member-growth">{calendar.continuous_days} 天</Text>
        <Text className="member-next">每天签到可获得积分与成长值，连续签到奖励按后台规则执行。</Text>
      </View>
      <Button className="primary-button" style={{ marginTop: "24px" }} loading={busy} disabled={busy || calendar.signed_today} onClick={() => void sign()}>
        {calendar.signed_today ? "今日已签到" : "立即签到"}
      </Button>
      <Text className="section-caption">奖励规则</Text>
      <View className="card" style={{ overflow: "hidden" }}>
        {calendar.rules.map((rule) => (
          <View key={rule.id} className="summary-line" style={{ padding: "20px 24px" }}>
            <Text>第 {rule.days} 天</Text>
            <Text>+{rule.reward_integral} 积分 · +{rule.reward_growth} 成长值</Text>
          </View>
        ))}
      </View>
      <Text className="section-caption">本月已签到</Text>
      <View className="card shop-notice" style={{ marginTop: 0 }}>
        <Text>{calendar.records.length ? calendar.records.map((item) => item.sign_date.slice(5)).join("、") : "本月还没有签到记录"}</Text>
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
