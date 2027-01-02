import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Field, Input, Spinner } from "@salebot/ui";
import { mallApi, type MemberLevel, type MemberProfile, type PayMethod, type RechargeOrder, type RechargeTemplate, type WalletLog, type WithdrawRequest } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";
import type { MallBalance } from "@salebot/types";

function requestId(prefix: string): string {
  const random = typeof crypto !== "undefined" && "randomUUID" in crypto
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${random}`;
}

const ASSET_LABELS: Record<string, string> = {
  balance: "余额",
  growth: "成长值",
  points: "积分",
  commission: "佣金",
};

const WITHDRAW_STATUS: Record<string, string> = {
  pending: "待审核",
  approved: "待打款",
  paid: "已打款",
  rejected: "已驳回",
  cancelled: "已取消",
};

export default function MallMemberPage() {
  const [profile, setProfile] = useState<MemberProfile | null>(null);
  const [levels, setLevels] = useState<MemberLevel[]>([]);
  const [balance, setBalance] = useState<MallBalance | null>(null);
  const [logs, setLogs] = useState<WalletLog[]>([]);
  const [templates, setTemplates] = useState<RechargeTemplate[]>([]);
  const [orders, setOrders] = useState<RechargeOrder[]>([]);
  const [withdrawals, setWithdrawals] = useState<WithdrawRequest[]>([]);
  const [payMethods, setPayMethods] = useState<PayMethod[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [password, setPassword] = useState("");
  const [currentPassword, setCurrentPassword] = useState("");
  const [templateId, setTemplateId] = useState("");
  const [payMethod, setPayMethod] = useState("mock");
  const [withdrawForm, setWithdrawForm] = useState({ amount: "", pay_password: "", channel: "manual", account_info: "" });
  const [smsMobile, setSmsMobile] = useState("");
  const [smsPurpose, setSmsPurpose] = useState("bind");
  const [wxCode, setWxCode] = useState("");
  const [wxBinding, setWxBinding] = useState<Record<string, any> | null>(null);

  useEffect(() => {
    mallApi.wechatBinding().then((data) => setWxBinding(data.binding)).catch(() => {});
  }, []);

  async function sendSms() {
    setError(""); setNotice("");
    try {
      const res = await mallApi.sendSmsCode(smsPurpose, smsMobile || undefined);
      setNotice(res.debug_code ? `验证码已发送（mock 调试码：${res.debug_code}，${res.expires_in} 秒有效）` : "验证码已发送");
    } catch (err) { setError(errorText(err, "验证码发送失败")); }
  }

  async function bindWechat() {
    setError(""); setNotice("");
    try {
      const res = await mallApi.bindWechatMini(wxCode);
      setWxBinding(res); setWxCode(""); setNotice(res.mock ? "小程序账号已绑定（mock）" : "小程序账号已绑定");
    } catch (err) { setError(errorText(err, "绑定失败")); }
  }

  async function unbindWechat() {
    try { await mallApi.unbindWechatMini(); setWxBinding(null); setNotice("已解绑小程序账号"); } catch (err) { setError(errorText(err, "解绑失败")); }
  }

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [p, l, b, log, tpl, ro, wd, pm] = await Promise.all([
        mallApi.memberProfile(),
        mallApi.memberLevels(),
        mallApi.balance(),
        mallApi.walletLogs(),
        mallApi.rechargeTemplates(),
        mallApi.rechargeOrders(),
        mallApi.withdrawals(),
        mallApi.payMethods("recharge"),
      ]);
      setProfile(p);
      setLevels(l.items ?? []);
      setBalance(b);
      setLogs(log.items ?? []);
      setTemplates(tpl.items ?? []);
      setOrders(ro.items ?? []);
      setWithdrawals(wd.items ?? []);
      setPayMethods(pm.items ?? []);
      setTemplateId((current) => current || (tpl.items ?? [])[0]?.id || "");
      setPayMethod((current) => pm.items?.some((item) => item.code === current) ? current : pm.items?.[0]?.code ?? "mock");
    } catch (err) {
      setError(errorText(err, "会员中心加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function savePassword() {
    setError("");
    setNotice("");
    if (!/^\d{6}$/.test(password)) {
      setError("支付密码必须为 6 位数字");
      return;
    }
    setBusy("password");
    try {
      await mallApi.setPayPassword(password, currentPassword);
      setNotice(currentPassword ? "支付密码已修改" : "支付密码已设置");
      setPassword("");
      setCurrentPassword("");
      await load();
    } catch (err) {
      setError(errorText(err, "支付密码保存失败"));
    } finally {
      setBusy("");
    }
  }

  async function submitRecharge() {
    if (!templateId) {
      setError("请选择充值模板");
      return;
    }
    setError("");
    setNotice("");
    setBusy("recharge");
    try {
      const order = await mallApi.createRechargeOrder(templateId, requestId("recharge"));
      const paid = await mallApi.payRechargeOrder(order.id, payMethod);
      setNotice(paid.pending ? "充值订单已创建，请等待支付回调完成" : "充值已到账");
      await load();
    } catch (err) {
      setError(errorText(err, "充值失败"));
    } finally {
      setBusy("");
    }
  }

  async function submitWithdrawal() {
    const amount = Number(withdrawForm.amount);
    if (!Number.isFinite(amount) || amount <= 0) {
      setError("请输入有效的提现金额");
      return;
    }
    setError("");
    setNotice("");
    setBusy("withdraw");
    try {
      await mallApi.applyWithdrawal({
        amount,
        pay_password: withdrawForm.pay_password,
        channel: withdrawForm.channel,
        account_info: withdrawForm.account_info,
        request_id: requestId("withdraw"),
      });
      setNotice("提现申请已提交，审核前余额将保持冻结");
      setWithdrawForm({ ...withdrawForm, amount: "", pay_password: "" });
      await load();
    } catch (err) {
      setError(errorText(err, "提现申请失败"));
    } finally {
      setBusy("");
    }
  }

  async function cancelWithdrawal(id: string) {
    setError("");
    setNotice("");
    try {
      await mallApi.cancelWithdrawal(id);
      setNotice("提现申请已取消，冻结余额已解冻");
      await load();
    } catch (err) {
      setError(errorText(err, "取消提现失败"));
    }
  }

  async function cancelRecharge(id: string) {
    setError("");
    setNotice("");
    try {
      await mallApi.cancelRechargeOrder(id);
      setNotice("充值订单已取消");
      await load();
    } catch (err) {
      setError(errorText(err, "取消充值失败"));
    }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>会员与钱包</h1><p>查看等级权益、成长值、余额流水，完成充值、提现与支付密码管理。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      {loading && !profile ? <Spinner /> : (
        <>
          <div className="mall-grid-3">
            <Card title="当前会员">
              {profile ? (
                <div className="app-stack">
                  <div><Badge tone="blue">{profile.level?.name ?? "普通会员"}</Badge> <span className="app-muted app-small">折扣 {(profile.level?.discount_rate ?? 1) * 10} 折</span></div>
                  <p>成长值：<strong>{profile.growth_value}</strong> · 累计消费 ¥{profile.total_consume.toFixed(2)}</p>
                  <p className="app-small app-muted">{profile.next_level ? `距 ${profile.next_level.name} 还差 ${profile.next_level.gap} 成长值` : "已是最高会员等级"}</p>
                  <div className="app-actions">
                    {(profile.level?.benefits ?? []).map((item) => <Badge key={item}>{item}</Badge>)}
                  </div>
                </div>
              ) : <Empty>暂无会员档案</Empty>}
            </Card>
            <Card title="可用余额">
              <div className="mall-coupon-value"><small>¥</small>{(balance?.balance ?? 0).toFixed(2)}</div>
              <p className="app-small app-muted">冻结 ¥{(balance?.frozen ?? 0).toFixed(2)} · 累计充值 ¥{(balance?.total_recharge ?? 0).toFixed(2)}</p>
            </Card>
            <Card title="支付密码">
              <p className="app-small app-muted">支付密码用于提现等资金操作，必须为 6 位数字。</p>
              <div className="app-stack">
                {profile?.pay_password_set ? <Field label="原支付密码"><Input type="password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} placeholder="修改时填写" /></Field> : null}
                <Field label={profile?.pay_password_set ? "新支付密码" : "设置支付密码"}><Input type="password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="6 位数字" /></Field>
                <Button disabled={busy === "password"} onClick={() => void savePassword()}>{profile?.pay_password_set ? "修改密码" : "设置密码"}</Button>
              </div>
            </Card>
          </div>

          <Card title="会员等级与权益">
            <div className="mall-grid-3">
              {levels.map((level) => (
                <div key={level.id} className="mall-coupon-card">
                  <div className="app-list-main">
                    <strong>{level.name}</strong>
                    <p className="app-small app-muted">成长值 ≥ {level.growth_threshold} · 会员价 {(level.discount_rate * 10).toFixed(1)} 折</p>
                    <p className="app-small app-muted">{level.benefits?.join(" · ")}</p>
                  </div>
                </div>
              ))}
            </div>
          </Card>

          <div className="mall-grid-3">
            <Card title="余额充值">
              <div className="app-stack">
                <select className="sb-input" value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
                  {templates.map((item) => <option key={item.id} value={item.id}>{item.title}（到账 ¥{item.amount.toFixed(2)}，赠 ¥{item.bonus_amount.toFixed(2)}）</option>)}
                </select>
                <select className="sb-input" value={payMethod} onChange={(e) => setPayMethod(e.target.value)}>
                  {payMethods.map((item) => <option key={item.code} value={item.code}>{item.name}</option>)}
                </select>
                <Button disabled={!templateId || busy === "recharge"} onClick={() => void submitRecharge()}>发起充值</Button>
              </div>
            </Card>
            <Card title="申请提现">
              <div className="app-stack">
                <Field label="提现金额"><Input value={withdrawForm.amount} onChange={(e) => setWithdrawForm({ ...withdrawForm, amount: e.target.value })} placeholder="最低 1.00 元" /></Field>
                <Field label="提现渠道">
                  <select className="sb-input" value={withdrawForm.channel} onChange={(e) => setWithdrawForm({ ...withdrawForm, channel: e.target.value })}>
                    <option value="manual">人工打款</option>
                    <option value="wechat">微信</option>
                    <option value="alipay">支付宝</option>
                  </select>
                </Field>
                <Field label="收款账户"><Input value={withdrawForm.account_info} onChange={(e) => setWithdrawForm({ ...withdrawForm, account_info: e.target.value })} placeholder="姓名 / 账号 / 开户行" /></Field>
                <Field label="支付密码"><Input type="password" value={withdrawForm.pay_password} onChange={(e) => setWithdrawForm({ ...withdrawForm, pay_password: e.target.value })} /></Field>
                <Button disabled={busy === "withdraw"} onClick={() => void submitWithdrawal()}>提交提现</Button>
              </div>
            </Card>
            <Card title="充值订单">
              <div className="app-list">
                {orders.length ? orders.map((item) => (
                  <div className="app-list-item" key={item.id}>
                    <div className="app-list-main">
                      <strong>{item.recharge_no}</strong>
                      <p className="app-small app-muted">¥{item.amount.toFixed(2)} · 到账 ¥{item.total_credit.toFixed(2)} · {formatTime(item.created_at ?? undefined)}</p>
                    </div>
                    <div className="app-actions">
                      <Badge tone={item.status === "paid" ? "green" : item.status === "pending" ? "orange" : "default"}>{item.status === "paid" ? "已到账" : item.status === "pending" ? "待支付" : "已取消"}</Badge>
                      {item.status === "pending" ? <Button variant="secondary" onClick={() => void cancelRecharge(item.id)}>取消</Button> : null}
                    </div>
                  </div>
                )) : <Empty>暂无充值订单</Empty>}
              </div>
            </Card>
          </div>

          <Card title="提现记录">
            <div className="app-list">
              {withdrawals.length ? withdrawals.map((item) => (
                <div className="app-list-item" key={item.id}>
                  <div className="app-list-main">
                    <strong>{item.withdraw_no}</strong>
                    <p className="app-small app-muted">提现 ¥{item.amount.toFixed(2)} · 手续费 ¥{item.fee_amount.toFixed(2)} · 实际 ¥{item.actual_amount.toFixed(2)} · {item.account_info}</p>
                  </div>
                  <div className="app-actions">
                    <Badge tone={item.status === "paid" ? "green" : item.status === "rejected" ? "red" : "orange"}>{WITHDRAW_STATUS[item.status] ?? item.status}</Badge>
                    {item.status === "pending" ? <Button variant="secondary" onClick={() => void cancelWithdrawal(item.id)}>取消申请</Button> : null}
                  </div>
                </div>
              )) : <Empty>暂无提现记录</Empty>}
            </div>
          </Card>

          <Card title="资产流水">
            <div className="app-list asset-flow-list">
              {logs.length ? logs.map((item) => (
                <div className="app-list-item" key={item.id}>
                  <div className="app-list-main">
                    <strong>{ASSET_LABELS[item.asset_type] ?? item.asset_type} · {item.reason}</strong>
                    <p className="app-small app-muted">流水号 {item.ref_id} · {formatTime(item.created_at ?? undefined)}</p>
                  </div>
                  <div className="app-list-main" style={{ textAlign: "right", flex: "0 0 auto" }}>
                    <strong>{item.change >= 0 ? "+" : ""}{item.change.toFixed(2)}</strong>
                    <p className="app-small app-muted">余额 {item.balance_after.toFixed(2)}</p>
                  </div>
                </div>
              )) : <Empty>暂无资产流水</Empty>}
            </div>
          </Card>

          <Card title="短信验证码与微信绑定">
            <div className="toolbar">
              <Field label="短信用途">
                <select className="sb-input" value={smsPurpose} onChange={(e) => setSmsPurpose(e.target.value)}>
                  <option value="bind">绑定手机</option><option value="login">登录</option><option value="pay_password">支付密码</option><option value="withdraw">提现</option>
                </select>
              </Field>
              <Field label="手机号（留空=账号绑定手机）"><Input value={smsMobile} onChange={(e) => setSmsMobile(e.target.value)} /></Field>
              <Button variant="secondary" onClick={() => void sendSms()}>发送验证码</Button>
            </div>
            <div className="toolbar">
              <Field label="小程序登录 code（mock 可用任意值）"><Input value={wxCode} onChange={(e) => setWxCode(e.target.value)} /></Field>
              <Button onClick={() => void bindWechat()} disabled={!wxCode}>绑定小程序</Button>
              {wxBinding ? <Button variant="secondary" onClick={() => void unbindWechat()}>解绑</Button> : null}
              {wxBinding ? <Badge tone="green">已绑定 {wxBinding.openid}</Badge> : <Badge>未绑定</Badge>}
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
