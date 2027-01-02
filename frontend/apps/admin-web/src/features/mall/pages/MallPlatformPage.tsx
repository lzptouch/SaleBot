import { useCallback, useEffect, useState } from "react";
import { downloadFile } from "@salebot/api-client";
import { Badge, Button, Card, DataTable, Empty, Feedback, Field, Input, Page, Textarea, formatTime, statusText, type Data } from "@salebot/ui";
import { platformApi } from "../platformApi";

const TABS = [
  { key: "config", label: "站点/交易/功能" },
  { key: "sms", label: "短信" },
  { key: "storage", label: "存储与 CDN" },
  { key: "wechat", label: "微信与消息" },
  { key: "stats", label: "运营统计" },
  { key: "cron", label: "定时任务与缓存" },
  { key: "logs", label: "日志与导出" },
];

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function FieldInput({ field, value, onChange }: { field: Data; value: any; onChange: (value: any) => void }) {
  if (field.type === "bool") {
    return <label className="app-small"><input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} /> {field.label}</label>;
  }
  if (field.type === "select") {
    return <select className="sb-input" value={String(value ?? "")} onChange={(e) => onChange(e.target.value)}>{(field.options ?? []).map((opt: string) => <option key={opt} value={opt}>{opt}</option>)}</select>;
  }
  if (field.type === "text" || field.type === "json") {
    return <Textarea rows={field.type === "json" ? 4 : 3} value={typeof value === "string" ? value : JSON.stringify(value ?? {}, null, 2)} onChange={(e) => onChange(e.target.value)} />;
  }
  return <Input type={field.sensitive ? "password" : "text"} value={value ?? ""} placeholder={field.sensitive ? "留空保持不变" : ""} onChange={(e) => onChange(e.target.value)} />;
}

function ConfigEditor({ group, title, extra }: { group: string; title: string; extra?: React.ReactNode }) {
  const [items, setItems] = useState<Data[]>([]);
  const [values, setValues] = useState<Record<string, any>>({});
  const [description, setDescription] = useState("");
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    setError("");
    try {
      const data = await platformApi.settings(group);
      setItems(data.items ?? []); setDescription(data.description ?? "");
      const next: Record<string, any> = {};
      for (const item of data.items ?? []) next[item.key] = item.sensitive && item.value === "******" ? "" : item.value;
      setValues(next);
    } catch (err) { setError(errText(err, "配置加载失败")); }
  }, [group]);
  useEffect(() => { void load(); }, [load]);
  async function save() {
    setError(""); setNotice("");
    try {
      const payload: Data = {};
      for (const item of items) {
        const raw = values[item.key];
        if (item.type === "json" && typeof raw === "string") {
          payload[item.key] = raw.trim() ? JSON.parse(raw) : item.value ?? {};
        } else if (item.type === "int") payload[item.key] = Number(raw);
        else if (item.type === "float") payload[item.key] = Number(raw);
        else if (item.type === "bool") payload[item.key] = Boolean(raw);
        else payload[item.key] = raw ?? "";
      }
      await platformApi.saveSettings(group, payload);
      setNotice("配置已保存（密钥字段不回显）"); await load();
    } catch (err) { setError(errText(err, "保存失败（请检查 JSON/数值范围）")); }
  }
  return (
    <div className="app-stack">
      <Card title={title} actions={<span className="app-actions"><Button variant="secondary" onClick={() => void load()}>刷新</Button><Button onClick={() => void save()}>保存配置</Button></span>}>
        <Feedback error={error} message={notice} />
        {description ? <p className="app-muted">{description}</p> : null}
        <div className="app-stack">
          {items.map((field) => (
            <Field key={field.key} label={`${field.label}（${field.key}）${field.sensitive ? " · 敏感" : ""}`}>
              <FieldInput field={field} value={values[field.key]} onChange={(value) => setValues((prev) => ({ ...prev, [field.key]: value }))} />
              {field.description ? <span className="app-small app-muted">{field.description}</span> : null}
            </Field>
          ))}
        </div>
      </Card>
      {extra}
    </div>
  );
}

function SmsPanel() {
  const [mobile, setMobile] = useState(""); const [logs, setLogs] = useState<Data[]>([]);
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => { try { setLogs((await platformApi.smsLogs()).items ?? []); } catch (err) { setError(errText(err, "短信日志加载失败")); } }, []);
  useEffect(() => { void load(); }, [load]);
  async function test() {
    setError(""); setNotice("");
    try { const res = await platformApi.smsTest(mobile); setNotice(res.mock && res.debug_code ? `测试短信已发送（mock 验证码：${res.debug_code}）` : "测试短信已发送"); await load(); } catch (err) { setError(errText(err, "测试发送失败")); }
  }
  return (
    <ConfigEditor group="sms" title="短信服务配置" extra={(
      <>
        <Card title="测试发送与发送记录">
          <Feedback error={error} message={notice} />
          <div className="toolbar">
            <Field label="手机号"><Input value={mobile} onChange={(e) => setMobile(e.target.value)} /></Field>
            <Button onClick={() => void test()} disabled={!mobile}>发送测试验证码</Button>
            <Button variant="secondary" onClick={() => void load()}>刷新记录</Button>
          </div>
          <DataTable headers={["手机号", "场景", "用途", "模板", "服务商", "状态", "错误", "时间"]} rows={logs.map((row) => [
            row.mobile, row.scene, row.purpose, row.template_code, row.provider,
            <Badge tone={row.status === "sent" ? "green" : "red"}>{statusText(row.status)}</Badge>, row.error || "—", formatTime(row.created_at),
          ])} />
        </Card>
      </>
    )} />
  );
}

function MessagePanel() {
  const [templates, setTemplates] = useState<Data[]>([]); const [logs, setLogs] = useState<Data[]>([]);
  const [form, setForm] = useState({ scene: "", name: "", channels: ["site"], title: "", content: "", status: "on" });
  const [test, setTest] = useState({ scene: "order_shipped", account_id: "", channels: "site,sms,wechat" });
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { const [t, l] = await Promise.all([platformApi.messageTemplates(), platformApi.notifyLogs()]); setTemplates(t.items ?? []); setLogs(l.items ?? []); } catch (err) { setError(errText(err, "消息数据加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  function toggleChannel(channel: string) {
    setForm((f) => ({ ...f, channels: f.channels.includes(channel) ? f.channels.filter((c) => c !== channel) : [...f.channels, channel] }));
  }
  async function save() {
    setError(""); setNotice("");
    try { await platformApi.saveMessageTemplate(form); setNotice("消息模板已保存"); setForm({ scene: "", name: "", channels: ["site"], title: "", content: "", status: "on" }); await load(); } catch (err) { setError(errText(err, "保存模板失败")); }
  }
  async function runTest() {
    setError(""); setNotice("");
    try {
      const res = await platformApi.testNotify({ scene: test.scene, account_id: test.account_id || undefined, channels: test.channels.split(",").map((x) => x.trim()).filter(Boolean) });
      setNotice((res.items ?? []).map((x) => `${x.channel}:${x.status}${x.error ? `(${x.error})` : ""}`).join("；"));
      await load();
    } catch (err) { setError(errText(err, "测试发送失败")); }
  }
  return (
    <div className="app-stack">
      <Feedback error={error} message={notice} />
      <Card title="消息模板">
        <div className="toolbar">
          <Field label="场景"><Input value={form.scene} onChange={(e) => setForm({ ...form, scene: e.target.value })} placeholder="如 order_shipped" /></Field>
          <Field label="名称"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
          <Field label="渠道">
            <span className="app-actions">{["site", "sms", "wechat"].map((c) => <label key={c} className="app-small"><input type="checkbox" checked={form.channels.includes(c)} onChange={() => toggleChannel(c)} /> {c}</label>)}</span>
          </Field>
          <Field label="正文（支持 {order_no} 等变量）"><Textarea rows={2} value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} /></Field>
          <Button onClick={() => void save()}>保存模板</Button>
        </div>
        <DataTable headers={["场景", "名称", "渠道", "标题", "正文", "状态", "操作"]} rows={templates.map((row) => [
          row.scene, row.name, (row.channels ?? []).join(","), row.title, row.content, <Badge tone={row.status === "on" ? "green" : "default"}>{row.is_default ? "内置默认" : statusText(row.status)}</Badge>,
          <Button variant="secondary" onClick={() => setForm({ scene: row.scene, name: row.name ?? "", channels: row.channels ?? ["site"], title: row.title ?? "", content: row.content ?? "", status: row.status ?? "on" })}>编辑</Button>,
        ])} />
      </Card>
      <Card title="测试发送与通知日志">
        <div className="toolbar">
          <Field label="场景"><Input value={test.scene} onChange={(e) => setTest({ ...test, scene: e.target.value })} /></Field>
          <Field label="目标账号（留空=自己）"><Input value={test.account_id} onChange={(e) => setTest({ ...test, account_id: e.target.value })} /></Field>
          <Field label="渠道（逗号分隔）"><Input value={test.channels} onChange={(e) => setTest({ ...test, channels: e.target.value })} /></Field>
          <Button onClick={() => void runTest()}>发送测试</Button>
          <Button variant="secondary" onClick={() => void load()}>刷新</Button>
        </div>
        <DataTable headers={["场景", "渠道", "目标", "标题", "状态", "错误", "时间"]} rows={logs.map((row) => [
          row.scene, row.channel, row.target || row.account_id, row.title, <Badge tone={row.status === "sent" ? "green" : row.status === "failed" ? "red" : "default"}>{statusText(row.status)}</Badge>, row.error || "—", formatTime(row.created_at),
        ])} />
      </Card>
    </div>
  );
}

function StatsPanel() {
  const [days, setDays] = useState(30); const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(async () => { setError(""); try { setData(await platformApi.statsOverview(days)); } catch (err) { setError(errText(err, "统计加载失败")); } }, [days]);
  useEffect(() => { void load(); }, [load]);
  if (error) return <Feedback error={error} />;
  if (!data) return <Card title="运营统计"><Empty>加载中…</Empty></Card>;
  const members = data.members ?? {}; const products = data.products ?? {}; const trade = data.trade ?? {};
  return (
    <div className="app-stack">
      <Card title={`运营统计（近 ${days} 天）`} actions={<span className="app-actions"><select className="sb-input" value={days} onChange={(e) => setDays(Number(e.target.value))}><option value={7}>近 7 天</option><option value={30}>近 30 天</option><option value={90}>近 90 天</option></select><Button variant="secondary" onClick={() => void load()}>刷新</Button></span>}>
        <div className="app-stack">
          <Card title="会员">
            <DataTable headers={["总用户", "新增用户", "活跃买家", "余额总额", "积分总量"]} rows={[[members.total_users, members.new_users, members.active_buyers, `¥${Number(members.balance_total ?? 0).toFixed(2)}`, members.points_total]]} />
            <DataTable headers={["等级", "人数"]} rows={(members.level_distribution ?? []).map((x: Data) => [x.name, x.count])} />
          </Card>
          <Card title="商品">
            <DataTable headers={["商品总数", "在售", "总销量", "浏览量", "收藏", "低库存 SKU", "评价数", "平均评分"]} rows={[[products.total, products.on_sale, products.total_sales, products.total_views, products.favorites, products.low_stock_skus, products.reviews, products.avg_rating]]} />
          </Card>
          <Card title="交易">
            <DataTable headers={["订单总数", "期间下单", "期间支付单", "GMV", "客单价", "退款金额", "退款笔数", "自提单", "核销数"]} rows={[[trade.total_orders, trade.period_orders, trade.period_paid_orders, `¥${Number(trade.gmv ?? 0).toFixed(2)}`, `¥${Number(trade.avg_order_amount ?? 0).toFixed(2)}`, `¥${Number(trade.refund_amount ?? 0).toFixed(2)}`, trade.refund_count, trade.selffetch_orders, trade.verifications]]} />
            <DataTable headers={["支付方式", "订单数", "金额"]} rows={(trade.channels ?? []).map((x: Data) => [x.method, x.orders, `¥${Number(x.amount ?? 0).toFixed(2)}`])} />
          </Card>
          <Card title="访问">
            <p className="app-muted">来源：{data.visits?.source}；PV {data.visits?.pv}；UV：{data.visits?.uv ?? "未采集"}。{data.visits?.note}</p>
          </Card>
        </div>
      </Card>
    </div>
  );
}

function CronPanel() {
  const [jobs, setJobs] = useState<Data[]>([]); const [namespace, setNamespace] = useState("search_history");
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setJobs((await platformApi.cronJobs()).items ?? []); } catch (err) { setError(errText(err, "任务列表加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function save(row: Data, patch: Data) {
    setError(""); setNotice("");
    try { await platformApi.saveCronJob(row.key, { name: row.name, cron: row.cron, enabled: row.enabled, ...patch }); setNotice("任务配置已保存"); await load(); } catch (err) { setError(errText(err, "保存任务失败")); }
  }
  async function run(row: Data) {
    setError(""); setNotice("");
    try { const res = await platformApi.runCronJob(row.key); setNotice(`任务 ${row.key} 执行成功（${res.duration_ms} ms）`); await load(); } catch (err) { setError(errText(err, "任务执行失败")); await load(); }
  }
  async function clear() {
    setError(""); setNotice("");
    if (!window.confirm(`确认清理 ${namespace} 命名空间缓存？不会清理验证码/任务锁。`)) return;
    try { const res = await platformApi.clearCache(namespace); setNotice(`已清理 ${res.deleted} 个缓存键${res.truncated ? "（达到单次上限）" : ""}`); } catch (err) { setError(errText(err, "清理缓存失败")); }
  }
  return (
    <div className="app-stack">
      <Feedback error={error} message={notice} />
      <Card title="定时任务（白名单 handler）" actions={<Button variant="secondary" onClick={() => void load()}>刷新</Button>}>
        <p className="app-muted">cron 为 5 段 UTC 表达式；停用后调度器跳过该任务；手动执行带 Redis 任务锁并写审计。</p>
        <DataTable headers={["任务 key", "名称", "cron", "启用", "注册", "最近运行", "最近结果", "次数/失败", "操作"]} rows={jobs.map((row) => [
          row.key, row.name,
          <Input key={`${row.key}-cron`} value={row.cron} onChange={(e) => setJobs((prev) => prev.map((x) => x.key === row.key ? { ...x, cron: e.target.value } : x))} />,
          <input key={`${row.key}-enabled`} type="checkbox" checked={Boolean(row.enabled)} onChange={(e) => setJobs((prev) => prev.map((x) => x.key === row.key ? { ...x, enabled: e.target.checked } : x))} />,
          <Badge key={`${row.key}-reg`} tone={row.registered ? "green" : "red"}>{row.registered ? "已注册" : "未注册"}</Badge>,
          formatTime(row.last_run_at), String(row.last_result ?? "").slice(0, 80) || "—", `${row.run_count}/${row.fail_count}`,
          <span key={`${row.key}-actions`} className="app-actions"><Button variant="secondary" onClick={() => void save(row, { cron: row.cron, enabled: row.enabled })}>保存</Button>{row.registered ? <Button onClick={() => void run(row)}>立即执行</Button> : null}</span>,
        ])} />
      </Card>
      <Card title="缓存清理（命名空间白名单）">
        <div className="toolbar">
          <Field label="命名空间">
            <select className="sb-input" value={namespace} onChange={(e) => setNamespace(e.target.value)}>
              <option value="search_history">搜索历史 search_history</option><option value="browse_history">浏览足迹 browse_history</option>
              <option value="view_tokens">浏览计数令牌 view_tokens</option><option value="hot_product">热销榜 hot_product</option><option value="wechat_token">微信 access_token</option>
            </select>
          </Field>
          <Button variant="danger" onClick={() => void clear()}>清理缓存</Button>
        </div>
      </Card>
    </div>
  );
}

function LogsPanel() {
  const [logs, setLogs] = useState<Data[]>([]); const [action, setAction] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => { setError(""); try { setLogs((await platformApi.logs({ action })).items ?? []); } catch (err) { setError(errText(err, "日志加载失败")); } }, [action]);
  useEffect(() => { void load(); }, [load]);
  return (
    <div className="app-stack">
      <Card title="导出中心" actions={<Button variant="secondary" onClick={() => void load()}>刷新日志</Button>}>
        <div className="app-actions" style={{ flexWrap: "wrap" }}>
          <Button variant="secondary" onClick={() => void downloadFile("/admin/mall/orders/export", "mall-orders.csv")}>导出订单 CSV</Button>
          <Button variant="secondary" onClick={() => void downloadFile("/admin/mall/exports/members", "mall-members.csv")}>导出会员 CSV</Button>
          <Button variant="secondary" onClick={() => void downloadFile("/admin/mall/exports/products", "mall-products.csv")}>导出商品 CSV</Button>
          <Button variant="secondary" onClick={() => void downloadFile("/admin/mall/refund-orders/export", "mall-refund-orders.csv")}>导出售后退款流水</Button>
          <Button variant="secondary" onClick={() => void downloadFile("/admin/mall/logs/export", "mall-audit-logs.csv")}>导出审计日志</Button>
        </div>
      </Card>
      <Card title="商城操作日志">
        <Feedback error={error} />
        <div className="toolbar">
          <Field label="动作前缀"><Input value={action} onChange={(e) => setAction(e.target.value)} placeholder="默认 mall.*" /></Field>
          <Button variant="secondary" onClick={() => void load()}>查询</Button>
        </div>
        <DataTable headers={["时间", "操作者", "角色", "动作", "资源", "摘要"]} rows={logs.map((row) => [
          formatTime(row.created_at), row.actor_id, row.actor_role, row.action, `${row.resource_type}#${row.resource_id}`,
          JSON.stringify(row.after_data ?? {}).slice(0, 120),
        ])} />
      </Card>
    </div>
  );
}

export default function MallPlatformPage() {
  const [tab, setTab] = useState("config");
  return (
    <Page title="平台配置与任务" description="站点/交易/功能开关、短信、存储、微信消息、统计、任务与缓存、日志导出。">
      <div className="sb-tabs">
        {TABS.map((item) => <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>{item.label}</button>)}
      </div>
      {tab === "config" ? <ConfigEditor group="site" title="站点设置" extra={<ConfigEditor group="trading" title="商城交易" extra={<ConfigEditor group="features" title="功能开关" />} />} /> : null}
      {tab === "sms" ? <SmsPanel /> : null}
      {tab === "storage" ? <ConfigEditor group="storage" title="对象存储与 CDN" /> : null}
      {tab === "wechat" ? <div className="app-stack"><ConfigEditor group="wechat" title="微信/小程序/公众号配置" /><MessagePanel /></div> : null}
      {tab === "stats" ? <StatsPanel /> : null}
      {tab === "cron" ? <CronPanel /> : null}
      {tab === "logs" ? <LogsPanel /> : null}
    </Page>
  );
}
