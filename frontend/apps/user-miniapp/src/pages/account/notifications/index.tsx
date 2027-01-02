import { Button, Switch, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useState } from "react";

import { getNotificationPreferences, updateNotificationPreferences } from "@/shared/api";
import type { NotificationPreferences } from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

const ROWS: Array<{ key: keyof NotificationPreferences; title: string; subtitle: string; locked?: boolean }> = [
  { key: "message", title: "会话消息", subtitle: "销售顾问、售后客服或 AI 客服的新回复" },
  { key: "order", title: "订单状态", subtitle: "支付、发货、取消和退款完成等重要进展" },
  { key: "after_sale", title: "退款与售后", subtitle: "审核、退货签收和退款结果变化" },
  { key: "system", title: "系统与安全通知", subtitle: "账号与交易安全类通知，始终开启", locked: true },
  { key: "marketing", title: "营销活动", subtitle: "优惠活动、优惠券和运营推荐，默认关闭" },
];

export default function NotificationSettingsPage() {
  const [preferences, setPreferences] = useState<NotificationPreferences | null>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useLoad(async () => {
    if (!requireLogin()) return;
    try {
      setPreferences(await getNotificationPreferences());
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "通知偏好加载失败");
    } finally {
      setLoading(false);
    }
  });

  const toggle = (key: keyof NotificationPreferences, value: boolean) => {
    setPreferences((current) => current ? { ...current, [key]: key === "system" ? true : value } : current);
  };

  const save = async () => {
    if (!preferences || saving) return;
    setSaving(true);
    setError("");
    try {
      setPreferences(await updateNotificationPreferences({ ...preferences, system: true }));
      void Taro.showToast({ title: "通知偏好已保存", icon: "success" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "保存通知偏好失败");
    } finally {
      setSaving(false);
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载通知设置…</Text></View>;
  if (!preferences) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "通知偏好不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">NOTIFICATIONS</Text>
      <Text className="shop-title">通知设置</Text>
      <Text className="commerce-subtitle">控制站内提醒类别；微信订阅消息需要你在对应场景中单独授权</Text>
      <View className="card" style={{ marginTop: "24px", overflow: "hidden" }}>
        {ROWS.map((row) => (
          <View key={row.key} className="summary-line" style={{ padding: "22px 24px", alignItems: "center" }}>
            <View style={{ flex: 1 }}>
              <Text style={{ display: "block", color: "#0f172a", fontWeight: "700", fontSize: "27px" }}>{row.title}</Text>
              <Text style={{ display: "block", marginTop: "6px", color: "#64748b", fontSize: "22px" }}>{row.subtitle}</Text>
            </View>
            <Switch checked={Boolean(preferences[row.key])} disabled={row.locked} onChange={(event) => toggle(row.key, event.detail.value)} />
          </View>
        ))}
      </View>
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="primary-button" style={{ marginTop: "24px" }} loading={saving} disabled={saving} onClick={() => void save()}>保存通知偏好</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateTo({ url: "/pages/account/subscribe/index" })}>设置微信订阅消息</Button>
      <Button className="ghost-button" style={{ marginTop: "16px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
