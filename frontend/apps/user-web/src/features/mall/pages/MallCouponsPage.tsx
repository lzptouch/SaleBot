import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import type { MallCoupon, MallUserCoupon } from "@salebot/types";
import { mallApi } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText, formatTime } from "../../../shared/message";

const MINE_TABS = [
  { value: "unused", label: "待使用" },
  { value: "used", label: "已使用" },
  { value: "expired", label: "已过期" },
];

export default function MallCouponsPage() {
  const [available, setAvailable] = useState<MallCoupon[]>([]);
  const [mine, setMine] = useState<MallUserCoupon[]>([]);
  const [tab, setTab] = useState("unused");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const [a, m] = await Promise.all([mallApi.coupons(), mallApi.myCoupons(tab)]);
      setAvailable(a.items ?? []);
      setMine(m.items ?? []);
    } catch (err) {
      setError(errorText(err, "优惠券加载失败"));
    } finally {
      setLoading(false);
    }
  }, [tab]);

  useEffect(() => { void load(); }, [load]);

  async function claim(id: string) {
    setError("");
    setNotice("");
    try {
      await mallApi.claimCoupon(id);
      setNotice("领券成功，已放入「我的优惠券」");
      await load();
    } catch (err) {
      setError(errorText(err, "领券失败"));
    }
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>领券中心</h1><p>领取优惠券，结算时自动抵扣，享受更多实惠。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      <Card title="可领取优惠券">
        {loading && !available.length ? <Spinner /> : available.length ? (
          <div className="mall-grid-3">
            {available.map((coupon) => (
              <div key={coupon.id} className="mall-coupon-card">
                <div className="mall-coupon-value">
                  {coupon.type === "cash" ? (
                    <><small>¥</small>{coupon.discount_amount.toFixed(0)}</>
                  ) : (
                    <>{(coupon.discount_rate * 10).toFixed(1)}<small>折</small></>
                  )}
                </div>
                <div className="app-list-main">
                  <strong>{coupon.title}</strong>
                  <p className="app-small app-muted">
                    {coupon.threshold_amount > 0 ? `满 ¥${coupon.threshold_amount.toFixed(2)} 可用` : "无门槛"}
                    {coupon.scope_type === "all" ? " · 全场通用" : coupon.scope_type === "product" ? " · 指定商品" : " · 指定类目"}
                  </p>
                  <p className="app-small app-muted">
                    {coupon.valid_type === "relative" ? `领后 ${coupon.valid_days} 天内有效` : `有效期至 ${formatTime(coupon.ends_at ?? undefined)}`}
                    {coupon.total_quantity > 0 ? ` · 剩余 ${Math.max(0, coupon.total_quantity - coupon.claimed_quantity)} 张` : ""}
                  </p>
                </div>
                <Button disabled={!coupon.can_claim} onClick={() => void claim(coupon.id)}>
                  {coupon.sold_out ? "已抢完" : coupon.can_claim ? "立即领取" : "已达限领"}
                </Button>
              </div>
            ))}
          </div>
        ) : <Empty>暂无可领取优惠券</Empty>}
      </Card>

      <Card title="我的优惠券" actions={<Badge tone="blue">{mine.length} 张</Badge>}>
        <div className="app-actions" style={{ marginBottom: 12 }}>
          {MINE_TABS.map((t) => (
            <Button key={t.value} variant={tab === t.value ? "primary" : "secondary"} onClick={() => setTab(t.value)}>{t.label}</Button>
          ))}
        </div>
        {mine.length ? (
          <div className="app-list">
            {mine.map((item) => (
              <div className="app-list-item" key={item.id}>
                <div className="app-list-main">
                  <strong>{item.coupon?.title ?? "优惠券"}</strong>
                  <p>
                    {item.coupon?.type === "cash"
                      ? `满 ¥${item.coupon.threshold_amount.toFixed(2)} 减 ¥${item.coupon.discount_amount.toFixed(2)}`
                      : `${((item.coupon?.discount_rate ?? 1) * 10).toFixed(1)} 折`}
                    {" · "}有效期至 {formatTime(item.expire_at ?? undefined)}
                  </p>
                </div>
                <Badge tone={item.status === "unused" ? "green" : "default"}>
                  {item.status === "unused" ? "可使用" : item.status === "locked" ? "订单锁定中" : item.status === "used" ? "已使用" : "已过期"}
                </Badge>
              </div>
            ))}
          </div>
        ) : <Empty>该状态下暂无优惠券</Empty>}
      </Card>
    </div>
  );
}
