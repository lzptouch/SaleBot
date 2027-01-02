import { Button, Input, Text, View } from "@tarojs/components";
import Taro, { useLoad } from "@tarojs/taro";
import { useCallback, useRef, useState } from "react";

import {
  addWithdrawAccount,
  cancelWithdrawal,
  createWithdrawal,
  getDistributionOverview,
  getMemberPayPasswordStatus,
  getWithdrawAccounts,
  getWithdrawConfig,
  getWithdrawals,
  setPayPassword,
} from "@/shared/api";
import type {
  DistributionOverview,
  WithdrawAccount,
  WithdrawConfig,
  WithdrawRequest,
} from "@/shared/api/types";
import { ApiError } from "@/shared/api/clients";
import { requireLogin } from "@/shared/auth/guard";
import { formatPrice } from "@/shared/format";
import "@/styles/commerce.scss";
import "@/styles/account.scss";

const CHANNEL_LABELS: Record<string, string> = {
  manual: "人工打款",
  wechat: "微信",
  alipay: "支付宝",
  wechat_balance: "微信零钱",
  wechat_qr: "微信收款码",
  alipay_qr: "支付宝收款码",
  bank: "银行卡",
};

const STATUS_LABELS: Record<string, string> = {
  pending: "待审核",
  approved: "待出款",
  processing: "出款中",
  paid: "已到账",
  failed: "出款失败（已解冻）",
  rejected: "已驳回",
  cancelled: "已取消",
};

export default function WithdrawPage() {
  const [config, setConfig] = useState<WithdrawConfig | null>(null);
  const [overview, setOverview] = useState<DistributionOverview | null>(null);
  const [accounts, setAccounts] = useState<WithdrawAccount[]>([]);
  const [requests, setRequests] = useState<WithdrawRequest[]>([]);
  const [passwordSet, setPasswordSet] = useState(false);
  const [selectedAccountId, setSelectedAccountId] = useState("");
  const [amount, setAmount] = useState("");
  const [withdrawPassword, setWithdrawPassword] = useState("");
  const [newPayPassword, setNewPayPassword] = useState("");
  const [currentPayPassword, setCurrentPayPassword] = useState("");
  const [accountChannel, setAccountChannel] = useState("");
  const [accountInfo, setAccountInfo] = useState("");
  const [isDefaultAccount, setIsDefaultAccount] = useState(true);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const requestId = useRef(`mini-withdraw-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`);

  const load = useCallback(async () => {
    try {
      const [configData, accountData, requestData, profile, distribution] = await Promise.all([
        getWithdrawConfig(),
        getWithdrawAccounts(),
        getWithdrawals(),
        getMemberPayPasswordStatus(),
        getDistributionOverview().catch(() => null),
      ]);
      setConfig(configData);
      const nextAccounts = accountData.items || [];
      setAccounts(nextAccounts);
      setRequests(requestData.items || []);
      setPasswordSet(Boolean(profile.pay_password_set));
      setOverview(distribution);
      setSelectedAccountId((current) => current || (nextAccounts.find((item) => item.is_default)?.id ?? nextAccounts[0]?.id ?? ""));
      setAccountChannel((current) => current || configData.channels?.[0] || "manual");
      setError("");
    } catch (cause) {
      if (cause instanceof ApiError && cause.status === 401) return;
      setError(cause instanceof Error ? cause.message : "提现信息加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useLoad(() => {
    if (requireLogin()) void load();
  });

  const savePayPassword = async () => {
    if (!newPayPassword || newPayPassword.length < 6) {
      setError("支付密码至少 6 位");
      return;
    }
    if (passwordSet && !currentPayPassword) {
      setError("请输入原支付密码");
      return;
    }
    setBusy("payPassword");
    try {
      await setPayPassword(newPayPassword, currentPayPassword);
      setNewPayPassword("");
      setCurrentPayPassword("");
      void Taro.showToast({ title: "支付密码已保存", icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "支付密码保存失败");
    } finally {
      setBusy("");
    }
  };

  const addAccount = async () => {
    if (!accountInfo.trim()) {
      setError("请填写收款账户信息");
      return;
    }
    setBusy("account");
    try {
      await addWithdrawAccount(accountChannel, accountInfo.trim(), isDefaultAccount || accounts.length === 0);
      setAccountInfo("");
      setIsDefaultAccount(false);
      void Taro.showToast({ title: "收款账户已保存", icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "收款账户保存失败");
    } finally {
      setBusy("");
    }
  };

  const apply = async () => {
    if (!config) return;
    const numeric = Number(amount);
    if (!Number.isFinite(numeric) || numeric <= 0) {
      setError("请输入正确的提现金额");
      return;
    }
    if (numeric < config.min_amount || numeric > config.max_amount) {
      setError(`提现金额需在 ${config.min_amount}–${config.max_amount} 元之间`);
      return;
    }
    if (!passwordSet) {
      setError("请先设置支付密码");
      return;
    }
    if (!selectedAccountId) {
      setError("请先添加并选择收款账户");
      return;
    }
    if (!withdrawPassword) {
      setError("请输入支付密码");
      return;
    }
    setBusy("apply");
    setError("");
    try {
      await createWithdrawal({
        amount: numeric,
        pay_password: withdrawPassword,
        withdraw_account_id: selectedAccountId,
        request_id: requestId.current,
      });
      setAmount("");
      setWithdrawPassword("");
      requestId.current = `mini-withdraw-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
      void Taro.showToast({ title: "提现申请已提交", icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "提现申请失败");
    } finally {
      setBusy("");
    }
  };

  const cancel = async (id: string) => {
    const result = await Taro.showModal({ title: "撤消提现", content: "确认取消该待审核提现申请吗？冻结金额将解冻。", confirmText: "取消申请" });
    if (!result.confirm) return;
    setBusy(`cancel-${id}`);
    try {
      await cancelWithdrawal(id);
      void Taro.showToast({ title: "已取消提现", icon: "success" });
      await load();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "取消提现失败");
    } finally {
      setBusy("");
    }
  };

  if (loading) return <View className="commerce-page commerce-page--plain"><Text className="shop-subtitle">正在加载提现信息…</Text></View>;
  if (!config) {
    return (
      <View className="commerce-page commerce-page--plain">
        <Text className="error-text">{error || "提现信息不可用"}</Text>
        <Button className="secondary-button retry-button" onClick={() => void Taro.navigateBack()}>返回</Button>
      </View>
    );
  }

  return (
    <View className="commerce-page commerce-page--plain">
      <Text className="shop-eyebrow">WITHDRAW</Text>
      <Text className="shop-title">余额提现</Text>
      <Text className="commerce-subtitle">可提现 {formatPrice(overview?.wallet.available || 0)} · 单笔 {config.min_amount}–{config.max_amount} 元</Text>
      {!config.enabled ? <View className="card shop-notice"><Text>提现功能暂未开启。</Text></View> : null}

      <View className="profile-section card">
        <Text className="profile-section-title">支付密码</Text>
        <Text className="auth-note" style={{ marginTop: 0 }}>{passwordSet ? "已设置支付密码，提现时需要验证。" : "尚未设置支付密码，提交提现前必须设置。"}</Text>
        {passwordSet ? (
          <Input className="field-input" password value={currentPayPassword} placeholder="原支付密码" onInput={(event) => setCurrentPayPassword(event.detail.value)} />
        ) : null}
        <Input className="field-input" style={{ marginTop: passwordSet ? "16px" : "18px" }} password maxlength={6} value={newPayPassword} placeholder="新的 6 位支付密码" onInput={(event) => setNewPayPassword(event.detail.value)} />
        <Button className="secondary-button" style={{ marginTop: "18px" }} loading={busy === "payPassword"} disabled={Boolean(busy)} onClick={() => void savePayPassword()}>{passwordSet ? "修改支付密码" : "设置支付密码"}</Button>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">收款账户</Text>
        {accounts.length ? (
          <View className="spec-list">
            {accounts.map((account) => (
              <Text key={account.id} className={`spec-chip ${selectedAccountId === account.id ? "is-active" : ""}`} onClick={() => setSelectedAccountId(account.id)}>
                {CHANNEL_LABELS[account.channel] || account.channel} · {account.account_info}
              </Text>
            ))}
          </View>
        ) : <Text className="address-text">还没有收款账户，请先添加。</Text>}
        <Text className="field-label" style={{ marginTop: "20px" }}>新增收款渠道</Text>
        <View className="spec-list">
          {(config.channels || ["manual"]).map((channel) => (
            <Text key={channel} className={`spec-chip ${accountChannel === channel ? "is-active" : ""}`} onClick={() => setAccountChannel(channel)}>{CHANNEL_LABELS[channel] || channel}</Text>
          ))}
        </View>
        <Input className="field-input" style={{ marginTop: "16px" }} value={accountInfo} placeholder="收款账号/说明" onInput={(event) => setAccountInfo(event.detail.value)} />
        <Button className="secondary-button" style={{ marginTop: "18px" }} loading={busy === "account"} disabled={Boolean(busy)} onClick={() => void addAccount()}>保存收款账户</Button>
      </View>

      <View className="profile-section card">
        <Text className="profile-section-title">申请提现</Text>
        <Input className="field-input" type="digit" value={amount} placeholder="提现金额" onInput={(event) => setAmount(event.detail.value)} />
        <Input className="field-input" style={{ marginTop: "16px" }} password maxlength={6} value={withdrawPassword} placeholder="支付密码" onInput={(event) => setWithdrawPassword(event.detail.value)} />
        <Button className="primary-button" style={{ marginTop: "20px" }} loading={busy === "apply"} disabled={Boolean(busy) || !config.enabled} onClick={() => void apply()}>提交提现申请</Button>
      </View>

      <Text className="section-caption">提现记录</Text>
      {requests.length ? (
        <View className="card" style={{ overflow: "hidden" }}>
          {requests.map((item) => (
            <View key={item.id} className="summary-line" style={{ padding: "20px 24px", alignItems: "flex-start" }}>
              <View>
                <Text style={{ display: "block", fontWeight: "600" }}>{formatPrice(item.amount)} · {CHANNEL_LABELS[item.channel] || item.channel}</Text>
                <Text style={{ display: "block", marginTop: "6px", color: "#94a3b8", fontSize: "21px" }}>{STATUS_LABELS[item.status] || item.status} · {item.withdraw_no}</Text>
              </View>
              {item.status === "pending" ? (
                <Button className="mini-button" loading={busy === `cancel-${item.id}`} disabled={Boolean(busy)} onClick={() => void cancel(item.id)}>取消申请</Button>
              ) : null}
            </View>
          ))}
        </View>
      ) : <Text className="address-text">暂无提现记录</Text>}
      {error ? <Text className="error-text" style={{ marginTop: "20px" }}>{error}</Text> : null}
      <Button className="ghost-button" style={{ marginTop: "24px" }} onClick={() => void Taro.navigateBack()}>返回</Button>
    </View>
  );
}
