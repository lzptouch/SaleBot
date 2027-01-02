import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, DataTable, Field, Input, Page } from "@salebot/ui";
import { adminMallApi, type MallTeamAdminActivity, type MallTeamFoundAdmin } from "../api";

function toIso(value: string): string {
  return value ? new Date(value).toISOString() : "";
}

function localInput(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}T${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

const EMPTY_FORM = {
  product_id: "",
  sku_id: "",
  team_price: "80",
  people_num: "2",
  time_limit_seconds: "3600",
  starts_at: localInput(new Date(Date.now() - 3600 * 1000)),
  ends_at: localInput(new Date(Date.now() + 2 * 3600 * 1000)),
  stock: "10",
  per_user_limit: "0",
};

const FOUND_STATUS: Record<string, string> = {
  open: "拼团中",
  success: "已成团",
  failed: "已失败",
  expired: "已过期",
};

export default function MallTeamAdminPage() {
  const [activities, setActivities] = useState<MallTeamAdminActivity[]>([]);
  const [founds, setFounds] = useState<MallTeamFoundAdmin[]>([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, f] = await Promise.all([adminMallApi.teamActivities(), adminMallApi.teamFounds({ page: 1 })]);
      setActivities(a.items ?? []);
      setFounds(f.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "拼团数据加载失败");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function create() {
    if (!form.product_id || !form.sku_id) { setError("请填写商品 ID 与规格 ID"); return; }
    setError(""); setNotice("");
    try {
      await adminMallApi.saveTeamActivity({
        product_id: form.product_id.trim(),
        sku_id: form.sku_id.trim(),
        team_price: Number(form.team_price),
        people_num: Number(form.people_num),
        time_limit_seconds: Number(form.time_limit_seconds),
        starts_at: toIso(form.starts_at),
        ends_at: toIso(form.ends_at),
        stock: Number(form.stock),
        per_user_limit: Number(form.per_user_limit),
      });
      setNotice("拼团活动已创建");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }

  async function toggle(item: MallTeamAdminActivity) {
    setError(""); setNotice("");
    try {
      await adminMallApi.saveTeamActivity({ status: item.status === "on" ? "off" : "on" }, item.id);
      setNotice(item.status === "on" ? "活动已停用" : "活动已启用");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
  }

  async function closeFound(found: MallTeamFoundAdmin) {
    setError(""); setNotice("");
    try {
      const result = await adminMallApi.closeTeamFound(found.id);
      setNotice(result.changed ? `已关闭并退款 ${result.refunded ?? 0} 笔订单` : "该团已结束");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "关闭失败"); }
  }

  return (
    <Page title="拼团管理" description="配置拼团商品、查看开团记录，并对异常团执行关闭与退款。">
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      <Card title="新建拼团活动">
        <div className="sb-grid-3">
          <Field label="商品 ID"><Input value={form.product_id} onChange={(e) => setForm({ ...form, product_id: e.target.value })} /></Field>
          <Field label="规格 ID"><Input value={form.sku_id} onChange={(e) => setForm({ ...form, sku_id: e.target.value })} /></Field>
          <Field label="拼团价"><Input type="number" value={form.team_price} onChange={(e) => setForm({ ...form, team_price: e.target.value })} /></Field>
          <Field label="成团人数"><Input type="number" value={form.people_num} onChange={(e) => setForm({ ...form, people_num: e.target.value })} /></Field>
          <Field label="有效时长（秒）"><Input type="number" value={form.time_limit_seconds} onChange={(e) => setForm({ ...form, time_limit_seconds: e.target.value })} /></Field>
          <Field label="活动库存"><Input type="number" value={form.stock} onChange={(e) => setForm({ ...form, stock: e.target.value })} /></Field>
          <Field label="每人限购（0 不限）"><Input type="number" value={form.per_user_limit} onChange={(e) => setForm({ ...form, per_user_limit: e.target.value })} /></Field>
          <Field label="开始时间"><Input type="datetime-local" value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} /></Field>
          <Field label="结束时间"><Input type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></Field>
        </div>
        <div style={{ marginTop: 12 }}><Button onClick={() => void create()}>创建拼团活动</Button></div>
      </Card>
      <Card title="拼团活动">
        <DataTable
          headers={["商品", "拼团价", "人数", "活动库存/已售", "时间窗", "状态", "操作"]}
          rows={activities.map((item) => [
            `${item.product?.title ?? item.product_id}（${item.sku_id.slice(-6)}）`,
            `¥${item.team_price.toFixed(2)}`,
            `${item.people_num} 人 / 限时 ${item.time_limit_seconds}s`,
            `${item.stock} / ${item.sold}`,
            `${new Date(item.starts_at).toLocaleString()} ~ ${new Date(item.ends_at).toLocaleString()}`,
            <Badge key="s" tone={item.status === "on" ? "green" : "default"}>{item.status === "on" ? (item.live ? "进行中" : "未开始/已结束") : "已停用"}</Badge>,
            <Button key="o" variant="secondary" onClick={() => void toggle(item)}>{item.status === "on" ? "停用" : "启用"}</Button>,
          ])}
        />
      </Card>
      <Card title="开团记录">
        <DataTable
          headers={["团 ID", "活动", "团长", "人数", "已支付/待支付", "状态", "截止时间", "操作"]}
          rows={founds.map((found) => [
            found.id.slice(-8),
            found.activity?.product?.title ?? found.activity_id,
            found.leader_account_id.slice(-6),
            `${found.joined}/${found.need}`,
            `${found.paid_count ?? 0} / ${found.pending_count ?? 0}`,
            <Badge key="s" tone={found.status === "success" ? "green" : found.status === "open" ? "blue" : "default"}>{FOUND_STATUS[found.status] ?? found.status}</Badge>,
            new Date(found.expire_at).toLocaleString(),
            found.status === "open" ? <Button key="c" variant="danger" onClick={() => void closeFound(found)}>关闭并退款</Button> : "-",
          ])}
        />
      </Card>
    </Page>
  );
}
