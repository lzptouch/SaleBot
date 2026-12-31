import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Empty, Field, Input, Spinner } from "@salebot/ui";
import { mallApi, type MallWithdrawAccount, type MallWithdrawConfig, type WithdrawRequest } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const STATUS_LABEL: Record<string, string> = {
  pending: "待审核",
  approved: "待出款",
  processing: "出款中",
  paid: "已到账",
  failed: "出款失败（已解冻）",
  rejected: "已驳回",
  cancelled: "已取消",
};

const CHANNEL_LABEL: Record<string, string> = {
  manual: "人工打款",
  wechat: "微信",
  alipay: "支付宝",
  wechat_balance: "微信零钱",
  wechat_qr: "微信收款码",
  alipay_qr: "支付宝收款码",
  bank: "银行卡",
};

export default function MallWithdrawPage() {
  const navigate = useNavigate();
  const [config, setConfig] = useState<MallWithdrawConfig | null>(null);
  const [accounts, setAccounts] = useState<MallWithdrawAccount[]>([]);
  const [requests, setRequests] = useState<WithdrawRequest[]>([]);
  const [accountForm, setAccountForm] = useState({ channel: "manual", account_info: "", is_default: true });
  const [form, setForm] = useState({ amount: "", pay_password: "", account_id: "", channel: "manual", account_info: "" });
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [cfg, acc, req] = await Promise.all([
        mallApi.withdrawConfig(),
        mallApi.withdrawAccounts(),
        mallApi.withdrawals(),
      ]);
      setConfig(cfg);
      const list = acc.items ?? [];
      setAccounts(list);
      setRequests(req.items ?? []);
      setForm((current) => ({
        ...current,
        channel: cfg.channels.includes(current.channel) ? current.channel : cfg.channels[0] ?? "manual",
        account_id: current.account_id || list.find((item) => item.is_default)?.id || "",
      }));
    } catch (err) {
      setError(errorText(err, "提现信息加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function saveAccount() {
    if (!accountForm.account_info.trim()) { setError("请填写收款账户信息"); return; }
    setBusy("account"); setError(""); setNotice("");
    try {
      await mallApi.createWithdrawAccount({
        channel: accountForm.channel,
        account_info: accountForm.account_info.trim(),
        is_default: accountForm.is_default,
      });
      setNotice("提现账户已保存");
      setAccountForm({ channel: accountForm.channel, account_info: "", is_default: false });
      await load();
    } catch (err) {
      setError(errorText(err, "保存账户失败"));
    } finally { setBusy(""); }
  }

  async function removeAccount(id: string) {
    setBusy(`acc-${id}`); setError(""); setNotice("");
    try {
      await mallApi.deleteWithdrawAccount(id);
      setNotice("提现账户已删除");
      setForm((current) => ({ ...current, account_id: current.account_id === id ? "" : current.account_id }));
      await load();
    } catch (err) {
      setError(errorText(err, "删除失败"));
    } finally { setBusy(""); }
  }

  async function submit() {
    const amount = Number(form.amount);
    if (!amount || amount <= 0) { setError("请输入正确的提现金额"); return; }
    if (!form.pay_password) { setError("请输入支付密码"); return; }
    if (!form.account_id && !form.account_info.trim()) { setError("请选择或填写收款账户"); return; }
    setBusy("apply"); setError(""); setNotice("");
    try {
      await mallApi.applyWithdrawal({
        amount,
        pay_password: form.pay_password,
        channel: form.channel,
        account_info: form.account_info.trim(),
        request_id: `withdraw-${Date.now()}`,
        withdraw_account_id: form.account_id || undefined,
      });
      setNotice("提现申请已提交，金额已冻结，等待审核");
      setForm({ ...form, amount: "", pay_password: "" });
      await load();
    } catch (err) {
      setError(errorText(err, "提现申请失败"));
    } finally { setBusy(""); }
  }

  async function cancel(id: string) {
    setBusy(`cancel-${id}`); setError(""); setNotice("");
    try {
      await mallApi.cancelWithdrawal(id);
      setNotice("已取消提现申请，冻结金额已解冻");
      await load();
    } catch (err) {
      setError(errorText(err, "取消失败"));
    } finally { setBusy(""); }
  }

  const selected = accounts.find((item) => item.id === form.account_id);
  const channels = config?.channels ?? ["manual", "wechat", "alipay"];

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>余额提现</h1><p>提现申请提交后冻结对应余额，审核通过并出款后到账；失败或驳回自动解冻。</p></div>
        <Button variant="secondary" onClick={() => navigate("/mall/distribution")}>返回分销中心</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !config ? <Spinner /> : (
        <>
          {config && (
            <Card title="提现说明">
              <p className="app-small app-muted">
                单笔限额 ¥{config.min_amount.toFixed(2)} ~ ¥{config.max_amount.toFixed(2)} · 手续费率 {(config.fee_rate * 100).toFixed(2)}%
                {config.daily_limit ? ` · 每日最多 ${config.daily_limit} 次` : " · 每日不限次数"}
                {" · "}支持渠道：{config.channels.map((c) => CHANNEL_LABEL[c] ?? c).join("、")}
              </p>
              {!config.enabled && <p className="app-error">提现功能暂未开启</p>}
            </Card>
          )}

          <Card title="我的提现账户">
            {accounts.length ? (
              <div className="app-list">
                {accounts.map((item) => (
                  <div className="app-list-item" key={item.id}>
                    <div className="app-list-main">
                      <strong>{CHANNEL_LABEL[item.channel] ?? item.channel} · {item.account_info}</strong>
                      <p className="app-small app-muted">保存时间 {formatTime(item.created_at)} {item.is_default ? "· 默认账户" : ""}</p>
                    </div>
                    <div className="app-actions">
                      {item.is_default ? <Badge tone="green">默认</Badge> : null}
                      <Button variant="danger" disabled={busy === `acc-${item.id}`} onClick={() => void removeAccount(item.id)}>删除</Button>
                    </div>
                  </div>
                ))}
              </div>
            ) : <Empty>还没有保存提现账户</Empty>}
            <div className="app-actions" style={{ alignItems: "flex-end", marginTop: 12 }}>
              <Field label="渠道">
                <select className="sb-input" value={accountForm.channel} onChange={(e) => setAccountForm({ ...accountForm, channel: e.target.value })}>
                  {channels.map((c) => <option key={c} value={c}>{CHANNEL_LABEL[c] ?? c}</option>)}
                </select>
              </Field>
              <Field label="收款账户（加密保存，仅展示脱敏值）">
                <Input value={accountForm.account_info} onChange={(e) => setAccountForm({ ...accountForm, account_info: e.target.value })} placeholder="姓名 / 账号 / 手机号" />
              </Field>
              <label className="app-small app-muted"><input type="checkbox" checked={accountForm.is_default} onChange={(e) => setAccountForm({ ...accountForm, is_default: e.target.checked })} /> 设为默认</label>
              <Button disabled={busy === "account"} onClick={() => void saveAccount()}>{busy === "account" ? "保存中..." : "保存账户"}</Button>
            </div>
          </Card>

          <Card title="申请提现">
            <div className="sb-grid-3">
              <Field label="提现金额"><Input type="number" value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} placeholder={`最低 ${config?.min_amount ?? 1} 元`} /></Field>
              <Field label="收款账户">
                <select className="sb-input" value={form.account_id} onChange={(e) => setForm({ ...form, account_id: e.target.value })}>
                  <option value="">手动填写账户</option>
                  {accounts.map((item) => (
                    <option key={item.id} value={item.id}>{CHANNEL_LABEL[item.channel] ?? item.channel} · {item.account_info}</option>
                  ))}
                </select>
              </Field>
              {!selected && (
                <>
                  <Field label="渠道">
                    <select className="sb-input" value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })}>
                      {channels.map((c) => <option key={c} value={c}>{CHANNEL_LABEL[c] ?? c}</option>)}
                    </select>
                  </Field>
                  <Field label="收款账户信息"><Input value={form.account_info} onChange={(e) => setForm({ ...form, account_info: e.target.value })} placeholder="姓名 / 账号 / 开户行" /></Field>
                </>
              )}
              <Field label="支付密码"><Input type="password" value={form.pay_password} onChange={(e) => setForm({ ...form, pay_password: e.target.value })} /></Field>
            </div>
            <div style={{ marginTop: 12 }}>
              <Button disabled={busy === "apply" || !config?.enabled} onClick={() => void submit()}>{busy === "apply" ? "提交中..." : "提交提现申请"}</Button>
            </div>
          </Card>

          <Card title="提现记录">
            {requests.length ? (
              <div className="app-list">
                {requests.map((item) => (
                  <div className="app-list-item" key={item.id}>
                    <div className="app-list-main">
                      <strong>{item.withdraw_no} · ¥{item.amount.toFixed(2)}</strong>
                      <p className="app-small app-muted">
                        渠道 {CHANNEL_LABEL[item.channel] ?? item.channel} · 手续费 ¥{item.fee_amount.toFixed(2)} · 实际到账 ¥{item.actual_amount.toFixed(2)}
                        {" · "}收款账户 {item.account_info}
                      </p>
                      <p className="app-small app-muted">
                        申请时间 {formatTime(item.created_at)}
                        {item.paid_at ? ` · 到账时间 ${formatTime(item.paid_at)}` : ""}
                        {item.payment_no ? ` · 出款流水 ${item.payment_no}` : ""}
                        {item.last_error ? ` · ${item.last_error}` : ""}
                      </p>
                    </div>
                    <div className="app-actions">
                      <Badge tone={item.status === "paid" ? "green" : item.status === "failed" || item.status === "rejected" ? "red" : "orange"}>
                        {STATUS_LABEL[item.status] ?? item.status}
                      </Badge>
                      {item.status === "pending" && (
                        <Button variant="secondary" disabled={busy === `cancel-${item.id}`} onClick={() => void cancel(item.id)}>取消申请</Button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            ) : <Empty>暂无提现记录</Empty>}
          </Card>
        </>
      )}
    </div>
  );
}
