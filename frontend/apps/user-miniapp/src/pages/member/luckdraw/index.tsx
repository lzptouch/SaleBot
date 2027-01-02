import { Button, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useState } from "react";

import {
  drawLuckdraw,
  getLuckdrawPrizes,
  getLuckdrawRecords,
  getLuckdrawWinners,
  getPoints,
} from "@/shared/api";
import type {
  LuckdrawConfig,
  LuckdrawPrize,
  LuckdrawRecord,
  LuckdrawWinner,
} from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

export default function LuckdrawPage() {
  const [config, setConfig] = useState<LuckdrawConfig | null>(null);
  const [prizes, setPrizes] = useState<LuckdrawPrize[]>([]);
  const [records, setRecords] = useState<LuckdrawRecord[]>([]);
  const [winners, setWinners] = useState<LuckdrawWinner[]>([]);
  const [balance, setBalance] = useState(0);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [prizeData, recordData, winnerData, points] = await Promise.all([
        getLuckdrawPrizes(),
        getLuckdrawRecords(),
        getLuckdrawWinners(),
        getPoints(),
      ]);
      setConfig(prizeData.config);
      setPrizes(prizeData.items || []);
      setRecords(recordData.items || []);
      setWinners(winnerData.items || []);
      setBalance(points.balance || 0);
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "抽奖信息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const draw = async () => {
    if (busy || !config?.enabled) return;
    const cost = Number(config.cost_integral || 0);
    if (balance < cost) {
      setError("积分不足，无法抽奖");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const result = await drawLuckdraw(`mini_luck_${Date.now()}_${Math.random().toString(36).slice(2, 8)}`);
      await Taro.showModal({
        title: "抽奖结果",
        content: result.record?.result === "none" ? "谢谢参与，下次再来" : `恭喜获得：${result.record?.prize_name || "奖品"}`,
        showCancel: false,
      });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "抽奖失败，请稍后重试");
    } finally {
      setBusy(false);
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载抽奖信息…</Text></View>;
  if (!config) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "抽奖信息不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">PRIZE DRAW</Text>
      <Text className="shop-title">积分抽奖</Text>
      <Text className="commerce-subtitle">当前可用积分 {balance} · 每次消耗 {config.cost_integral} 积分</Text>
      <View className="member-hero">
        <Text className="member-level">奖品池</Text>
        <Text className="member-growth">{prizes.length} 种奖品</Text>
        <Text className="member-next">每日限 {config.daily_limit || "不限"} 次 · 累计限 {config.total_limit || "不限"} 次</Text>
        <Text className="member-next">{config.enabled ? "抽奖活动进行中" : "抽奖活动已关闭"}</Text>
      </View>
      <Button
        className="primary-button"
        style={{ marginTop: "24px" }}
        loading={busy}
        disabled={busy || !config.enabled || balance < Number(config.cost_integral || 0)}
        onClick={() => void draw()}
      >
        {config.enabled ? `消耗 ${config.cost_integral} 积分抽奖` : "活动已关闭"}
      </Button>

      <Text className="section-caption">奖品池</Text>
      <View className="card" style={{ overflow: "hidden" }}>
        {prizes.map((prize) => (
          <View key={prize.id} className="summary-line" style={{ padding: "20px 24px" }}>
            <Text>{prize.name}</Text>
            <Text className="inline-link">{prize.prize_type === "none" ? "谢谢参与" : `剩余 ${prize.stock < 0 ? "不限" : prize.stock}`}</Text>
          </View>
        ))}
      </View>

      <Text className="section-caption">我的抽奖记录</Text>
      {records.length ? (
        <View className="card" style={{ overflow: "hidden" }}>
          {records.map((record) => (
            <View key={record.id} className="summary-line" style={{ padding: "18px 24px" }}>
              <Text>{record.prize_name || "谢谢参与"}</Text>
              <Text style={{ color: record.result === "none" ? "#94a3b8" : "#059669" }}>{record.result === "none" ? "未中奖" : "已中奖"} · -{record.cost_integral} 积分</Text>
            </View>
          ))}
        </View>
      ) : <Text className="address-text">暂无抽奖记录</Text>}

      <Text className="section-caption">最近中奖</Text>
      {winners.length ? (
        <View className="card" style={{ overflow: "hidden" }}>
          {winners.slice(0, 10).map((winner) => (
            <View key={winner.id} className="summary-line" style={{ padding: "18px 24px" }}>
              <Text>{winner.prize_name}</Text>
              <Text className="address-text" style={{ marginTop: 0 }}>{winner.account_hint || "用户"}</Text>
            </View>
          ))}
        </View>
      ) : <Text className="address-text">暂无中奖记录</Text>}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
