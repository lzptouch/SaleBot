import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, DataTable, Empty, Feedback, Field, Input, Page, Textarea, formatTime, statusText, type Data } from "@salebot/ui";
import { fulfillmentApi } from "../platformApi";

const TABS = [
  { key: "freight", label: "运费模板" },
  { key: "express", label: "快递公司" },
  { key: "shops", label: "自提门店与核销员" },
  { key: "pickup", label: "核销台" },
  { key: "printing", label: "面单与打印" },
  { key: "aftersale", label: "退款流水" },
];

function errText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function FreightPanel() {
  const [items, setItems] = useState<Data[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState("");
  const [form, setForm] = useState({ name: "", type: "fixed", default_fee: "0", free_threshold: "0", rules: "" });
  const load = useCallback(async () => {
    try { setItems((await fulfillmentApi.freightTemplates()).items ?? []); } catch (err) { setError(errText(err, "运费模板加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  function edit(row: Data) {
    setEditing(row.id);
    setForm({
      name: row.name ?? "", type: row.type ?? "fixed", default_fee: String(row.default_fee ?? 0), free_threshold: String(row.free_threshold ?? 0),
      rules: (row.rules ?? []).map((r: Data) => `${r.region_code}:${r.fee}`).join(","),
    });
  }
  async function save() {
    setError(""); setNotice("");
    try {
      const rules = form.rules.split(/[,，\n]/).map((part) => part.trim()).filter(Boolean).map((part) => {
        const [region_code, fee] = part.split(/[:：]/).map((x) => x.trim());
        return { region_code, fee: Number(fee ?? 0) };
      });
      const body = { name: form.name, type: form.type, default_fee: Number(form.default_fee), free_threshold: Number(form.free_threshold), rules };
      if (editing) { await fulfillmentApi.updateFreightTemplate(editing, body); setNotice("运费模板已更新"); }
      else { await fulfillmentApi.createFreightTemplate(body); setNotice("运费模板已创建"); }
      setEditing(""); setForm({ name: "", type: "fixed", default_fee: "0", free_threshold: "0", rules: "" });
      await load();
    } catch (err) { setError(errText(err, "保存失败")); }
  }
  async function remove(id: string) {
    try { await fulfillmentApi.deleteFreightTemplate(id); setNotice("模板已删除"); await load(); } catch (err) { setError(errText(err, "删除失败")); }
  }
  return (
    <Card title="运费模板" actions={<Button variant="secondary" onClick={() => void load()}>刷新</Button>}>
      <Feedback error={error} message={notice} />
      <p className="app-muted">地区规则格式：地区编码/名称:运费，逗号分隔；如 <code>广东省:6,新疆:25</code>。未绑定模板的商品按包邮处理。</p>
      <div className="toolbar">
        <Field label="名称"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label="类型">
          <select className="sb-input" value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>
            <option value="free">包邮</option><option value="fixed">统一运费</option><option value="region">按地区</option>
          </select>
        </Field>
        <Field label="默认运费"><Input value={form.default_fee} onChange={(e) => setForm({ ...form, default_fee: e.target.value })} /></Field>
        <Field label="免运费门槛（0=不限）"><Input value={form.free_threshold} onChange={(e) => setForm({ ...form, free_threshold: e.target.value })} /></Field>
        <Field label="地区规则"><Input value={form.rules} onChange={(e) => setForm({ ...form, rules: e.target.value })} placeholder="广东省:6,新疆:25" /></Field>
        <Button onClick={() => void save()}>{editing ? "保存修改" : "新增模板"}</Button>
        {editing ? <Button variant="secondary" onClick={() => { setEditing(""); setForm({ name: "", type: "fixed", default_fee: "0", free_threshold: "0", rules: "" }); }}>取消编辑</Button> : null}
      </div>
      <DataTable
        headers={["名称", "类型", "默认运费", "免运费门槛", "地区规则", "状态", "操作"]}
        rows={items.map((row) => [
          row.name, row.type, `¥${Number(row.default_fee ?? 0).toFixed(2)}`, `¥${Number(row.free_threshold ?? 0).toFixed(2)}`,
          (row.rules ?? []).map((r: Data) => `${r.region_code}:¥${Number(r.fee).toFixed(2)}`).join("，") || "—",
          <Badge tone={row.status === "on" ? "green" : "default"}>{row.status === "on" ? "启用" : "停用"}</Badge>,
          <span className="app-actions"><Button variant="secondary" onClick={() => edit(row)}>编辑</Button><Button variant="danger" onClick={() => void remove(row.id)}>删除</Button></span>,
        ])}
      />
    </Card>
  );
}

function ExpressPanel() {
  const [items, setItems] = useState<Data[]>([]);
  const [form, setForm] = useState({ code: "", name: "" });
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => { try { setItems((await fulfillmentApi.expressCompanies()).items ?? []); } catch (err) { setError(errText(err, "加载失败")); } }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    try { await fulfillmentApi.createExpressCompany(form); setForm({ code: "", name: "" }); setNotice("快递公司已新增"); await load(); } catch (err) { setError(errText(err, "新增失败")); }
  }
  async function toggle(row: Data) {
    try { await fulfillmentApi.updateExpressCompany(row.id, { status: row.status === "on" ? "off" : "on" }); await load(); } catch (err) { setError(errText(err, "更新失败")); }
  }
  return (
    <Card title="快递公司字典">
      <Feedback error={error} message={notice} />
      <div className="toolbar">
        <Field label="编码"><Input value={form.code} onChange={(e) => setForm({ ...form, code: e.target.value.toUpperCase() })} placeholder="如 SF" /></Field>
        <Field label="名称"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Button onClick={() => void create()}>新增快递公司</Button>
      </div>
      <DataTable headers={["编码", "名称", "状态", "操作"]} rows={items.map((row) => [row.code, row.name, <Badge tone={row.status === "on" ? "green" : "default"}>{row.status === "on" ? "启用" : "停用"}</Badge>, <Button variant="secondary" onClick={() => void toggle(row)}>{row.status === "on" ? "停用" : "启用"}</Button>])} />
    </Card>
  );
}

function ShopPanel() {
  const [shops, setShops] = useState<Data[]>([]);
  const [verifiers, setVerifiers] = useState<Data[]>([]);
  const [shopForm, setShopForm] = useState({ name: "", address: "", phone: "", business_hours: "9:00-18:00" });
  const [verifierForm, setVerifierForm] = useState({ shop_id: "", account_id: "", mobile: "" });
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try {
      const [shopRes, verifierRes] = await Promise.all([fulfillmentApi.shops(), fulfillmentApi.verifiers()]);
      setShops(shopRes.items ?? []); setVerifiers(verifierRes.items ?? []);
      setVerifierForm((f) => ({ ...f, shop_id: f.shop_id || shopRes.items?.[0]?.id || "" }));
    } catch (err) { setError(errText(err, "加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function createShop() { try { await fulfillmentApi.createShop(shopForm); setShopForm({ name: "", address: "", phone: "", business_hours: "9:00-18:00" }); setNotice("门店已创建"); await load(); } catch (err) { setError(errText(err, "创建门店失败")); } }
  async function createVerifier() { try { await fulfillmentApi.createVerifier(verifierForm); setVerifierForm({ ...verifierForm, account_id: "", mobile: "" }); setNotice("核销员已绑定"); await load(); } catch (err) { setError(errText(err, "绑定核销员失败")); } }
  return (
    <div className="app-stack">
      <Feedback error={error} message={notice} />
      <Card title="自提门店">
        <div className="toolbar">
          <Field label="名称"><Input value={shopForm.name} onChange={(e) => setShopForm({ ...shopForm, name: e.target.value })} /></Field>
          <Field label="地址"><Input value={shopForm.address} onChange={(e) => setShopForm({ ...shopForm, address: e.target.value })} /></Field>
          <Field label="电话"><Input value={shopForm.phone} onChange={(e) => setShopForm({ ...shopForm, phone: e.target.value })} /></Field>
          <Field label="营业时间"><Input value={shopForm.business_hours} onChange={(e) => setShopForm({ ...shopForm, business_hours: e.target.value })} /></Field>
          <Button onClick={() => void createShop()}>新增门店</Button>
        </div>
        <DataTable headers={["名称", "地址", "电话", "营业时间", "状态", "操作"]} rows={shops.map((row) => [
          row.name, row.address || "—", row.phone || "—", row.business_hours || "—",
          <Badge tone={row.status === "on" ? "green" : "default"}>{row.status === "on" ? "启用" : "停用"}</Badge>,
          <span className="app-actions"><Button variant="secondary" onClick={() => void fulfillmentApi.updateShop(row.id, { status: row.status === "on" ? "off" : "on" }).then(load)}>{row.status === "on" ? "停用" : "启用"}</Button></span>,
        ])} />
      </Card>
      <Card title="核销员">
        <div className="toolbar">
          <Field label="门店">
            <select className="sb-input" value={verifierForm.shop_id} onChange={(e) => setVerifierForm({ ...verifierForm, shop_id: e.target.value })}>
              <option value="">请选择</option>{shops.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
            </select>
          </Field>
          <Field label="账号 ID"><Input value={verifierForm.account_id} onChange={(e) => setVerifierForm({ ...verifierForm, account_id: e.target.value })} /></Field>
          <Field label="手机号"><Input value={verifierForm.mobile} onChange={(e) => setVerifierForm({ ...verifierForm, mobile: e.target.value })} /></Field>
          <Button onClick={() => void createVerifier()}>绑定核销员</Button>
        </div>
        <DataTable headers={["核销员编号", "门店", "账号", "手机号", "状态", "操作"]} rows={verifiers.map((row) => [
          row.verifier_no, shops.find((s) => s.id === row.shop_id)?.name ?? row.shop_id, row.account_id, row.mobile || "—",
          <Badge tone={row.status === "on" ? "green" : "default"}>{row.status === "on" ? "启用" : "停用"}</Badge>,
          <Button variant="danger" onClick={() => void fulfillmentApi.deleteVerifier(row.id).then(load)}>解绑</Button>,
        ])} />
      </Card>
    </div>
  );
}

function PickupPanel() {
  const [orders, setOrders] = useState<Data[]>([]);
  const [verifications, setVerifications] = useState<Data[]>([]);
  const [code, setCode] = useState(""); const [orderId, setOrderId] = useState("");
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try {
      const [orderRes, verifyRes] = await Promise.all([fulfillmentApi.verifiableOrders(), fulfillmentApi.verifications()]);
      setOrders(orderRes.items ?? []); setVerifications(verifyRes.items ?? []);
    } catch (err) { setError(errText(err, "核销台加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function verify() {
    setError(""); setNotice("");
    try {
      const result = await fulfillmentApi.verifyOrder({ code: code || undefined, order_id: orderId || undefined });
      setNotice(result.idempotent ? "该订单已核销（幂等返回）" : "核销成功，订单已完成");
      setCode(""); setOrderId(""); await load();
    } catch (err) { setError(errText(err, "核销失败")); }
  }
  return (
    <div className="app-stack">
      <Card title="核销操作">
        <Feedback error={error} message={notice} />
        <p className="app-muted">请让顾客出示 8 位核销码；核销员仅可核销所属门店订单。</p>
        <div className="toolbar">
          <Field label="核销码"><Input value={code} onChange={(e) => setCode(e.target.value)} placeholder="如 12345678" /></Field>
          <Field label="或订单 ID"><Input value={orderId} onChange={(e) => setOrderId(e.target.value)} placeholder="ord_xxx" /></Field>
          <Button onClick={() => void verify()} disabled={!code && !orderId}>确认核销</Button>
          <Button variant="secondary" onClick={() => void load()}>刷新待核销</Button>
        </div>
      </Card>
      <Card title={`待核销订单（${orders.length}）`}>
        {orders.length ? (
          <DataTable headers={["订单号", "用户", "门店", "实付", "支付时间", "操作"]} rows={orders.map((row) => [
            row.order_no, row.account_id, row.selffetch_shop_id, `¥${Number(row.pay_amount ?? 0).toFixed(2)}`, formatTime(row.paid_at),
            <Button variant="secondary" onClick={() => { setOrderId(row.id); setCode(""); }}>选中</Button>,
          ])} />
        ) : <Empty>暂无待核销订单</Empty>}
      </Card>
      <Card title="核销记录">
        <DataTable headers={["订单 ID", "门店", "核销员", "核销时间", "备注"]} rows={verifications.map((row) => [
          row.order_id, row.shop_id, row.verifier_id, formatTime(row.verified_at), row.note || "—",
        ])} />
      </Card>
    </div>
  );
}

const PRINT_KIND_LABELS: Record<string, string> = { print: "订单打印", test: "测试打印", face_sheet: "电子面单" };
const PRINT_STATUS_LABELS: Record<string, string> = { success: "成功", failed: "失败", pending: "处理中" };

function PrintingPanel() {
  const [senders, setSenders] = useState<Data[]>([]); const [templates, setTemplates] = useState<Data[]>([]);
  const [printers, setPrinters] = useState<Data[]>([]); const [logs, setLogs] = useState<Data[]>([]);
  const [senderForm, setSenderForm] = useState({ name: "", mobile: "", address: "", company_code: "SF" });
  const [templateForm, setTemplateForm] = useState({ company_code: "SF", template_id: "", provider: "mock" });
  const [printerForm, setPrinterForm] = useState({ name: "", sn: "", provider: "mock" });
  const [printForm, setPrintForm] = useState({ printer_id: "", order_id: "", request_id: "" });
  const [sheet, setSheet] = useState<Data | null>(null);
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try {
      const [s, t, p, l] = await Promise.all([fulfillmentApi.senders(), fulfillmentApi.faceTemplates(), fulfillmentApi.printers(), fulfillmentApi.printLogs()]);
      setSenders(s.items ?? []); setTemplates(t.items ?? []); setPrinters(p.items ?? []); setLogs(l.items ?? []);
      setPrintForm((f) => ({ ...f, printer_id: f.printer_id || p.items?.[0]?.id || "" }));
    } catch (err) { setError(errText(err, "打印配置加载失败")); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function createSender() { try { await fulfillmentApi.createSender(senderForm); setSenderForm({ name: "", mobile: "", address: "", company_code: "SF" }); setNotice("发件人已保存"); await load(); } catch (err) { setError(errText(err, "保存发件人失败")); } }
  async function createTemplate() { try { await fulfillmentApi.createFaceTemplate(templateForm); setTemplateForm({ ...templateForm, template_id: "" }); setNotice("面单模板已保存"); await load(); } catch (err) { setError(errText(err, "保存模板失败")); } }
  async function createPrinter() { try { await fulfillmentApi.createPrinter(printerForm); setPrinterForm({ name: "", sn: "", provider: "mock" }); setNotice("打印机已保存"); await load(); } catch (err) { setError(errText(err, "保存打印机失败")); } }
  async function print() {
    setError(""); setNotice("");
    try {
      const res = await fulfillmentApi.printOrder(printForm.printer_id, { order_id: printForm.order_id, request_id: printForm.request_id || crypto.randomUUID() });
      setNotice(res.idempotent ? "重复打印请求已幂等返回" : "打印任务已提交（mock/沙箱标记见日志）");
      await load();
    } catch (err) { setError(errText(err, "打印失败")); await load(); }
  }
  async function test(printerId: string) { try { await fulfillmentApi.testPrinter(printerId); setNotice("测试打印成功"); await load(); } catch (err) { setError(errText(err, "测试打印失败")); await load(); } }
  async function faceSheet() {
    setError(""); setNotice("");
    try { setSheet(await fulfillmentApi.generateFaceSheet({ order_id: printForm.order_id })); setNotice("面单已生成（未配置真实服务时使用显式 mock）"); } catch (err) { setError(errText(err, "面单生成失败")); }
  }
  return (
    <div className="app-stack">
      <Feedback error={error} message={notice} />
      <Card title="面单发件人">
        <div className="toolbar">
          <Field label="名称"><Input value={senderForm.name} onChange={(e) => setSenderForm({ ...senderForm, name: e.target.value })} /></Field>
          <Field label="手机"><Input value={senderForm.mobile} onChange={(e) => setSenderForm({ ...senderForm, mobile: e.target.value })} /></Field>
          <Field label="地址"><Input value={senderForm.address} onChange={(e) => setSenderForm({ ...senderForm, address: e.target.value })} /></Field>
          <Field label="快递编码"><Input value={senderForm.company_code} onChange={(e) => setSenderForm({ ...senderForm, company_code: e.target.value.toUpperCase() })} /></Field>
          <Button onClick={() => void createSender()}>新增发件人</Button>
        </div>
        <DataTable headers={["名称", "手机", "地址", "快递", "操作"]} rows={senders.map((row) => [row.name, row.mobile || "—", row.address || "—", row.company_code || "—", <Button variant="danger" onClick={() => void fulfillmentApi.deleteSender(row.id).then(load)}>删除</Button>])} />
      </Card>
      <Card title="面单模板">
        <div className="toolbar">
          <Field label="快递编码"><Input value={templateForm.company_code} onChange={(e) => setTemplateForm({ ...templateForm, company_code: e.target.value.toUpperCase() })} /></Field>
          <Field label="模板 ID"><Input value={templateForm.template_id} onChange={(e) => setTemplateForm({ ...templateForm, template_id: e.target.value })} /></Field>
          <Field label="服务商">
            <select className="sb-input" value={templateForm.provider} onChange={(e) => setTemplateForm({ ...templateForm, provider: e.target.value })}><option value="mock">mock（显式沙箱）</option><option value="kuaidi100">kuaidi100（未接入）</option></select>
          </Field>
          <Button onClick={() => void createTemplate()}>保存模板</Button>
        </div>
        <DataTable headers={["快递", "模板 ID", "服务商", "状态", "操作"]} rows={templates.map((row) => [row.company_code, row.template_id || "—", row.provider, <Badge tone={row.status === "on" ? "green" : "default"}>{row.status === "on" ? "启用" : "停用"}</Badge>, <Button variant="danger" onClick={() => void fulfillmentApi.deleteFaceTemplate(row.id).then(load)}>删除</Button>])} />
      </Card>
      <Card title="云打印机">
        <div className="toolbar">
          <Field label="名称"><Input value={printerForm.name} onChange={(e) => setPrinterForm({ ...printerForm, name: e.target.value })} /></Field>
          <Field label="设备 SN"><Input value={printerForm.sn} onChange={(e) => setPrinterForm({ ...printerForm, sn: e.target.value })} /></Field>
          <Field label="服务商">
            <select className="sb-input" value={printerForm.provider} onChange={(e) => setPrinterForm({ ...printerForm, provider: e.target.value })}><option value="mock">mock（显式沙箱）</option><option value="feie">飞鹅（未接入）</option><option value="yuntong">易联云（未接入）</option></select>
          </Field>
          <Button onClick={() => void createPrinter()}>新增打印机</Button>
        </div>
        <DataTable headers={["名称", "SN", "服务商", "状态", "操作"]} rows={printers.map((row) => [row.name, row.sn || "—", row.provider, <Badge tone={row.status === "on" ? "green" : "default"}>{row.status === "on" ? "启用" : "停用"}</Badge>, <span className="app-actions"><Button variant="secondary" onClick={() => void test(row.id)}>测试打印</Button><Button variant="danger" onClick={() => void fulfillmentApi.deletePrinter(row.id).then(load)}>删除</Button></span>])} />
      </Card>
      <Card title="打印与面单">
        <div className="toolbar">
          <Field label="打印机"><select className="sb-input" value={printForm.printer_id} onChange={(e) => setPrintForm({ ...printForm, printer_id: e.target.value })}><option value="">请选择</option>{printers.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</select></Field>
          <Field label="订单 ID"><Input value={printForm.order_id} onChange={(e) => setPrintForm({ ...printForm, order_id: e.target.value })} /></Field>
          <Field label="请求 ID（幂等键）"><Input value={printForm.request_id} onChange={(e) => setPrintForm({ ...printForm, request_id: e.target.value })} placeholder="留空则自动生成" /></Field>
          <Button onClick={() => void print()} disabled={!printForm.printer_id || !printForm.order_id}>打印订单</Button>
          <Button variant="secondary" onClick={() => void faceSheet()} disabled={!printForm.order_id}>生成电子面单</Button>
        </div>
        {sheet ? <Textarea rows={6} readOnly value={JSON.stringify(sheet, null, 2)} /> : null}
        <DataTable headers={["类型", "订单", "打印机", "状态", "错误", "时间"]} rows={logs.map((row) => [
          PRINT_KIND_LABELS[row.kind] ?? row.kind,
          row.order_id || "—",
          printers.find((p) => p.id === row.printer_id)?.name ?? (row.printer_id ? "已删除/未知打印机" : "—"),
          <Badge tone={row.status === "success" ? "green" : "red"}>{PRINT_STATUS_LABELS[row.status] ?? row.status}</Badge>,
          row.error || "—", formatTime(row.created_at),
        ])} />
      </Card>
    </div>
  );
}

function AfterSalePanel() {
  const [items, setItems] = useState<Data[]>([]);
  const [error, setError] = useState(""); const [notice, setNotice] = useState("");
  const load = useCallback(async () => { try { setItems((await fulfillmentApi.refundOrders()).items ?? []); } catch (err) { setError(errText(err, "退款流水加载失败")); } }, []);
  useEffect(() => { void load(); }, [load]);
  async function retry(id: string) { setError(""); setNotice(""); try { const res = await fulfillmentApi.retryRefundOrder(id); setNotice(res.status === "success" ? "退款重试成功" : "退款仍失败，请稍后重试"); await load(); } catch (err) { setError(errText(err, "重试失败")); } }
  async function fail(id: string) { const reason = window.prompt("标记失败原因", "渠道退款失败"); if (!reason) return; try { await fulfillmentApi.failRefundOrder(id, reason); setNotice("已标记失败"); await load(); } catch (err) { setError(errText(err, "操作失败")); } }
  return (
    <Card title="退款流水（按售后单幂等）" actions={<Button variant="secondary" onClick={() => void load()}>刷新</Button>}>
      <Feedback error={error} message={notice} />
      <DataTable headers={["退款单号", "售后单", "订单", "金额", "渠道", "状态", "失败原因", "尝试次数", "操作"]} rows={items.map((row) => [
        row.refund_no, row.request_id, row.order_id, `¥${Number(row.amount ?? 0).toFixed(2)}`, row.channel,
        <Badge tone={row.status === "success" ? "green" : row.status === "failed" ? "red" : "default"}>{statusText(row.status)}</Badge>,
        row.failure_reason || "—", row.attempts ?? 0,
        <span className="app-actions">{row.status !== "success" ? <Button variant="secondary" onClick={() => void retry(row.id)}>重试</Button> : null}{row.status !== "success" ? <Button variant="danger" onClick={() => void fail(row.id)}>标记失败</Button> : null}</span>,
      ])} />
      <p className="app-muted">售后单的取消/再次申请/退货物流由用户在订单详情操作；审核、收货、拒绝收货沿用订单履约页的售后操作。</p>
    </Card>
  );
}

export default function MallFulfillmentPage() {
  const [tab, setTab] = useState("freight");
  return (
    <Page title="履约与自提" description="运费模板、快递公司、自提门店/核销员、核销台、面单打印与退款流水。">
      <div className="sb-tabs">
        {TABS.map((item) => <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>{item.label}</button>)}
      </div>
      {tab === "freight" ? <FreightPanel /> : null}
      {tab === "express" ? <ExpressPanel /> : null}
      {tab === "shops" ? <ShopPanel /> : null}
      {tab === "pickup" ? <PickupPanel /> : null}
      {tab === "printing" ? <PrintingPanel /> : null}
      {tab === "aftersale" ? <AfterSalePanel /> : null}
    </Page>
  );
}
