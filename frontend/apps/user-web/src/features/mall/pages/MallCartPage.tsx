import { useCallback, useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import type { MallCart } from "@salebot/types";
import { mallApi } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText } from "../../../shared/message";

export default function MallCartPage() {
  const navigate = useNavigate();
  const [cart, setCart] = useState<MallCart | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      setCart(await mallApi.cart());
    } catch (err) {
      setError(errorText(err, "购物车加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  async function mutate(action: () => Promise<unknown>, successText?: string) {
    setError("");
    setNotice("");
    try {
      await action();
      if (successText) setNotice(successText);
      await load();
    } catch (err) {
      setError(errorText(err, "操作失败"));
    }
  }

  function checkout() {
    const selected = (cart?.items ?? []).filter((i) => i.selected && i.valid !== false);
    if (!selected.length) {
      setError("请先勾选要结算的有效商品");
      return;
    }
    navigate("/mall/checkout");
  }

  if (loading) return <Spinner label="正在加载购物车…" />;

  const items = cart?.items ?? [];
  const validItems = items.filter((i) => i.valid !== false);
  const invalidItems = items.filter((i) => i.valid === false);
  const allSelected = validItems.length > 0 && validItems.every((i) => i.selected);

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>购物车</h1><p>勾选商品后可一键结算，下单即锁定库存。</p></div>
        <Badge tone="blue">{items.length} 件商品</Badge>
      </div>

      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      {items.length ? (
        <>
          <Card
            title="商品清单"
            actions={
              <div className="app-actions">
                <label className="app-small">
                  <input type="checkbox" checked={allSelected} onChange={(e) => void mutate(() => mallApi.selectAllCart(e.target.checked))} /> 全选
                </label>
                {invalidItems.length ? (
                  <Button variant="secondary" onClick={() => void mutate(() => mallApi.clearInvalidCart(), "已清空失效商品")}>清空失效（{invalidItems.length}）</Button>
                ) : null}
              </div>
            }
          >
            <div className="app-list">
              {items.map((item) => {
                const invalid = item.valid === false;
                return (
                  <div className={`app-list-item ${invalid ? "mall-item-invalid" : ""}`} key={item.id}>
                    {item.image_url ? <img className="mall-row-thumb" src={item.image_url} alt={item.title} /> : <div className="mall-row-thumb mall-thumb-placeholder" />}
                    <div className="app-list-main">
                      <div className="conversation-item-top">
                        <strong>{item.title || "商品"}</strong>
                        {invalid ? <Badge tone="red">已失效（下架或库存不足）</Badge> : <Badge tone="green">库存 {item.stock}</Badge>}
                      </div>
                      <p>{item.spec_text ? `${item.spec_text} · ` : ""}¥{item.price.toFixed(2)} × {item.quantity} = ¥{item.subtotal.toFixed(2)}</p>
                    </div>
                    <div className="app-actions">
                      <label className="app-small">
                        <input type="checkbox" checked={item.selected} onChange={(e) => void mutate(() => mallApi.updateCart(item.id, { selected: e.target.checked }))} /> 选中
                      </label>
                      <Button variant="secondary" disabled={item.quantity <= 1} onClick={() => void mutate(() => mallApi.updateCart(item.id, { quantity: item.quantity - 1 }))}>−</Button>
                      <span>{item.quantity}</span>
                      <Button variant="secondary" onClick={() => void mutate(() => mallApi.updateCart(item.id, { quantity: item.quantity + 1 }))}>＋</Button>
                      <Button variant="danger" onClick={() => void mutate(() => mallApi.removeCart(item.id), "已移除该商品")}>移除</Button>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>

          <Card title="结算">
            <div className="app-actions" style={{ justifyContent: "space-between" }}>
              <span>已选 {cart?.selected_count ?? 0} 件有效商品，合计 <strong className="app-price-sm">¥{(cart?.selected_amount ?? 0).toFixed(2)}</strong></span>
              <Button type="button" onClick={checkout}>去结算</Button>
            </div>
          </Card>
        </>
      ) : (
        <>
          <Empty>购物车还是空的，去商城逛逛吧</Empty>
          <div><Button type="button" onClick={() => navigate("/mall")}>去商城</Button></div>
        </>
      )}
    </div>
  );
}
