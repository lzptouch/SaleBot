import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, DataTable, Field, Input, Page } from "@salebot/ui";
import { adminMallApi, type MallSignRecordAdmin, type MallSignRuleAdmin } from "../api";

const EMPTY_FORM = { days: "1", reward_integral: "10", reward_growth: "1", is_cycle: true, status: "on" };

export default function MallSignAdminPage() {
  const [rules, setRules] = useState<MallSignRuleAdmin[]>([]);
  const [records, setRecords] = useState<MallSignRecordAdmin[]>([]);
  const [form, setForm] = useState(EMPTY_FORM);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [r, rec] = await Promise.all([adminMallApi.signRules(), adminMallApi.signRecords({ page: 1 })]);
      setRules(r.items ?? []);
      setRecords(rec.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "签到数据加载失败");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function create() {
    setError(""); setNotice("");
    try {
      await adminMallApi.saveSignRule({
        days: Number(form.days), reward_integral: Number(form.reward_integral),
        reward_growth: Number(form.reward_growth), is_cycle: form.is_cycle, status: "on",
      });
      setNotice("签到规则已创建");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }

  async function toggle(rule: MallSignRuleAdmin) {
    setError(""); setNotice("");
    try {
      await adminMallApi.saveSignRule({ ...rule, status: rule.status === "on" ? "off" : "on" }, rule.id);
      setNotice(rule.status === "on" ? "规则已停用" : "规则已启用");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "操作失败"); }
  }

  async function remove(rule: MallSignRuleAdmin) {
    setError(""); setNotice("");
    try {
      await adminMallApi.deleteSignRule(rule.id);
      setNotice("规则已删除");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "删除失败"); }
  }

  return (
    <Page title="签到管理" description="按连续签到天数配置积分/成长值奖励，可循环发放。">
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      <Card title="新增签到规则">
        <div className="sb-grid-3">
          <Field label="连续天数"><Input type="number" value={form.days} onChange={(e) => setForm({ ...form, days: e.target.value })} /></Field>
          <Field label="奖励积分"><Input type="number" value={form.reward_integral} onChange={(e) => setForm({ ...form, reward_integral: e.target.value })} /></Field>
          <Field label="奖励成长值"><Input type="number" value={form.reward_growth} onChange={(e) => setForm({ ...form, reward_growth: e.target.value })} /></Field>
          <Field label="循环发放">
            <Input type="checkbox" checked={form.is_cycle} onChange={(e) => setForm({ ...form, is_cycle: e.target.checked })} />
          </Field>
        </div>
        <div style={{ marginTop: 12 }}><Button onClick={() => void create()}>保存规则</Button></div>
      </Card>
      <Card title="签到规则">
        <DataTable
          headers={["连续天数", "积分", "成长值", "循环", "状态", "操作"]}
          rows={rules.map((rule) => [
            `第 ${rule.days} 天`,
            `+${rule.reward_integral}`,
            `+${rule.reward_growth}`,
            rule.is_cycle ? "循环" : "不循环",
            <Badge key="s" tone={rule.status === "on" ? "green" : "default"}>{rule.status === "on" ? "生效" : "停用"}</Badge>,
            <span key="o" className="app-actions">
              <Button variant="secondary" onClick={() => void toggle(rule)}>{rule.status === "on" ? "停用" : "启用"}</Button>
              <Button variant="danger" onClick={() => void remove(rule)}>删除</Button>
            </span>,
          ])}
        />
      </Card>
      <Card title="最近签到记录">
        <DataTable
          headers={["账号", "签到日期", "连续天数", "奖励积分", "奖励成长值"]}
          rows={records.map((record) => [
            record.account_id.slice(-6), record.sign_date, `${record.days} 天`, `+${record.reward_integral}`, `+${record.reward_growth}`,
          ])}
        />
      </Card>
    </Page>
  );
}
