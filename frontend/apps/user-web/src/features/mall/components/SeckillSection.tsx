import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Field, Input, Spinner } from "@salebot/ui";
import { mallApi, type SeckillItem, type SeckillSession } from "../api";
import { ErrorMessage, SuccessMessage, errorText, type AnyRecord } from "../../../shared/message";

function formatCountdown(ms: number): string {
  if (ms <= 0) return "已结束";
  const total = Math.floor(ms / 1000);
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const seconds = total % 60;
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
}

export default function SeckillSection() {
  const navigate = useNavigate();
  const [sessions, setSessions] = useState<SeckillSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [, setTick] = useState(0);
  const [buyTarget, setBuyTarget] = useState<SeckillItem | null>(null);
  const [buyQuantity, setBuyQuantity] = useState(1);
  const [addresses, setAddresses] = useState<AnyRecord[]>([]);
  const [addressId, setAddressId] = useState("");
  const [buying, setBuying] = useState(false);

  const load = useCallback(async () => {
    try {
      const data = await mallApi.seckillSessions();
      setSessions((data.items ?? []).filter((s) => s.items?.length));
    } catch {
      /* 秒杀区是增强能力，接口失败时整块不渲染 */
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);
  useEffect(() => {
    if (!sessions.some((s) => s.live)) return;
    const timer = setInterval(() => setTick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [sessions]);

  async function openBuy(item: SeckillItem) {
    setBuyTarget(item);
    setBuyQuantity(1);
    setAddressId("");
    setAddresses([]);
    if (item.product?.delivery_type === "physical") {
      try {
        const res = await mallApi.addresses();
        const rows = res.items ?? [];
        setAddresses(rows);
        setAddressId((rows.find((a) => a.is_default) ?? rows[0])?.id ?? "");
      } catch { /* 提交时由后端校验 */ }
    }
  }

  async function confirmBuy() {
    if (!buyTarget || buying) return;
    if (buyTarget.product?.delivery_type === "physical" && !addressId) {
      setError("实物商品需要选择收货地址");
      return;
    }
    setBuying(true);
    setError("");
    try {
      const result = await mallApi.createSeckillOrder({
        item_id: buyTarget.id,
        quantity: buyQuantity,
        address_id: addressId || undefined,
        request_id: `seck_${crypto.randomUUID()}`,
      });
      setNotice(`秒杀订单 ${result.order.order_no} 已创建，请尽快完成支付`);
      setBuyTarget(null);
      navigate(`/mall/orders/${result.order.id}`);
    } catch (err) {
      setError(errorText(err, "抢购失败"));
      await load();
    } finally {
      setBuying(false);
    }
  }

  if (!loading && !sessions.length) return null;

  return (
    <>
      <Card
        title="限时秒杀"
        actions={<Badge tone="red">独立活动库存 · 抢完即止</Badge>}
      >
        <ErrorMessage>{error}</ErrorMessage>
        <SuccessMessage>{notice}</SuccessMessage>
        {loading ? <Spinner /> : (
          <div className="app-stack">
            {sessions.map((session) => {
              const remainMs = new Date(session.ends_at).getTime() - Date.now();
              const upcomingMs = new Date(session.starts_at).getTime() - Date.now();
              return (
                <div key={session.id} className="mall-seckill-session">
                  <div className="mall-seckill-head">
                    <strong>{session.title}</strong>
                    {session.live
                      ? <Badge tone="red">距结束 {formatCountdown(remainMs)}</Badge>
                      : <Badge>距开始 {formatCountdown(upcomingMs)}</Badge>}
                  </div>
                  <div className="mall-seckill-grid">
                    {session.items.map((item) => (
                      <div key={item.id} className="mall-seckill-item">
                        {item.product?.image_url ? <img src={item.product.image_url} alt={item.product.title} /> : <div className="mall-thumb-placeholder">秒</div>}
                        <div className="app-list-main">
                          <strong>{item.product?.title ?? "秒杀商品"}</strong>
                          <p>
                            <span className="mall-seckill-price">¥{item.seckill_price.toFixed(2)}</span>
                            {item.sku ? <span className="app-muted"> 原价 ¥{item.sku.price.toFixed(2)}</span> : null}
                          </p>
                          <p className="app-small app-muted">
                            已抢 {item.sold} · 剩余 {item.activity_stock}
                            {item.sku?.spec_text ? ` · ${item.sku.spec_text}` : ""}
                          </p>
                        </div>
                        <Button
                          type="button"
                          variant={session.live && item.activity_stock > 0 ? undefined : "secondary"}
                          disabled={!session.live || item.activity_stock <= 0}
                          onClick={() => openBuy(item)}
                        >
                          {item.activity_stock <= 0 ? "已抢完" : session.live ? "立即抢购" : "未开始"}
                        </Button>
                      </div>
                    ))}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </Card>

      {buyTarget ? (
        <div className="modal-backdrop" onClick={() => !buying && setBuyTarget(null)}>
          <div className="modal-card" onClick={(event) => event.stopPropagation()}>
            <h3>确认秒杀订单</h3>
            <p><strong>{buyTarget.product?.title}</strong>{buyTarget.sku?.spec_text ? ` · ${buyTarget.sku.spec_text}` : ""}</p>
            <p className="app-muted">秒杀价 ¥{buyTarget.seckill_price.toFixed(2)} · 剩余 {buyTarget.activity_stock} 件</p>
            <Field label="数量">
              <Input type="number" min={1} max={Math.min(99, buyTarget.activity_stock)} value={buyQuantity} onChange={(e) => setBuyQuantity(Math.max(1, Math.min(buyTarget.activity_stock, Number(e.target.value) || 1)))} />
            </Field>
            {buyTarget.product?.delivery_type === "physical" ? (
              <Field label="收货地址">
                {addresses.length ? (
                  <select className="sb-input" value={addressId} onChange={(e) => setAddressId(e.target.value)}>
                    {addresses.map((addr) => (
                      <option key={addr.id} value={addr.id}>{addr.receiver_name} · {addr.receiver_phone} · {addr.region}{addr.detail}</option>
                    ))}
                  </select>
                ) : (
                  <p className="app-muted">还没有收货地址，请先到商城结算页添加地址后再抢购。</p>
                )}
              </Field>
            ) : null}
            <div className="app-actions">
              <Button type="button" variant="secondary" onClick={() => setBuyTarget(null)}>取消</Button>
              <Button type="button" disabled={buying || buyTarget.product?.delivery_type === "physical" && !addressId} onClick={() => void confirmBuy()}>{buying ? "抢购中…" : "确认抢购"}</Button>
            </div>
          </div>
        </div>
      ) : null}
    </>
  );
}
