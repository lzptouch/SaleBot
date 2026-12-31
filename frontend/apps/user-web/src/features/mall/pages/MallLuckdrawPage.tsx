import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type MallLuckdrawConfig, type MallLuckdrawPrize, type MallLuckdrawRecord, type MallLuckdrawWinner } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const RESULT_LABEL: Record<string, string> = {
  won: "已中奖",
  pending_fulfillment: "待发货",
  none: "谢谢参与",
};

export default function MallLuckdrawPage() {
  const [prizes, setPrizes] = useState<MallLuckdrawPrize[]>([]);
  const [config, setConfig] = useState<MallLuckdrawConfig | null>(null);
  const [records, setRecords] = useState<MallLuckdrawRecord[]>([]);
  const [winners, setWinners] = useState<MallLuckdrawWinner[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [p, r, w] = await Promise.all([mallApi.luckdrawPrizes(), mallApi.luckdrawRecords(), mallApi.luckdrawWinners()]);
      setPrizes(p.items ?? []);
      setConfig(p.config ?? null);
      setRecords(r.items ?? []);
      setWinners(w.items ?? []);
    } catch (err) {
      setError(errorText(err, "抽奖信息加载失败"));
    } finally { setLoading(false); }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function draw() {
    setBusy(true); setError(""); setNotice("");
    try {
      const result = await mallApi.luckdrawDraw(`luckdraw-${Date.now()}`);
      const record = result.record;
      if (record.result === "none") setNotice("谢谢参与，下次再试试～");
      else if (record.prize_type === "integral") setNotice(`恭喜获得 ${record.prize_name}！`);
      else if (record.prize_type === "coupon") setNotice(`恭喜获得优惠券：${record.prize_name}，已放入「我的优惠券」`);
      else if (record.prize_type === "product") setNotice(`恭喜获得商品：${record.prize_name}，工作人员将尽快联系发货`);
      else setNotice(`恭喜获得 ${record.prize_name}`);
      await load();
    } catch (err) {
      setError(errorText(err, "抽奖失败"));
    } finally { setBusy(false); }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>积分抽奖</h1><p>消耗积分参与抽奖，奖品数量有限先到先得。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>
      {loading && !prizes.length && !records.length ? <Spinner /> : (
        <>
          <Card title="奖品池" actions={config ? <Badge tone="blue">每次消耗 {config.cost_integral} 积分</Badge> : null}>
            <div className="app-stack">
              {prizes.length ? (
                <div className="mall-grid-3">
                  {prizes.map((prize) => (
                    <div className="sb-card" key={prize.id}>
                      <strong>{prize.name}</strong>
                      <p className="app-small app-muted">
                        权重 {prize.weight} · {prize.stock === -1 ? "不限量" : `剩余 ${prize.stock}`}
                      </p>
                      <Badge tone={prize.available ? "green" : "default"}>{prize.available ? "可抽取" : prize.stock === 0 ? "已抽完" : "未上架"}</Badge>
                    </div>
                  ))}
                </div>
              ) : <Empty>暂未配置奖品</Empty>}
              <div>
                <Button disabled={busy || !config?.enabled || !prizes.some((p) => p.available)} onClick={() => void draw()}>
                  {busy ? "抽奖中..." : config?.enabled ? (config.cost_integral > 0 ? `消耗 ${config.cost_integral} 积分抽一次` : "免费抽一次") : "抽奖活动已关闭"}
                </Button>
                {config?.daily_limit ? <span className="app-small app-muted" style={{ marginLeft: 12 }}>每日限 {config.daily_limit} 次</span> : null}
              </div>
            </div>
          </Card>
          <Card title="我的抽奖记录">
            {records.length ? (
              <div className="app-list">
                {records.map((record) => (
                  <div className="app-list-item" key={record.id}>
                    <div className="app-list-main">
                      <strong>{record.prize_name || "谢谢参与"}</strong>
                      <p className="app-small app-muted">消耗 {record.cost_integral} 积分 · {formatTime(record.created_at)}</p>
                    </div>
                    <Badge tone={record.result === "none" ? "default" : "green"}>{RESULT_LABEL[record.result] ?? record.result}</Badge>
                  </div>
                ))}
              </div>
            ) : <Empty>还没有抽奖记录</Empty>}
          </Card>
          <Card title="最近中奖">
            {winners.length ? (
              <div className="app-list">
                {winners.map((winner) => (
                  <div className="app-list-item" key={winner.id}>
                    <div className="app-list-main">
                      <strong>{winner.account_hint} 抽中 {winner.prize_name}</strong>
                      <p className="app-small app-muted">{formatTime(winner.created_at)}</p>
                    </div>
                    <Badge tone="green">{RESULT_LABEL[winner.result] ?? winner.result}</Badge>
                  </div>
                ))}
              </div>
            ) : <Empty>暂无中奖记录</Empty>}
          </Card>
        </>
      )}
    </div>
  );
}
