import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import { getSubscribeTemplates, recordSubscribeAuthorization } from "@/shared/api";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

type TemplateMap = Record<string, { template_id: string; page: string }>;

const SCENE_LABELS: Record<string, string> = {
  order_shipped: "订单发货提醒",
  order_refunded: "退款完成提醒",
  refund_result: "售后退款结果",
  service_reply: "客服回复提醒",
  handoff_ready: "人工客服接入提醒",
  system_notice: "重要系统提醒",
};

const RESULT_LABELS: Record<string, string> = {
  accept: "已允许一次",
  reject: "已拒绝",
  ban: "已关闭",
};

export default function SubscribePage() {
  const [templates, setTemplates] = useState<TemplateMap>({});
  const [results, setResults] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [busyScene, setBusyScene] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const data = await getSubscribeTemplates();
      setTemplates(data.items || {});
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "订阅模板加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const subscribe = async (scene: string, templateId: string) => {
    if (busyScene) return;
    setBusyScene(scene);
    setError("");
    try {
      // 必须在用户点击事件中直接调用，不能在启动或页面加载时静默请求。
      const callback = await Taro.requestSubscribeMessage(
        { tmplIds: [templateId] } as unknown as Parameters<typeof Taro.requestSubscribeMessage>[0],
      );
      const status = String((callback as Record<string, string>)[templateId] || "reject");
      if (!["accept", "reject", "ban"].includes(status)) {
        throw new Error("微信未返回有效的订阅授权结果");
      }
      await recordSubscribeAuthorization({ [templateId]: status });
      setResults((current) => ({ ...current, [scene]: status }));
      void Taro.showToast({ title: RESULT_LABELS[status] || status, icon: "none" });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "订阅授权失败，请稍后重试");
    } finally {
      setBusyScene("");
    }
  };

  const scenes = Object.entries(templates);

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">NOTIFICATIONS</Text>
      <Text className="shop-title">消息订阅</Text>
      <Text className="commerce-subtitle">离开小程序后，订单、售后和客服回复可通过微信订阅消息提醒</Text>

      <View className="card shop-notice" style={{ marginTop: "28px" }}>
        <Text>
          微信订阅消息是一次性授权，每次允许只能发送一次对应场景的消息。只有在你点击下面的按钮后才会向微信申请；拒绝不会影响下单、支付或咨询。
        </Text>
      </View>

      {loading ? (
        <View className="loading-box"><Text>正在读取场景模板…</Text></View>
      ) : error && !scenes.length ? (
        <View className="card shop-notice">
          <Text className="error-text">{error}</Text>
          <Button className="secondary-button retry-button" onClick={() => void load()}>重新加载</Button>
        </View>
      ) : scenes.length ? (
        <View style={{ marginTop: "24px" }}>
          {scenes.map(([scene, config]) => (
            <View key={scene} className="profile-section card" style={{ marginTop: "18px" }}>
              <View className="order-head" style={{ paddingBottom: "0", borderBottom: "0" }}>
                <View style={{ flex: 1 }}>
                  <Text className="profile-section-title" style={{ marginBottom: "8px" }}>{SCENE_LABELS[scene] || scene}</Text>
                  <Text className="order-no">模板 {config.template_id.slice(0, 8)}…</Text>
                </View>
                {results[scene] ? (
                  <Text className="inline-link">{RESULT_LABELS[results[scene]] || results[scene]}</Text>
                ) : (
                  <Button
                    className="mini-button is-primary"
                    loading={busyScene === scene}
                    disabled={Boolean(busyScene)}
                    onClick={() => void subscribe(scene, config.template_id)}
                  >
                    订阅提醒
                  </Button>
                )}
              </View>
            </View>
          ))}
        </View>
      ) : (
        <View className="card empty-box" style={{ marginTop: "24px" }}>
          <Text>运营后台尚未配置订阅消息场景模板</Text>
        </View>
      )}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
