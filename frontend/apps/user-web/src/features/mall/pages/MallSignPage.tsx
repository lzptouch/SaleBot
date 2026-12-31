import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type MallSignCalendar } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

export default function MallSignPage() {
  const [calendar, setCalendar] = useState<MallSignCalendar | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setCalendar(await mallApi.signCalendar());
    } catch (err) {
      setError(errorText(err, "签到信息加载失败"));
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function sign() {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await mallApi.signIn();
      if (result.already_signed) {
        setNotice("今日已签到");
      } else {
        setNotice(`签到成功：第 ${result.days} 天，获得 ${result.reward_integral} 积分、${result.reward_growth} 成长值`);
      }
      await load();
    } catch (err) {
      setError(errorText(err, "签到失败"));
    } finally { setBusy(false); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>每日签到</h1><p>连续签到奖励更丰厚，断签后重新从第 1 天开始。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !calendar ? <Spinner /> : calendar ? (
        <>
          <Card title="我的签到" actions={<Badge tone={calendar.signed_today ? "green" : "orange"}>{calendar.signed_today ? "今日已签" : "今日未签"}</Badge>}>
            <div className="app-stack">
              <p>
                连续签到 <strong>{calendar.continuous_days}</strong> 天 · 累计签到 <strong>{calendar.total_days}</strong> 天
                {" · "}今天是 {calendar.today}
              </p>
              <div>
                <Button disabled={calendar.signed_today || busy} onClick={() => void sign()}>
                  {busy ? "签到中..." : calendar.signed_today ? "今日已签到" : "立即签到"}
                </Button>
              </div>
            </div>
          </Card>
          <Card title="连续签到奖励">
            {calendar.rules.length ? (
              <div className="mall-grid-3">
                {calendar.rules.map((rule) => (
                  <div className="sb-card" key={rule.id}>
                    <strong>第 {rule.days} 天</strong>
                    <p className="app-small app-muted">
                      积分 +{rule.reward_integral} · 成长值 +{rule.reward_growth}
                      {rule.is_cycle ? " · 可循环" : ""}
                    </p>
                    {calendar.continuous_days >= rule.days && rule.is_cycle ? <Badge tone="green">已解锁</Badge> : null}
                  </div>
                ))}
              </div>
            ) : <Empty>暂未配置签到规则</Empty>}
          </Card>
          <Card title={`${calendar.month} 签到记录`}>
            {calendar.records.length ? (
              <div className="app-list">
                {calendar.records.map((record) => (
                  <div className="app-list-item" key={record.id}>
                    <div className="app-list-main">
                      <strong>{record.sign_date} · 连续第 {record.days} 天</strong>
                      <p className="app-small app-muted">
                        积分 +{record.reward_integral} · 成长值 +{record.reward_growth} · {formatTime(record.created_at)}
                      </p>
                    </div>
                  </div>
                ))}
              </div>
            ) : <Empty>本月还没有签到记录</Empty>}
          </Card>
        </>
      ) : null}
    </div>
  );
}
