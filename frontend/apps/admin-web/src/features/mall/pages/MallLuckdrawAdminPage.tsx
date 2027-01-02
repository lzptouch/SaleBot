import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, DataTable, Field, Input, Page, statusText } from "@salebot/ui";
import { adminMallApi, type MallLuckdrawConfigAdmin, type MallLuckdrawPrizeAdmin, type MallLuckdrawRecordAdmin } from "../api";

const EMPTY_PRIZE = { name: "", prize_type: "integral", value: "10", weight: "1", stock: "-1", sort_order: "0", status: "on" };

export default function MallLuckdrawAdminPage() {
  const [prizes, setPrizes] = useState<MallLuckdrawPrizeAdmin[]>([]);
  const [records, setRecords] = useState<MallLuckdrawRecordAdmin[]>([]);
  const [config, setConfig] = useState<MallLuckdrawConfigAdmin | null>(null);
  const [form, setForm] = useState(EMPTY_PRIZE);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [p, r, c] = await Promise.all([adminMallApi.luckdrawPrizes(), adminMallApi.luckdrawRecords({ page: 1 }), adminMallApi.luckdrawConfig()]);
      setPrizes(p.items ?? []);
      setRecords(r.items ?? []);
      setConfig(c);
    } catch (err) {
      setError(err instanceof Error ? err.message : "抽奖数据加载失败");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function saveConfig() {
    if (!config) return;
    setError(""); setNotice("");
    try {
      const saved = await adminMallApi.saveLuckdrawConfig(config);
      setConfig(saved);
      setNotice("抽奖配置已保存");
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }

  async function createPrize() {
    if (!form.name.trim()) { setError("请填写奖品名称"); return; }
    setError(""); setNotice("");
    try {
      await adminMallApi.saveLuckdrawPrize({
        name: form.name.trim(), prize_type: form.prize_type, value: form.value, weight: Number(form.weight),
        stock: Number(form.stock), sort_order: Number(form.sort_order), status: form.status,
      });
      setNotice("奖品已创建");
      setForm({ ...EMPTY_PRIZE });
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }

  async function toggle(prize: MallLuckdrawPrizeAdmin) {
    setError(""); setNotice("");
    try {
      await adminMallApi.saveLuckdrawPrize({ ...prize, status: prize.status === "on" ? "off" : "on" }, prize.id);
      setNotice(prize.status === "on" ? "奖品已停用" : "奖品已启用");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
  }

  async function remove(prize: MallLuckdrawPrizeAdmin) {
    setError(""); setNotice("");
    try {
      await adminMallApi.deleteLuckdrawPrize(prize.id);
      setNotice("奖品已删除");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "删除失败"); }
  }

  return (
    <Page title="积分抽奖管理" description="配置每次消耗积分、每日次数与奖品权重/库存，查看抽奖记录。">
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      {config ? (
        <Card title="抽奖配置">
          <div className="sb-grid-3">
            <Field label="启用抽奖">
              <Input type="checkbox" checked={config.enabled} onChange={(e) => setConfig({ ...config, enabled: e.target.checked })} />
            </Field>
            <Field label="每次消耗积分（0 免费）"><Input type="number" value={config.cost_integral} onChange={(e) => setConfig({ ...config, cost_integral: Number(e.target.value) })} /></Field>
            <Field label="每日次数（0 不限）"><Input type="number" value={config.daily_limit} onChange={(e) => setConfig({ ...config, daily_limit: Number(e.target.value) })} /></Field>
            <Field label="总次数（0 不限）"><Input type="number" value={config.total_limit} onChange={(e) => setConfig({ ...config, total_limit: Number(e.target.value) })} /></Field>
          </div>
          <div style={{ marginTop: 12 }}><Button onClick={() => void saveConfig()}>保存配置</Button></div>
        </Card>
      ) : null}
      <Card title="新增奖品">
        <div className="sb-grid-3">
          <Field label="奖品名称"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
          <Field label="类型（integral/coupon/product/none）"><Input value={form.prize_type} onChange={(e) => setForm({ ...form, prize_type: e.target.value })} /></Field>
          <Field label="值（积分数/券 ID/商品 ID）"><Input value={form.value} onChange={(e) => setForm({ ...form, value: e.target.value })} /></Field>
          <Field label="权重"><Input type="number" value={form.weight} onChange={(e) => setForm({ ...form, weight: e.target.value })} /></Field>
          <Field label="库存（-1 不限）"><Input type="number" value={form.stock} onChange={(e) => setForm({ ...form, stock: e.target.value })} /></Field>
          <Field label="排序"><Input type="number" value={form.sort_order} onChange={(e) => setForm({ ...form, sort_order: e.target.value })} /></Field>
        </div>
        <div style={{ marginTop: 12 }}><Button onClick={() => void createPrize()}>创建奖品</Button></div>
      </Card>
      <Card title="奖品列表">
        <DataTable
          headers={["名称", "类型", "值", "权重", "库存", "排序", "状态", "操作"]}
          rows={prizes.map((prize) => [
            prize.name, prize.prize_type, prize.value, String(prize.weight), prize.stock === -1 ? "不限" : String(prize.stock), String(prize.sort_order),
            <Badge key="s" tone={prize.status === "on" ? "green" : "default"}>{prize.status === "on" ? "上架" : "下架"}</Badge>,
            <span key="o" className="app-actions">
              <Button variant="secondary" onClick={() => void toggle(prize)}>{prize.status === "on" ? "停用" : "启用"}</Button>
              <Button variant="danger" onClick={() => void remove(prize)}>删除</Button>
            </span>,
          ])}
        />
      </Card>
      <Card title="抽奖记录">
        <DataTable
          headers={["账号", "奖品", "类型", "消耗积分", "结果", "时间"]}
          rows={records.map((record) => [
            record.account_id.slice(-6), record.prize_name || "谢谢参与", record.prize_type, String(record.cost_integral),
            <Badge key="r" tone={record.result === "none" ? "default" : "green"}>{statusText(record.result)}</Badge>,
            record.created_at ? new Date(record.created_at).toLocaleString() : "-",
          ])}
        />
      </Card>
    </Page>
  );
}
