import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, DataTable, Field, Input, Page } from "@salebot/ui";
import { adminMallApi, type MallBargainAdminActivity, type MallBargainLaunchAdmin } from "../api";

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
  start_price: "100",
  floor_price: "80",
  knife_min_amount: "1",
  knife_max_amount: "5",
  time_limit_seconds: "3600",
  limit_count: "1",
  starts_at: localInput(new Date(Date.now() - 3600 * 1000)),
  ends_at: localInput(new Date(Date.now() + 2 * 3600 * 1000)),
};

export default function MallBargainAdminPage() {
  const [activities, setActivities] = useState<MallBargainAdminActivity[]>([]);
  const [launches, setLaunches] = useState<MallBargainLaunchAdmin[]>([]);
  const [knives, setKnives] = useState<Array<{ id: string; helper_account_id: string; amount: number; created_at: string }>>([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [a, l] = await Promise.all([adminMallApi.bargainActivities(), adminMallApi.bargainLaunches({ page: 1 })]);
      setActivities(a.items ?? []);
      setLaunches(l.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "砍价数据加载失败");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function create() {
    if (!form.product_id || !form.sku_id) { setError("请填写商品 ID 与规格 ID"); return; }
    setError(""); setNotice("");
    try {
      await adminMallApi.saveBargainActivity({
        product_id: form.product_id.trim(),
        sku_id: form.sku_id.trim(),
        start_price: Number(form.start_price),
        floor_price: Number(form.floor_price),
        knife_min_amount: Number(form.knife_min_amount),
        knife_max_amount: Number(form.knife_max_amount),
        time_limit_seconds: Number(form.time_limit_seconds),
        limit_count: Number(form.limit_count),
        starts_at: toIso(form.starts_at),
        ends_at: toIso(form.ends_at),
      });
      setNotice("砍价活动已创建");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }

  async function toggle(item: MallBargainAdminActivity) {
    setError(""); setNotice("");
    try {
      await adminMallApi.saveBargainActivity({ status: item.status === "on" ? "off" : "on" }, item.id);
      setNotice(item.status === "on" ? "活动已停用" : "活动已启用");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
  }

  async function showKnives(launchId: string) {
    setError(""); setNotice("");
    try {
      const result = await adminMallApi.bargainKnives(launchId);
      setKnives(result.items ?? []);
      setNotice(`发起 ${launchId.slice(-8)} 的助力记录已加载`);
    } catch (err) { setError(err instanceof Error ? err.message : "助力记录加载失败"); }
  }

  return (
    <Page title="砍价管理" description="配置砍价活动与单次助力金额区间，查看发起与助力记录。">
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      <Card title="新建砍价活动">
        <div className="sb-grid-3">
          <Field label="商品 ID"><Input value={form.product_id} onChange={(e) => setForm({ ...form, product_id: e.target.value })} /></Field>
          <Field label="规格 ID"><Input value={form.sku_id} onChange={(e) => setForm({ ...form, sku_id: e.target.value })} /></Field>
          <Field label="起始价"><Input type="number" value={form.start_price} onChange={(e) => setForm({ ...form, start_price: e.target.value })} /></Field>
          <Field label="底价"><Input type="number" value={form.floor_price} onChange={(e) => setForm({ ...form, floor_price: e.target.value })} /></Field>
          <Field label="单次最小砍价"><Input type="number" value={form.knife_min_amount} onChange={(e) => setForm({ ...form, knife_min_amount: e.target.value })} /></Field>
          <Field label="单次最大砍价"><Input type="number" value={form.knife_max_amount} onChange={(e) => setForm({ ...form, knife_max_amount: e.target.value })} /></Field>
          <Field label="有效时长（秒）"><Input type="number" value={form.time_limit_seconds} onChange={(e) => setForm({ ...form, time_limit_seconds: e.target.value })} /></Field>
          <Field label="每人发起次数（0 不限）"><Input type="number" value={form.limit_count} onChange={(e) => setForm({ ...form, limit_count: e.target.value })} /></Field>
          <Field label="开始时间"><Input type="datetime-local" value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} /></Field>
          <Field label="结束时间"><Input type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></Field>
        </div>
        <div style={{ marginTop: 12 }}><Button onClick={() => void create()}>创建砍价活动</Button></div>
      </Card>
      <Card title="砍价活动">
        <DataTable
          headers={["商品", "起始价/底价", "单次助力区间", "时间窗", "状态", "操作"]}
          rows={activities.map((item) => [
            `${item.product?.title ?? item.product_id}（${item.sku_id.slice(-6)}）`,
            `¥${item.start_price.toFixed(2)} → ¥${item.floor_price.toFixed(2)}`,
            `¥${item.knife_min_amount.toFixed(2)} ~ ¥${item.knife_max_amount.toFixed(2)}`,
            `${new Date(item.starts_at).toLocaleString()} ~ ${new Date(item.ends_at).toLocaleString()}`,
            <Badge key="s" tone={item.status === "on" ? "green" : "default"}>{item.status === "on" ? (item.live ? "进行中" : "未开始/已结束") : "已停用"}</Badge>,
            <Button key="o" variant="secondary" onClick={() => void toggle(item)}>{item.status === "on" ? "停用" : "启用"}</Button>,
          ])}
        />
      </Card>
      <Card title="砍价发起记录">
        <DataTable
          headers={["发起", "账号", "当前价", "助力人数", "状态", "截止时间", "操作"]}
          rows={launches.map((item) => [
            item.id.slice(-8),
            item.account_id.slice(-6),
            `¥${item.current_price.toFixed(2)}`,
            String(item.knife_count ?? 0),
            item.status,
            new Date(item.expire_at).toLocaleString(),
            <Button key="k" variant="secondary" onClick={() => void showKnives(item.id)}>助力明细</Button>,
          ])}
        />
      </Card>
      {knives.length ? (
        <Card title="助力明细">
          <DataTable
            headers={["助力人", "砍价金额", "时间"]}
            rows={knives.map((k) => [k.helper_account_id.slice(-6), `¥${k.amount.toFixed(2)}`, new Date(k.created_at).toLocaleString()])}
          />
        </Card>
      ) : null}
    </Page>
  );
}
