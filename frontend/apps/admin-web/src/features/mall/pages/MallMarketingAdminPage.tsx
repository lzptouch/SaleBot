import { useCallback, useEffect, useState } from "react";
import { Button, Card, Field, Input, Page } from "@salebot/ui";
import { adminMallApi, type MallMarketingConfigAdmin } from "../api";

function splitIds(text: string): string[] {
  return text.split(/[,，\s]+/).map((x) => x.trim()).filter(Boolean);
}

export default function MallMarketingAdminPage() {
  const [config, setConfig] = useState<MallMarketingConfigAdmin | null>(null);
  const [coupons, setCoupons] = useState<{ register: string; inviter: string; invitee: string }>({ register: "", inviter: "", invitee: "" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const saved = await adminMallApi.marketingConfig();
      setConfig(saved);
      setCoupons({
        register: (saved.register.coupon_ids ?? []).join(","),
        inviter: (saved.invite.inviter_coupon_ids ?? []).join(","),
        invitee: (saved.invite.invitee_coupon_ids ?? []).join(","),
      });
    } catch (err) {
      setError(err instanceof Error ? err.message : "营销配置加载失败");
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function save() {
    if (!config) return;
    setError(""); setNotice("");
    try {
      const payload: Partial<MallMarketingConfigAdmin> = {
        ...config,
        register: { ...config.register, coupon_ids: splitIds(coupons.register) },
        invite: { ...config.invite, inviter_coupon_ids: splitIds(coupons.inviter), invitee_coupon_ids: splitIds(coupons.invitee) },
      };
      const saved = await adminMallApi.saveMarketingConfig(payload);
      setConfig(saved);
      setNotice("营销奖励配置已保存");
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }

  return (
    <Page title="营销奖励配置" description="配置注册/下单/邀请奖励与活动开关；奖励发放幂等且失败不阻断主链路。">
      {error ? <p className="app-error">{error}</p> : null}
      {notice ? <p className="app-success">{notice}</p> : null}
      {config ? (
        <>
          <Card title="活动开关">
            <div className="sb-grid-3">
              <Field label="营销总开关"><Input type="checkbox" checked={config.enabled} onChange={(e) => setConfig({ ...config, enabled: e.target.checked })} /></Field>
              <Field label="拼团活动"><Input type="checkbox" checked={config.team_enabled} onChange={(e) => setConfig({ ...config, team_enabled: e.target.checked })} /></Field>
              <Field label="砍价活动"><Input type="checkbox" checked={config.bargain_enabled} onChange={(e) => setConfig({ ...config, bargain_enabled: e.target.checked })} /></Field>
              <Field label="签到活动"><Input type="checkbox" checked={config.sign_enabled} onChange={(e) => setConfig({ ...config, sign_enabled: e.target.checked })} /></Field>
              <Field label="抽奖活动"><Input type="checkbox" checked={config.luckdraw_enabled} onChange={(e) => setConfig({ ...config, luckdraw_enabled: e.target.checked })} /></Field>
            </div>
          </Card>
          <Card title="注册奖励">
            <div className="sb-grid-3">
              <Field label="启用注册奖励"><Input type="checkbox" checked={config.register.enabled} onChange={(e) => setConfig({ ...config, register: { ...config.register, enabled: e.target.checked } })} /></Field>
              <Field label="注册赠送积分"><Input type="number" value={config.register.points} onChange={(e) => setConfig({ ...config, register: { ...config.register, points: Number(e.target.value) } })} /></Field>
              <Field label="注册赠送成长值"><Input type="number" value={config.register.growth} onChange={(e) => setConfig({ ...config, register: { ...config.register, growth: Number(e.target.value) } })} /></Field>
              <Field label="注册赠券 ID（逗号分隔）"><Input value={coupons.register} onChange={(e) => setCoupons({ ...coupons, register: e.target.value })} /></Field>
            </div>
          </Card>
          <Card title="下单奖励">
            <div className="sb-grid-3">
              <Field label="启用下单奖励"><Input type="checkbox" checked={config.order.enabled} onChange={(e) => setConfig({ ...config, order: { ...config.order, enabled: e.target.checked } })} /></Field>
              <Field label="固定积分"><Input type="number" value={config.order.points_fixed} onChange={(e) => setConfig({ ...config, order: { ...config.order, points_fixed: Number(e.target.value) } })} /></Field>
              <Field label="每元积分"><Input type="number" value={config.order.points_per_yuan} onChange={(e) => setConfig({ ...config, order: { ...config.order, points_per_yuan: Number(e.target.value) } })} /></Field>
              <Field label="固定成长值"><Input type="number" value={config.order.growth_fixed} onChange={(e) => setConfig({ ...config, order: { ...config.order, growth_fixed: Number(e.target.value) } })} /></Field>
              <Field label="每元成长值"><Input type="number" value={config.order.growth_per_yuan} onChange={(e) => setConfig({ ...config, order: { ...config.order, growth_per_yuan: Number(e.target.value) } })} /></Field>
            </div>
          </Card>
          <Card title="邀请奖励">
            <div className="sb-grid-3">
              <Field label="启用邀请奖励"><Input type="checkbox" checked={config.invite.enabled} onChange={(e) => setConfig({ ...config, invite: { ...config.invite, enabled: e.target.checked } })} /></Field>
              <Field label="邀请人积分"><Input type="number" value={config.invite.inviter_points} onChange={(e) => setConfig({ ...config, invite: { ...config.invite, inviter_points: Number(e.target.value) } })} /></Field>
              <Field label="被邀请人积分"><Input type="number" value={config.invite.invitee_points} onChange={(e) => setConfig({ ...config, invite: { ...config.invite, invitee_points: Number(e.target.value) } })} /></Field>
              <Field label="邀请人成长值"><Input type="number" value={config.invite.inviter_growth} onChange={(e) => setConfig({ ...config, invite: { ...config.invite, inviter_growth: Number(e.target.value) } })} /></Field>
              <Field label="被邀请人成长值"><Input type="number" value={config.invite.invitee_growth} onChange={(e) => setConfig({ ...config, invite: { ...config.invite, invitee_growth: Number(e.target.value) } })} /></Field>
              <Field label="邀请人赠券 ID"><Input value={coupons.inviter} onChange={(e) => setCoupons({ ...coupons, inviter: e.target.value })} /></Field>
              <Field label="被邀请人赠券 ID"><Input value={coupons.invitee} onChange={(e) => setCoupons({ ...coupons, invitee: e.target.value })} /></Field>
            </div>
          </Card>
          <div><Button onClick={() => void save()}>保存营销配置</Button></div>
        </>
      ) : null}
    </Page>
  );
}
