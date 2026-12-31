import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Field, Input, Page, Spinner, Textarea } from "@salebot/ui";
import { downloadFile } from "@salebot/api-client";
import {
  adminMallApi,
  type MallMember,
  type MallMemberLevel,
  type MallPayMethod,
  type MallRechargeOrder,
  type MallRechargeTemplate,
  type MallWithdrawRequest,
} from "../api";

type TabKey = "members" | "withdrawals" | "payMethods" | "recharge";
const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "members", label: "会员与等级" },
  { key: "withdrawals", label: "提现审核" },
  { key: "payMethods", label: "支付方式" },
  { key: "recharge", label: "充值模板与订单" },
];

export default function MallAssetsPage() {
  const [tab, setTab] = useState<TabKey>("members");
  return (
    <Page title="会员资产与支付配置" description="调整会员成长值、管理提现审核与出款、配置支付方式和充值模板。">
      <div className="sb-tabs">
        {TABS.map((item) => (
          <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>
            {item.label}
          </button>
        ))}
      </div>
      {tab === "members" ? <MemberPanel /> : tab === "withdrawals" ? <WithdrawPanel /> : tab === "payMethods" ? <PayMethodPanel /> : <RechargePanel />}
    </Page>
  );
}

function MemberPanel() {
  const [members, setMembers] = useState<MallMember[]>([]);
  const [levels, setLevels] = useState<MallMemberLevel[]>([]);
  const [keyword, setKeyword] = useState("");
  const [growth, setGrowth] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [m, l] = await Promise.all([adminMallApi.members(keyword), adminMallApi.memberLevels()]);
      setMembers(m.items ?? []);
      setLevels(l.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "会员加载失败");
    } finally {
      setLoading(false);
    }
  }, [keyword]);
  useEffect(() => { void load(); }, [load]);

  async function adjust(accountId: string) {
    const delta = Number(growth[accountId] || 0);
    if (!Number.isFinite(delta) || delta === 0) {
      setError("请输入非零成长值调整量");
      return;
    }
    setError("");
    setNotice("");
    try {
      await adminMallApi.adjustMember(accountId, { growth_delta: delta });
      setNotice("会员成长值已调整");
      setGrowth((current) => ({ ...current, [accountId]: "" }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "调整失败");
    }
  }

  return (
    <Card title="会员档案" actions={<Button variant="secondary" onClick={() => void load()}>刷新</Button>}>
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      <div className="toolbar">
        <Input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="按用户名、昵称或手机号搜索" />
        <Button onClick={() => void load()}>搜索</Button>
        {levels.map((level) => <Badge key={level.id}>{level.name} · {(level.discount_rate * 10).toFixed(1)} 折</Badge>)}
      </div>
      {loading ? <Spinner /> : (
        <div className="app-list">
          {members.map((member) => (
            <div className="app-list-item" key={member.account_id}>
              <div className="app-list-main">
                <strong>{member.display_name || member.username}</strong>
                <p className="app-muted">账号 {member.username} · 手机 {member.phone || "未绑定"} · 等级 {member.level_name || "未设置"} · 成长值 {member.growth_value} · 累计消费 ¥{member.total_consume.toFixed(2)}</p>
                <p className="app-small app-muted">支付密码 {member.pay_password_set ? "已设置" : "未设置"} · 账号 ID {member.account_id}</p>
              </div>
              <div className="app-actions">
                <Input value={growth[member.account_id] ?? ""} onChange={(e) => setGrowth((current) => ({ ...current, [member.account_id]: e.target.value }))} placeholder="成长值增减" style={{ width: 120 }} />
                <Button variant="secondary" onClick={() => void adjust(member.account_id)}>调整</Button>
              </div>
            </div>
          ))}
          {!members.length ? <p className="app-muted">没有匹配的会员</p> : null}
        </div>
      )}
    </Card>
  );
}

function WithdrawPanel() {
  const [items, setItems] = useState<MallWithdrawRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [notes, setNotes] = useState<Record<string, string>>({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems((await adminMallApi.withdrawals()).items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "提现申请加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function review(item: MallWithdrawRequest, action: "approve" | "reject") {
    const note = notes[item.id] || (action === "reject" ? window.prompt("驳回原因") ?? "" : "");
    if (action === "reject" && !note) return;
    setError("");
    setNotice("");
    try {
      await adminMallApi.reviewWithdrawal(item.id, { action, note });
      setNotice(action === "approve" ? "提现已审核通过，等待打款" : "提现已驳回并解冻余额");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "审核失败");
    }
  }

  async function pay(item: MallWithdrawRequest) {
    const note = notes[item.id] || window.prompt("请输入打款备注") || "";
    if (!note) {
      setError("打款必须填写备注");
      return;
    }
    setError("");
    setNotice("");
    try {
      await adminMallApi.payWithdrawal(item.id, note);
      setNotice("提现已完成出款");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "出款失败");
    }
  }

  async function startProcess(item: MallWithdrawRequest) {
    setError("");
    setNotice("");
    try {
      await adminMallApi.processWithdrawal(item.id, notes[item.id] ?? "");
      setNotice("已开始出款处理");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "开始出款失败");
    }
  }

  async function fail(item: MallWithdrawRequest) {
    const reason = notes[item.id] || window.prompt("请输入出款失败原因") || "";
    if (!reason) {
      setError("标记失败必须填写原因");
      return;
    }
    setError("");
    setNotice("");
    try {
      await adminMallApi.failWithdrawal(item.id, reason);
      setNotice("已标记出款失败并解冻余额");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    }
  }

  async function retry(item: MallWithdrawRequest) {
    setError("");
    setNotice("");
    try {
      await adminMallApi.retryWithdrawal(item.id, notes[item.id] ?? "");
      setNotice("已重新冻结余额，可再次出款");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "重试失败");
    }
  }

  return (
    <Card title="提现申请" actions={<span className="app-actions"><Button variant="secondary" onClick={() => void downloadFile("/admin/mall/withdrawals/export", "mall-withdrawals.csv")}>导出 CSV</Button><Button variant="secondary" onClick={() => void load()}>刷新</Button></span>}>
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      {loading ? <Spinner /> : (
        <div className="app-list">
          {items.map((item) => (
            <div className="app-list-item" key={item.id} style={{ alignItems: "flex-start" }}>
              <div className="app-list-main">
                <strong>{item.withdraw_no} · ¥{item.amount.toFixed(2)}</strong>
                <p className="app-muted">账号 {item.account_id} · 渠道 {item.channel} · 实际打款 ¥{item.actual_amount.toFixed(2)} · 手续费 ¥{item.fee_amount.toFixed(2)}</p>
                <p className="app-small app-muted">收款信息：{item.account_info} · 状态 {({ pending: "待审核", approved: "待打款", processing: "出款中", paid: "已打款", failed: "出款失败", rejected: "已驳回", cancelled: "已取消" } as Record<string, string>)[item.status] ?? item.status}</p>
                {item.payment_no ? <p className="app-small app-muted">出款流水：{item.payment_no} · 尝试 {item.payout_attempts ?? 0} 次</p> : null}
                {item.last_error ? <p className="app-small app-error">最近失败原因：{item.last_error}</p> : null}
                <Textarea rows={2} value={notes[item.id] ?? ""} onChange={(e) => setNotes((current) => ({ ...current, [item.id]: e.target.value }))} placeholder="审核/打款备注" />
              </div>
              <div className="app-actions">
                {item.status === "pending" ? <><Button onClick={() => void review(item, "approve")}>通过</Button><Button variant="danger" onClick={() => void review(item, "reject")}>驳回</Button></> : null}
                {item.status === "approved" ? <Button variant="secondary" onClick={() => void startProcess(item)}>开始出款</Button> : null}
                {item.status === "approved" || item.status === "processing" ? <><Button onClick={() => void pay(item)}>确认打款</Button><Button variant="danger" onClick={() => void fail(item)}>标记失败</Button></> : null}
                {item.status === "failed" ? <Button onClick={() => void retry(item)}>重试出款</Button> : null}
              </div>
            </div>
          ))}
          {!items.length ? <p className="app-muted">暂无提现申请</p> : null}
        </div>
      )}
    </Card>
  );
}

function PayMethodPanel() {
  const [items, setItems] = useState<MallPayMethod[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems((await adminMallApi.payMethods()).items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "支付方式加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function save() {
    setError("");
    setNotice("");
    try {
      await adminMallApi.savePayMethods(items);
      setNotice("支付方式配置已保存，新下单立即生效");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  }

  return (
    <Card title="支付方式配置" actions={<><Button variant="secondary" onClick={() => void load()}>刷新</Button> <Button onClick={() => void save()}>保存</Button></>}>
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      {loading ? <Spinner /> : (
        <div className="app-list">
          {items.map((item) => (
            <div className="app-list-item" key={item.code}>
              <div className="app-list-main">
                <strong>{item.name}（{item.code}）</strong>
                <p className="app-muted">{item.description || "未填写说明"} · 适用场景 {item.scenes.join(" / ")}</p>
              </div>
              <label className="app-actions">
                <input type="checkbox" checked={item.enabled} onChange={(e) => setItems((current) => current.map((row) => row.code === item.code ? { ...row, enabled: e.target.checked } : row))} /> 启用
              </label>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function RechargePanel() {
  const [templates, setTemplates] = useState<MallRechargeTemplate[]>([]);
  const [orders, setOrders] = useState<MallRechargeOrder[]>([]);
  const [form, setForm] = useState({ title: "", amount: "", bonus: "", points: "", growth: "" });
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [t, o] = await Promise.all([adminMallApi.rechargeTemplates(), adminMallApi.rechargeOrders()]);
      setTemplates(t.items ?? []);
      setOrders(o.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "充值配置加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function create() {
    setError("");
    setNotice("");
    if (!form.title || !Number(form.amount)) {
      setError("请填写模板标题与充值金额");
      return;
    }
    try {
      await adminMallApi.createRechargeTemplate({
        title: form.title,
        amount: Number(form.amount),
        bonus_amount: Number(form.bonus || 0),
        points_bonus: Number(form.points || 0),
        growth_bonus: Number(form.growth || 0),
        status: "on",
      });
      setNotice("充值模板已创建");
      setForm({ title: "", amount: "", bonus: "", points: "", growth: "" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建失败");
    }
  }

  return (
    <div className="app-stack">
      <Card title="新增充值模板">
        {error ? <p className="app-error">{error}</p> : null}
        {notice ? <p className="app-success">{notice}</p> : null}
        <div className="toolbar">
          <Field label="标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="例：充值 100 元" /></Field>
          <Field label="充值金额"><Input value={form.amount} onChange={(e) => setForm({ ...form, amount: e.target.value })} /></Field>
          <Field label="赠送余额"><Input value={form.bonus} onChange={(e) => setForm({ ...form, bonus: e.target.value })} /></Field>
          <Field label="赠送积分"><Input value={form.points} onChange={(e) => setForm({ ...form, points: e.target.value })} /></Field>
          <Field label="赠送成长值"><Input value={form.growth} onChange={(e) => setForm({ ...form, growth: e.target.value })} /></Field>
          <Button onClick={() => void create()}>创建模板</Button>
        </div>
      </Card>
      {loading ? <Spinner /> : (
        <>
          <Card title="充值模板">
            <div className="app-list">
              {templates.map((item) => (
                <div className="app-list-item" key={item.id}>
                  <div className="app-list-main"><strong>{item.title}</strong><p className="app-muted">充 ¥{item.amount.toFixed(2)} · 赠余额 ¥{item.bonus_amount.toFixed(2)} · 赠积分 {item.points_bonus} · 赠成长值 {item.growth_bonus}</p></div>
                  <Badge tone={item.status === "on" ? "green" : "default"}>{item.status === "on" ? "启用" : "停用"}</Badge>
                </div>
              ))}
            </div>
          </Card>
          <Card title="充值订单">
            <div className="app-list">
              {orders.map((order) => (
                <div className="app-list-item" key={order.id}>
                  <div className="app-list-main"><strong>{order.recharge_no}</strong><p className="app-muted">账号 {order.account_id} · 实付 ¥{order.amount.toFixed(2)} · 到账 ¥{order.total_credit.toFixed(2)} · {order.pay_method || "未选择方式"}</p></div>
                  <Badge tone={order.status === "paid" ? "green" : order.status === "pending" ? "orange" : "default"}>{order.status === "paid" ? "已到账" : order.status === "pending" ? "待支付" : "已取消"}</Badge>
                </div>
              ))}
              {!orders.length ? <p className="app-muted">暂无充值订单</p> : null}
            </div>
          </Card>
        </>
      )}
    </div>
  );
}
