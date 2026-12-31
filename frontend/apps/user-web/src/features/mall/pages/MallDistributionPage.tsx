import { useCallback, useEffect, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, Empty, Field, Input, Spinner } from "@salebot/ui";
import {
  mallApi,
  type MallDistributionCommission,
  type MallDistributionLevel,
  type MallDistributionMonthBill,
  type MallDistributionOverview,
  type MallDistributionTeamItem,
} from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const TABS = [
  { key: "overview", label: "分销中心" },
  { key: "team", label: "我的团队" },
  { key: "orders", label: "分销订单/佣金" },
  { key: "bills", label: "月账单" },
  { key: "poster", label: "推广邀请" },
];

const COMMISSION_LABEL: Record<string, string> = {
  pending: "待结算",
  settled: "已结算",
  invalid: "已失效",
};

export default function MallDistributionPage() {
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const inviteFromLink = searchParams.get("invite") ?? "";
  const [tab, setTab] = useState("overview");
  const [overview, setOverview] = useState<MallDistributionOverview | null>(null);
  const [team, setTeam] = useState<MallDistributionTeamItem[]>([]);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [commissions, setCommissions] = useState<MallDistributionCommission[]>([]);
  const [bills, setBills] = useState<MallDistributionMonthBill[]>([]);
  const [billDetail, setBillDetail] = useState<{ month: string; items: MallDistributionCommission[] } | null>(null);
  const [levels, setLevels] = useState<MallDistributionLevel[]>([]);
  const [poster, setPoster] = useState<{ invite_code: string; invite_link: string; share_text: string } | null>(null);
  const [status, setStatus] = useState<{ member: MallDistributionOverview["member"]; latest_application: { id: string; status: string; reviewer_note: string } | null } | null>(null);
  const [bindCode, setBindCode] = useState(inviteFromLink);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [ov, st, tm, cm, bl, lv, po] = await Promise.all([
        mallApi.distributionOverview(),
        mallApi.distributionStatus(),
        mallApi.distributionTeam(),
        mallApi.distributionCommissions(),
        mallApi.distributionMonthBill(),
        mallApi.distributionLevels(),
        mallApi.distributionPoster(),
      ]);
      setOverview(ov);
      setStatus({ member: st.member, latest_application: st.latest_application });
      setTeam(tm.items ?? []);
      setCounts(tm.counts ?? {});
      setCommissions(cm.items ?? []);
      setBills(bl.items ?? []);
      setLevels(lv.items ?? []);
      setPoster(po);
    } catch (err) {
      setError(errorText(err, "分销中心加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  const member = overview?.member ?? status?.member ?? null;
  const approved = Boolean(member?.is_distribution);
  const pendingApply = status?.latest_application?.status === "pending";

  async function apply() {
    setBusy("apply"); setError(""); setNotice("");
    try {
      const result = await mallApi.applyDistribution("申请成为分销员");
      setNotice((result as { status?: string }).status === "approved" ? "已开通分销资格" : "申请已提交，请等待审核");
      await load();
    } catch (err) {
      setError(errorText(err, "申请失败"));
    } finally { setBusy(""); }
  }

  async function bind() {
    if (!bindCode.trim()) { setError("请输入邀请码"); return; }
    setBusy("bind"); setError(""); setNotice("");
    try {
      await mallApi.bindDistribution({ invite_code: bindCode.trim() });
      setNotice("邀请关系绑定成功");
      await load();
    } catch (err) {
      setError(errorText(err, "绑定失败"));
    } finally { setBusy(""); }
  }

  async function openBill(month: string) {
    setError("");
    try {
      const detail = await mallApi.distributionMonthBillDetail(month);
      setBillDetail({ month, items: detail.items ?? [] });
    } catch (err) {
      setError(errorText(err, "账单明细加载失败"));
    }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>分销中心</h1><p>邀请好友注册下单，佣金结算后进入余额，可申请提现。</p></div>
        <Button variant="secondary" onClick={() => navigate("/mall/withdraw")}>去提现</Button>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !overview ? <Spinner /> : overview ? (
        <>
          {!overview.enabled && (
            <Card title="提示">
              <p className="app-muted">
                {approved
                  ? "分销功能当前暂停新申请与新佣金，已开通成员的历史资格、团队与佣金数据仍可查看。"
                  : "分销功能暂未开启，请联系管理员在后台开启分销开关。"}
              </p>
            </Card>
          )}
          <div className="sb-tabs">
            {TABS.map((item) => (
              <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>
                {item.label}
              </button>
            ))}
          </div>

          {tab === "overview" && (
            <>
              <Card title="我的分销资格" actions={<Badge tone={approved ? "green" : member?.is_frozen ? "red" : "orange"}>{approved ? (member?.is_frozen ? "已冻结" : "已开通") : pendingApply ? "待审核" : "未开通"}</Badge>}>
                <div className="app-stack">
                  {!approved && (
                    <>
                      <p className="app-muted">
                        {pendingApply ? "您的分销申请正在审核中，请耐心等待。" : "开通后可通过邀请好友下单获得佣金，佣金按规则结算后可提现。"}
                      </p>
                      {!pendingApply && (
                        <div><Button disabled={busy === "apply" || !overview.enabled} onClick={() => void apply()}>{busy === "apply" ? "提交中..." : "申请分销资格"}</Button></div>
                      )}
                      {status?.latest_application?.status === "rejected" && status.latest_application.reviewer_note && (
                        <p className="app-small app-error">驳回原因：{status.latest_application.reviewer_note}</p>
                      )}
                    </>
                  )}
                  {approved && (
                    <p>
                      当前等级：<strong>{overview.level?.name ?? "未定级"}</strong>
                      {" · "}佣金比例 <strong>{(overview.level?.ratio ?? 0) * 100}%</strong>
                      {" · "}邀请码 <strong>{overview.invite_code}</strong>
                    </p>
                  )}
                  {member?.parent_account_id ? (
                    <p className="app-small app-muted">我的上级：{member.parent_account_id.slice(-6)}</p>
                  ) : (
                    <div className="app-actions" style={{ alignItems: "flex-end" }}>
                      <Field label="填写邀请码绑定上级"><Input value={bindCode} onChange={(e) => setBindCode(e.target.value)} placeholder="请输入邀请码" /></Field>
                      <Button disabled={busy === "bind" || !bindCode.trim()} onClick={() => void bind()}>{busy === "bind" ? "绑定中..." : "绑定邀请关系"}</Button>
                    </div>
                  )}
                </div>
              </Card>

              <Card title="收益概览">
                <div className="mall-grid-3">
                  <div className="sb-card"><strong>¥{overview.commission.settled.toFixed(2)}</strong><p className="app-small app-muted">已结算佣金</p></div>
                  <div className="sb-card"><strong>¥{overview.commission.pending.toFixed(2)}</strong><p className="app-small app-muted">待结算佣金</p></div>
                  <div className="sb-card"><strong>¥{overview.wallet.available.toFixed(2)}</strong><p className="app-small app-muted">可提现余额</p></div>
                  <div className="sb-card"><strong>{overview.fans.total}</strong><p className="app-small app-muted">团队人数（一级 {overview.fans.depth_1} / 二级 {overview.fans.depth_2} / 三级 {overview.fans.depth_3}）</p></div>
                  <div className="sb-card"><strong>{overview.order_count}</strong><p className="app-small app-muted">分销订单数</p></div>
                  <div className="sb-card"><strong>{overview.invite_count}</strong><p className="app-small app-muted">直接邀请人数</p></div>
                </div>
              </Card>

              <Card title="当前等级与升级条件">
                {levels.length ? (
                  <div className="app-list">
                    {levels.map((level) => (
                      <div className="app-list-item" key={level.id}>
                        <div className="app-list-main">
                          <strong>L{level.level} · {level.name} <Badge tone={overview.level?.id === level.id ? "green" : "default"}>{overview.level?.id === level.id ? "当前" : level.status === "on" ? "可升级" : "停用"}</Badge></strong>
                          <p className="app-small app-muted">
                            佣金比例 {(level.ratio * 100).toFixed(1)}% · 升级条件：
                            {level.condition_type === "none" ? "无" : level.condition_type === "order_count" ? `分销订单数 ≥ ${level.condition_value}` : level.condition_type === "invite_count" ? `邀请人数 ≥ ${level.condition_value}` : `累计佣金 ≥ ¥${level.condition_value}`}
                          </p>
                        </div>
                      </div>
                    ))}
                  </div>
                ) : <Empty>暂未配置分销等级</Empty>}
              </Card>
            </>
          )}

          {tab === "team" && (
            <Card title="我的团队">
              <p className="app-small app-muted">一级 {counts["1"] ?? 0} 人 · 二级 {counts["2"] ?? 0} 人 · 三级 {counts["3"] ?? 0} 人</p>
              {team.length ? (
                <div className="app-list">
                  {team.map((item) => (
                    <div className="app-list-item" key={`${item.account_id}-${item.depth}`}>
                      <div className="app-list-main">
                        <strong>{item.display_name || item.username || item.account_id.slice(-6)}</strong>
                        <p className="app-small app-muted">第 {item.depth} 级 · 绑定时间 {formatTime(item.bound_at)}</p>
                      </div>
                      <Badge tone={item.depth === 1 ? "blue" : "default"}>{item.depth} 级粉丝</Badge>
                    </div>
                  ))}
                </div>
              ) : <Empty>暂无团队成员</Empty>}
            </Card>
          )}

          {tab === "orders" && (
            <Card title="分销订单与佣金明细">
              {commissions.length ? (
                <div className="app-list">
                  {commissions.map((item) => (
                    <div className="app-list-item" key={item.id}>
                      <div className="app-list-main">
                        <strong>{item.item?.title ?? "订单"} · 佣金 ¥{item.commission_amount.toFixed(2)}</strong>
                        <p className="app-small app-muted">
                          订单 {item.order?.order_no ?? item.order_id} · 第 {item.level} 级 · 基数 ¥{item.base_amount.toFixed(2)} · 比例 {(item.ratio * 100).toFixed(1)}%
                          {item.settle_at ? ` · 结算 ${formatTime(item.settle_at)}` : ""}
                        </p>
                        {item.invalid_reason && <p className="app-small app-error">{item.invalid_reason}</p>}
                      </div>
                      <Badge tone={item.status === "settled" ? "green" : item.status === "pending" ? "orange" : "default"}>{COMMISSION_LABEL[item.status] ?? item.status}</Badge>
                    </div>
                  ))}
                </div>
              ) : <Empty>暂无佣金记录</Empty>}
            </Card>
          )}

          {tab === "bills" && (
            <>
              <Card title="月账单">
                {bills.length ? (
                  <div className="app-list">
                    {bills.map((bill) => (
                      <div className="app-list-item" key={bill.month}>
                        <div className="app-list-main">
                          <strong>{bill.month}</strong>
                          <p className="app-small app-muted">
                            订单 {bill.order_count} 笔 · 佣金合计 ¥{bill.commission_total.toFixed(2)}（已结算 ¥{bill.settled_total.toFixed(2)} · 待结算 ¥{bill.pending_total.toFixed(2)} · 失效 ¥{bill.invalid_total.toFixed(2)}）
                          </p>
                        </div>
                        <Button variant="secondary" onClick={() => void openBill(bill.month)}>查看明细</Button>
                      </div>
                    ))}
                  </div>
                ) : <Empty>暂无月账单</Empty>}
              </Card>
              {billDetail && (
                <Card title={`${billDetail.month} 账单明细`}>
                  {billDetail.items.length ? (
                    <div className="app-list">
                      {billDetail.items.map((item) => (
                        <div className="app-list-item" key={item.id}>
                          <div className="app-list-main">
                            <strong>{item.item?.title ?? "订单"} · ¥{item.commission_amount.toFixed(2)}</strong>
                            <p className="app-small app-muted">订单 {item.order?.order_no ?? item.order_id} · 第 {item.level} 级 · {formatTime(item.created_at)}</p>
                          </div>
                          <Badge tone={item.status === "settled" ? "green" : item.status === "pending" ? "orange" : "default"}>{COMMISSION_LABEL[item.status] ?? item.status}</Badge>
                        </div>
                      ))}
                    </div>
                  ) : <Empty>该月无记录</Empty>}
                </Card>
              )}
            </>
          )}

          {tab === "poster" && (
            <Card title="推广邀请">
              {poster ? (
                <div className="app-stack">
                  <p>邀请码：<strong>{poster.invite_code}</strong></p>
                  <p className="app-small app-muted">邀请链接（好友打开后自动带入邀请码）：{poster.invite_link}</p>
                  <p className="app-small">{poster.share_text}</p>
                  <div className="app-actions">
                    <Button variant="secondary" onClick={() => { void navigator.clipboard?.writeText(poster.share_text); setNotice("邀请文案已复制"); }}>复制邀请文案</Button>
                    <Button variant="secondary" onClick={() => navigate(poster.invite_link || "/mall/distribution")}>查看邀请落地页</Button>
                  </div>
                  <p className="app-small app-muted">好友在使用邀请链接或填写邀请码绑定后，成为您的一级粉丝；其下级关系按分销层级自动计入团队。</p>
                </div>
              ) : <Empty>暂无邀请信息</Empty>}
            </Card>
          )}
        </>
      ) : null}
    </div>
  );
}
