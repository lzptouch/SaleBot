import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Empty, LoadingError, Page, RecordTable, formatTime, type Data } from "@salebot/ui";
import { adminMallApi, type MallStats } from "../api";

export default function MallDashboardPage() {
  const [stats, setStats] = useState<MallStats | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setStats(await adminMallApi.stats());
    } catch (err) {
      setError(err instanceof Error ? err.message : "看板数据加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <Page
      title="商城交易看板"
      description="统计口径：成交额 = 已支付 + 已完成订单的应付金额合计。"
      actions={<Button variant="secondary" onClick={() => void load()}>刷新</Button>}
    >
      <LoadingError loading={loading} error={error} />
      {stats ? (
        <>
          <div className="metric-grid">
            <div className="metric">
              <span className="muted">订单总数</span>
              <strong>{stats.total_orders}</strong>
            </div>
            <div className="metric">
              <span className="muted">成交订单</span>
              <strong>{stats.paid_orders}</strong>
            </div>
            <div className="metric">
              <span className="muted">已完成</span>
              <strong>{stats.completed_orders}</strong>
            </div>
            <div className="metric">
              <span className="muted">成交额</span>
              <strong>¥{stats.revenue.toFixed(2)}</strong>
            </div>
            <div className="metric">
              <span className="muted">客单价</span>
              <strong>¥{stats.avg_order_amount.toFixed(2)}</strong>
            </div>
            <div className="metric">
              <span className="muted">商品 / 规格</span>
              <strong>
                {stats.product_count} / {stats.sku_count}
              </strong>
            </div>
          </div>

          {stats.funnel ? (
            <Card title="近 30 天转化漏斗与复购">
              <div className="mall-funnel">
                {(["created", "paid", "shipped", "completed"] as const).map((key) => (
                  <div key={key} className="mall-funnel-row">
                    <span className="muted">{{ created: "已下单", paid: "已支付", shipped: "已发货", completed: "已完成" }[key]}</span>
                    <div className="mall-review-dist-bar"><span style={{ width: `${stats.funnel?.created ? Math.round(((stats.funnel?.[key] ?? 0) / Math.max(stats.funnel.created, 1)) * 100) : 0}%` }} /></div>
                    <strong>{stats.funnel?.[key] ?? 0}</strong>
                  </div>
                ))}
              </div>
              <p className="muted">复购率（二次成交用户占比）：<strong>{((stats.repeat_rate ?? 0) * 100).toFixed(1)}%</strong></p>
            </Card>
          ) : null}

          {stats.top_products?.length || stats.slow_products?.length ? (
            <Card title="商品动销">
              <div className="app-list">
                {stats.top_products?.map((p) => (
                  <div className="app-list-item" key={p.id}><div className="app-list-main"><strong>{p.title}</strong></div><Badge tone="green">已售 {p.sales}</Badge></div>
                ))}
                {stats.slow_products?.map((p) => (
                  <div className="app-list-item" key={p.id}><div className="app-list-main"><strong>{p.title}</strong></div><Badge>滞销</Badge></div>
                ))}
              </div>
            </Card>
          ) : null}

          {stats.refund_reasons?.length ? (
            <Card title="退款原因分布">
              <div className="app-list">
                {stats.refund_reasons.map((r) => (
                  <div className="app-list-item" key={r.reason}><div className="app-list-main"><strong>{r.reason}</strong></div><Badge tone="red">{r.count}</Badge></div>
                ))}
              </div>
            </Card>
          ) : null}

          <Card title="分类分布">
            {stats.categories?.length ? (
              <RecordTable
                items={stats.categories as unknown as Data[]}
                columns={[
                  { key: "category", label: "类目" },
                  { key: "count", label: "商品数" },
                ]}
              />
            ) : (
              <Empty>暂无商品类目数据</Empty>
            )}
          </Card>

          <Card title="数据生成时间">
            <p className="muted">
              <Badge tone="blue">{formatTime(stats.generated_at)}</Badge>
            </p>
          </Card>
        </>
      ) : null}
    </Page>
  );
}
