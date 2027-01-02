import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, DataTable, Field, Input, Page, formatTime, statusText } from "@salebot/ui";
import { downloadFile } from "@salebot/api-client";
import {
  adminMallApi,
  type MallDistributionApplication,
  type MallDistributionCommissionAdmin,
  type MallDistributionGoodsAdmin,
  type MallDistributionLevelAdmin,
  type MallDistributionMemberAdmin,
  type MallDistributionSettings,
} from "../api";

type TabKey = "applications" | "members" | "levels" | "goods" | "commissions" | "settings";
const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "applications", label: "申请审核" },
  { key: "members", label: "分销会员" },
  { key: "levels", label: "分销等级" },
  { key: "goods", label: "分销商品" },
  { key: "commissions", label: "佣金记录" },
  { key: "settings", label: "分销设置" },
];

export default function MallDistributionAdminPage() {
  const [tab, setTab] = useState<TabKey>("applications");
  return (
    <Page title="分销管理" description="分销资格审核、等级/关系链、分销商品比例、佣金结算与失效、以及分销开关设置。">
      <div className="sb-tabs">
        {TABS.map((item) => (
          <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>
            {item.label}
          </button>
        ))}
      </div>
      {tab === "applications" ? <ApplicationPanel /> : tab === "members" ? <MemberPanel /> : tab === "levels" ? <LevelPanel /> : tab === "goods" ? <GoodsPanel /> : tab === "commissions" ? <CommissionPanel /> : <SettingsPanel />}
    </Page>
  );
}

function Feedback({ error, notice }: { error: string; notice: string }) {
  return <>{error ? <p className="app-error">{error}</p> : null}{notice ? <p className="app-success">{notice}</p> : null}</>;
}

function ApplicationPanel() {
  const [items, setItems] = useState<MallDistributionApplication[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.distributionApplications()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "申请加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function review(item: MallDistributionApplication, action: "approve" | "reject") {
    const note = action === "reject" ? window.prompt("驳回原因") ?? "" : "";
    if (action === "reject" && !note) return;
    setError(""); setNotice("");
    try {
      await adminMallApi.reviewDistributionApplication(item.id, { action, note });
      setNotice(action === "approve" ? "已通过分销申请" : "已驳回分销申请");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "审核失败"); }
  }
  return (
    <Card title="分销申请">
      <Feedback error={error} notice={notice} />
      <DataTable
        headers={["账号", "状态", "申请说明", "审核备注", "提交时间", "操作"]}
        rows={items.map((item) => [
          item.account?.username ?? item.account_id,
          <Badge key="s" tone={item.status === "approved" ? "green" : item.status === "pending" ? "orange" : "default"}>{statusText(item.status)}</Badge>,
          item.note || "-",
          item.reviewer_note || "-",
          item.created_at ? formatTime(item.created_at) : "-",
          item.status === "pending"
            ? <span key="a" className="app-actions"><Button onClick={() => void review(item, "approve")}>通过</Button><Button variant="danger" onClick={() => void review(item, "reject")}>驳回</Button></span>
            : "-",
        ])}
      />
    </Card>
  );
}

function MemberPanel() {
  const [items, setItems] = useState<MallDistributionMemberAdmin[]>([]);
  const [levels, setLevels] = useState<MallDistributionLevelAdmin[]>([]);
  const [keyword, setKeyword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try {
      const [members, levelList] = await Promise.all([
        adminMallApi.distributionMembers({ keyword, page: 1, page_size: 50 }),
        adminMallApi.distributionLevels(),
      ]);
      setItems(members.items ?? []);
      setLevels(levelList.items ?? []);
    } catch (err) { setError(err instanceof Error ? err.message : "会员加载失败"); }
  }, [keyword]);
  useEffect(() => { void load(); }, [load]);
  async function toggle(item: MallDistributionMemberAdmin) {
    setError(""); setNotice("");
    try {
      if (item.is_frozen) await adminMallApi.unfreezeDistributionMember(item.id);
      else await adminMallApi.freezeDistributionMember(item.id);
      setNotice(item.is_frozen ? "已解冻分销会员" : "已冻结分销会员（暂停绑定与分佣）");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
  }
  async function setLevel(item: MallDistributionMemberAdmin, levelId: string) {
    setError(""); setNotice("");
    try {
      await adminMallApi.setDistributionMemberLevel(item.id, levelId);
      setNotice("已调整会员等级");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "调整失败"); }
  }
  return (
    <Card title="分销会员" actions={<span className="app-actions"><Input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="账号/昵称/邀请码" /><Button variant="secondary" onClick={() => void load()}>查询</Button></span>}>
      <Feedback error={error} notice={notice} />
      <DataTable
        headers={["账号", "资格", "冻结", "邀请码", "上级", "等级", "加入时间", "操作"]}
        rows={items.map((item) => [
          `${item.account?.display_name ?? ""}（${item.account?.username ?? item.account_id.slice(-6)}）`,
          <Badge key="d" tone={item.is_distribution ? "green" : "default"}>{item.is_distribution ? "已开通" : "未开通"}</Badge>,
          item.is_frozen ? "是" : "否",
          item.invite_code,
          item.parent_account_id ? item.parent_account_id.slice(-6) : "-",
          <select key="lv" className="sb-input" value={item.level_id} onChange={(e) => void setLevel(item, e.target.value)}>
            <option value="">未定级</option>
            {levels.map((level) => <option key={level.id} value={level.id}>L{level.level} {level.name}</option>)}
          </select>,
          item.approved_at ? formatTime(item.approved_at) : "-",
          <Button key="o" variant={item.is_frozen ? "secondary" : "danger"} onClick={() => void toggle(item)}>{item.is_frozen ? "解冻" : "冻结"}</Button>,
        ])}
      />
    </Card>
  );
}

function LevelPanel() {
  const [items, setItems] = useState<MallDistributionLevelAdmin[]>([]);
  const [form, setForm] = useState({ name: "", level: "1", ratio: "0.05", condition_type: "none", condition_value: "0" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.distributionLevels()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "等级加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    if (!form.name.trim()) { setError("请填写等级名称"); return; }
    setError(""); setNotice("");
    try {
      await adminMallApi.saveDistributionLevel({
        name: form.name.trim(), level: Number(form.level), ratio: Number(form.ratio),
        condition_type: form.condition_type, condition_value: Number(form.condition_value),
      });
      setNotice("分销等级已保存");
      setForm({ ...form, name: "" });
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }
  async function toggle(item: MallDistributionLevelAdmin) {
    setError(""); setNotice("");
    try {
      await adminMallApi.saveDistributionLevel({ ...item, status: item.status === "on" ? "off" : "on" }, item.id);
      setNotice(item.status === "on" ? "等级已停用" : "等级已启用");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
  }
  async function remove(item: MallDistributionLevelAdmin) {
    setError(""); setNotice("");
    try {
      await adminMallApi.deleteDistributionLevel(item.id);
      setNotice("等级已删除");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "删除失败"); }
  }
  return (
    <>
      <Card title="新增分销等级">
        <Feedback error={error} notice={notice} />
        <div className="sb-grid-3">
          <Field label="等级名称"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="等级序号"><Input type="number" value={form.level} onChange={(e) => setForm({ ...form, level: e.target.value })} /></Field>
          <Field label="佣金比例（0~1）"><Input type="number" step="0.01" value={form.ratio} onChange={(e) => setForm({ ...form, ratio: e.target.value })} /></Field>
          <Field label="升级条件类型（none/order_count/invite_count/commission）"><Input value={form.condition_type} onChange={(e) => setForm({ ...form, condition_type: e.target.value })} /></Field>
          <Field label="升级条件值"><Input type="number" value={form.condition_value} onChange={(e) => setForm({ ...form, condition_value: e.target.value })} /></Field>
        </div>
        <div style={{ marginTop: 12 }}><Button onClick={() => void create()}>保存等级</Button></div>
      </Card>
      <Card title="分销等级">
        <DataTable
          headers={["等级", "名称", "佣金比例", "升级条件", "状态", "操作"]}
          rows={items.map((item) => [
            `L${item.level}`, item.name, `${(item.ratio * 100).toFixed(1)}%`,
            item.condition_type === "none" ? "无" : `${item.condition_type} ≥ ${item.condition_value}`,
            <Badge key="s" tone={item.status === "on" ? "green" : "default"}>{item.status === "on" ? "生效" : "停用"}</Badge>,
            <span key="o" className="app-actions"><Button variant="secondary" onClick={() => void toggle(item)}>{item.status === "on" ? "停用" : "启用"}</Button><Button variant="danger" onClick={() => void remove(item)}>删除</Button></span>,
          ])}
        />
      </Card>
    </>
  );
}

function GoodsPanel() {
  const [items, setItems] = useState<MallDistributionGoodsAdmin[]>([]);
  const [form, setForm] = useState({ product_id: "", ratio: "0.10", is_distribution: true, level_ratios: "{}" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.distributionGoods()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "分销商品加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function save() {
    if (!form.product_id.trim()) { setError("请填写商品 ID"); return; }
    let levelRatios: Record<string, number> = {};
    try { levelRatios = form.level_ratios.trim() ? JSON.parse(form.level_ratios) : {}; } catch { setError("等级比例 JSON 格式不正确"); return; }
    setError(""); setNotice("");
    try {
      await adminMallApi.saveDistributionGoods({
        product_id: form.product_id.trim(), is_distribution: form.is_distribution, ratio: Number(form.ratio), level_ratios: levelRatios,
      });
      setNotice("分销商品已保存");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }
  async function remove(id: string) {
    setError(""); setNotice("");
    try {
      await adminMallApi.deleteDistributionGoods(id);
      setNotice("分销商品配置已删除");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "删除失败"); }
  }
  return (
    <>
      <Card title="设置分销商品">
        <Feedback error={error} notice={notice} />
        <div className="sb-grid-3">
          <Field label="商品 ID"><Input value={form.product_id} onChange={(e) => setForm({ ...form, product_id: e.target.value })} /></Field>
          <Field label="商品佣金比例（0~1，0 回退等级比例）"><Input type="number" step="0.01" value={form.ratio} onChange={(e) => setForm({ ...form, ratio: e.target.value })} /></Field>
          <Field label={'等级覆盖比例 JSON（如 {"level_id":0.15}）'}><Input value={form.level_ratios} onChange={(e) => setForm({ ...form, level_ratios: e.target.value })} /></Field>
          <Field label="启用分销"><Input type="checkbox" checked={form.is_distribution} onChange={(e) => setForm({ ...form, is_distribution: e.target.checked })} /></Field>
        </div>
        <div style={{ marginTop: 12 }}><Button onClick={() => void save()}>保存分销商品</Button></div>
      </Card>
      <Card title="分销商品列表">
        <DataTable
          headers={["商品", "商品ID", "启用", "比例", "等级覆盖", "操作"]}
          rows={items.map((item) => [
            item.product?.title ?? "-", item.product_id,
            <Badge key="d" tone={item.is_distribution ? "green" : "default"}>{item.is_distribution ? "是" : "否"}</Badge>,
            `${(item.ratio * 100).toFixed(1)}%`,
            JSON.stringify(item.level_ratios ?? {}),
            <Button key="o" variant="danger" onClick={() => void remove(item.id)}>删除</Button>,
          ])}
        />
      </Card>
    </>
  );
}

function CommissionPanel() {
  const [items, setItems] = useState<MallDistributionCommissionAdmin[]>([]);
  const [status, setStatus] = useState("");
  const [orderId, setOrderId] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.distributionCommissions({ status, page: 1, page_size: 100 })).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "佣金加载失败"); }
  }, [status]);
  useEffect(() => { void load(); }, [load]);
  async function settle() {
    setError(""); setNotice("");
    try {
      const result = await adminMallApi.settleDistributionCommissions();
      setNotice(`结算完成：${result.settled} 笔，入账 ¥${result.amount.toFixed(2)}`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "结算失败"); }
  }
  async function generate() {
    if (!orderId.trim()) { setError("请填写订单 ID"); return; }
    setError(""); setNotice("");
    try {
      const result = await adminMallApi.generateDistributionForOrder(orderId.trim());
      setNotice(`补生成完成：新增 ${result.created} 条佣金记录`);
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "补生成失败"); }
  }
  return (
    <Card title="佣金记录" actions={<span className="app-actions"><Button variant="secondary" onClick={() => void downloadFile("/admin/mall/distribution/commissions/export", "mall-distribution-commissions.csv")}>导出 CSV</Button><Button onClick={() => void settle()}>立即结算</Button></span>}>
      <Feedback error={error} notice={notice} />
      <div className="app-actions" style={{ marginBottom: 12 }}>
        <select className="sb-input" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">全部状态</option><option value="pending">待结算</option><option value="settled">已结算</option><option value="invalid">已失效</option>
        </select>
        <Input value={orderId} onChange={(e) => setOrderId(e.target.value)} placeholder="订单 ID（补生成佣金）" />
        <Button variant="secondary" onClick={() => void generate()}>补生成佣金</Button>
      </div>
      <DataTable
        headers={["受益人", "订单号", "层级", "比例", "基数", "佣金", "状态", "失效/备注"]}
        rows={items.map((item) => [
          item.account?.username ?? item.account_id.slice(-6),
          item.order?.order_no ?? item.order_id,
          `第 ${item.level} 级`,
          `${(item.ratio * 100).toFixed(1)}%`,
          `¥${item.base_amount.toFixed(2)}`,
          `¥${item.commission_amount.toFixed(2)}`,
          <Badge key="s" tone={item.status === "settled" ? "green" : item.status === "pending" ? "orange" : "default"}>{item.status === "settled" ? "已结算" : item.status === "pending" ? "待结算" : "已失效"}</Badge>,
          item.invalid_reason || (item.settle_at ? formatTime(item.settle_at) : "-"),
        ])}
      />
    </Card>
  );
}

function SettingsPanel() {
  const [settings, setSettings] = useState<MallDistributionSettings | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setSettings(await adminMallApi.distributionSettings()); } catch (err) { setError(err instanceof Error ? err.message : "配置加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function save() {
    if (!settings) return;
    setError(""); setNotice("");
    try {
      setSettings(await adminMallApi.saveDistributionSettings(settings));
      setNotice("分销设置已保存");
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }
  async function rebuild() {
    setError(""); setNotice("");
    try {
      const result = await adminMallApi.rebuildDistributionRelations();
      setNotice(`关系链重建完成：${result.members} 个会员，${result.relations} 条关系（幂等）`);
    } catch (err) { setError(err instanceof Error ? err.message : "重建失败"); }
  }
  return settings ? (
    <Card title="分销设置">
      <Feedback error={error} notice={notice} />
      <div className="sb-grid-3">
        <Field label="启用分销（默认关闭，合规开关）"><Input type="checkbox" checked={settings.enabled} onChange={(e) => setSettings({ ...settings, enabled: e.target.checked })} /></Field>
        <Field label="自动审核申请"><Input type="checkbox" checked={settings.auto_approve} onChange={(e) => setSettings({ ...settings, auto_approve: e.target.checked })} /></Field>
        <Field label="自动升级等级"><Input type="checkbox" checked={settings.level_up_enabled} onChange={(e) => setSettings({ ...settings, level_up_enabled: e.target.checked })} /></Field>
        <Field label="分销层级（1~3）"><Input type="number" value={settings.max_depth} onChange={(e) => setSettings({ ...settings, max_depth: Number(e.target.value) })} /></Field>
        <Field label="默认佣金比例（0~1）"><Input type="number" step="0.01" value={settings.default_ratio} onChange={(e) => setSettings({ ...settings, default_ratio: Number(e.target.value) })} /></Field>
        <Field label="结算等待天数"><Input type="number" value={settings.settle_days} onChange={(e) => setSettings({ ...settings, settle_days: Number(e.target.value) })} /></Field>
      </div>
      <div className="app-actions" style={{ marginTop: 12 }}>
        <Button onClick={() => void save()}>保存分销设置</Button>
        <Button variant="secondary" onClick={() => void rebuild()}>重建关系链（幂等修复）</Button>
      </div>
    </Card>
  ) : <Feedback error={error} notice={notice} />;
}
