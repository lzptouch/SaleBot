import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, Empty, Field, Input, Modal, Spinner, Textarea } from "@salebot/ui";
import type { CheckoutPreview, MallAddress, MallBalance } from "@salebot/types";
import { mallApi } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, SuccessMessage, errorText } from "../../../shared/message";
import { BUY_NOW_KEY } from "../../../shared/localData";

const PAY_METHODS = [
  { value: "mock", label: "模拟支付（演示用，立即到账）" },
  { value: "balance", label: "余额支付" },
  { value: "cod", label: "货到付款" },
];

type CheckoutItem = { sku_id: string; product_id: string; title: string; spec_text: string; image_url: string; price: number; quantity: number };

export default function MallCheckoutPage() {
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const buyNow = params.get("buy_now") === "1";

  const [items, setItems] = useState<CheckoutItem[]>([]);
  const [addresses, setAddresses] = useState<MallAddress[]>([]);
  const [addressId, setAddressId] = useState("");
  const [deliveryType, setDeliveryType] = useState("express");
  const [shopId, setShopId] = useState("");
  const [shops, setShops] = useState<Array<{ id: string; name: string; address: string; phone: string; business_hours: string }>>([]);
  const [selffetchEnabled, setSelffetchEnabled] = useState(false);
  const [showAddressModal, setShowAddressModal] = useState(false);
  const [addressForm, setAddressForm] = useState({ receiver_name: "", receiver_phone: "", region: "", detail: "", is_default: true });
  const [userCouponId, setUserCouponId] = useState("");
  const [usePoints, setUsePoints] = useState(false);
  const [pointsBalance, setPointsBalance] = useState(0);
  const [preview, setPreview] = useState<(CheckoutPreview & { points_use: number; points_discount: number; points_balance: number }) | null>(null);
  const [remark, setRemark] = useState("");
  const [method, setMethod] = useState("mock");
  const [balance, setBalance] = useState<MallBalance | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [recharging, setRecharging] = useState(false);
  const requestIdRef = useRef(crypto.randomUUID());

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      let checkoutItems: CheckoutItem[] = [];
      if (buyNow) {
        const raw = sessionStorage.getItem(BUY_NOW_KEY);
        const parsed = raw ? JSON.parse(raw) as { sku_id: string; product_id?: string; quantity: number } : null;
        if (parsed?.sku_id) {
          const [prod, addrRes, bal] = await Promise.all([
            parsed.product_id
              ? mallApi.product(parsed.product_id)
              : mallApi.products({ page_size: 50 }).then((prods) => {
                  for (const p of prods.items ?? []) {
                    if (p.skus?.some((s) => s.id === parsed.sku_id)) return p;
                  }
                  return null;
                }),
            mallApi.addresses(),
            mallApi.balance(),
          ]);
          const sku = prod?.skus?.find((s) => s.id === parsed.sku_id);
          if (!prod || !sku) throw new Error("未找到立即购买的商品规格");
          checkoutItems = [{ sku_id: sku.id, product_id: prod.id, title: prod.title, spec_text: sku.spec_text, image_url: sku.image_url || prod.image_url || "", price: sku.price, quantity: parsed.quantity }];
          setAddresses(addrRes.items ?? []);
          setAddressId((addrRes.items ?? []).find((a) => a.is_default)?.id ?? addrRes.items?.[0]?.id ?? "");
          setBalance(bal);
        }
      } else {
        const [cart, addrRes, bal] = await Promise.all([mallApi.cart(), mallApi.addresses(), mallApi.balance()]);
        checkoutItems = (cart.items ?? []).filter((i) => i.selected && i.valid !== false).map((i) => ({
          sku_id: i.sku_id, product_id: i.product_id, title: i.title, spec_text: i.spec_text, image_url: i.image_url, price: i.price, quantity: i.quantity,
        }));
        setAddresses(addrRes.items ?? []);
        setAddressId((addrRes.items ?? []).find((a) => a.is_default)?.id ?? addrRes.items?.[0]?.id ?? "");
        setBalance(bal);
      }
      setItems(checkoutItems);
    } catch (err) {
      setError(errorText(err, "结算信息加载失败"));
    } finally {
      setLoading(false);
    }
  }, [buyNow]);

  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    mallApi.points().then((data) => setPointsBalance(data.balance ?? 0)).catch(() => {});
    mallApi.selffetchShops().then((data) => {
      setSelffetchEnabled(Boolean(data.enabled));
      setShops(data.items ?? []);
      setShopId((prev) => prev || data.items?.[0]?.id || "");
    }).catch(() => {});
  }, []);

  useEffect(() => {
    if (!items.length) return;
    let cancelled = false;
    mallApi.previewCheckout(items.map((i) => ({ sku_id: i.sku_id, quantity: i.quantity })), userCouponId, usePoints ? pointsBalance : 0, {
      address_id: addressId || undefined,
      delivery_type: deliveryType,
      selffetch_shop_id: deliveryType === "selffetch" ? shopId : undefined,
    })
      .then((data) => { if (!cancelled) setPreview(data); })
      .catch((err) => { if (!cancelled) { setPreview(null); setError(errorText(err, "优惠试算失败")); } });
    return () => { cancelled = true; };
  }, [items, userCouponId, usePoints, pointsBalance, addressId, deliveryType, shopId]);

  async function recharge() {
    setRecharging(true);
    try {
      const res = await mallApi.recharge(100);
      setBalance(res.balance);
      setNotice("演示充值成功：余额 +¥100.00");
    } catch (err) {
      setError(errorText(err, "充值失败"));
    } finally {
      setRecharging(false);
    }
  }

  async function saveAddress() {
    try {
      const created = await mallApi.createAddress(addressForm);
      setAddresses((rows) => [created, ...rows.map((r) => created.is_default ? { ...r, is_default: false } : r)]);
      setAddressId(created.id);
      setShowAddressModal(false);
      setAddressForm({ receiver_name: "", receiver_phone: "", region: "", detail: "", is_default: true });
    } catch (err) {
      setError(errorText(err, "保存地址失败"));
    }
  }

  async function submit() {
    setError("");
    setNotice("");
    if (!items.length) {
      setError("没有可结算的商品");
      return;
    }
    setSubmitting(true);
    try {
      const created = await mallApi.createOrder({
        items: items.map((i) => ({ sku_id: i.sku_id, quantity: i.quantity })),
        request_id: requestIdRef.current,
        address_id: addressId || undefined,
        user_coupon_id: userCouponId || undefined,
        points_to_use: usePoints ? pointsBalance : undefined,
        remark,
        delivery_type: needsAddress || deliveryType === "selffetch" ? deliveryType : "virtual",
        selffetch_shop_id: deliveryType === "selffetch" ? shopId : undefined,
      });
      const orderId = created.order?.id;
      if (!orderId) {
        setError("下单失败，请重试");
        return;
      }
      sessionStorage.removeItem(BUY_NOW_KEY);
      const paid = await mallApi.payOrder(orderId, method);
      setNotice("下单并支付成功");
      navigate(`/mall/orders/${paid.order?.id ?? orderId}`);
    } catch (err) {
      setError(errorText(err, "结算失败"));
    } finally {
      setSubmitting(false);
    }
  }

  if (loading) return <Spinner label="正在加载结算信息…" />;

  const payAmount = preview?.pay_amount ?? items.reduce((sum, i) => sum + i.price * i.quantity, 0);
  const needsPhysical = preview?.items.some((i) => i.delivery_type === "physical") ?? true;
  const needsAddress = needsPhysical && deliveryType !== "selffetch";
  const selectedShop = shops.find((shop) => shop.id === shopId);

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>订单结算</h1><p>确认商品、收货地址与优惠券，提交后统一完成支付。</p></div>
        <Badge tone="blue">实付 ¥{payAmount.toFixed(2)}</Badge>
      </div>

      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      {items.length ? (
        <>
          <Card title="商品清单">
            <div className="app-list">
              {items.map((item) => (
                <div className="app-list-item" key={item.sku_id}>
                  {item.image_url ? <img className="mall-row-thumb" src={item.image_url} alt={item.title} /> : <div className="mall-row-thumb mall-thumb-placeholder" />}
                  <div className="app-list-main">
                    <strong>{item.title || "商品"}</strong>
                    <p>{item.spec_text ? `${item.spec_text} · ` : ""}¥{item.price.toFixed(2)} × {item.quantity}</p>
                  </div>
                  <strong>¥{(item.price * item.quantity).toFixed(2)}</strong>
                </div>
              ))}
            </div>
          </Card>

          <Card title="配送方式">
            {needsPhysical ? (
              <div className="app-actions" style={{ flexWrap: "wrap" }}>
                <Button type="button" variant={deliveryType === "express" ? "primary" : "secondary"} onClick={() => setDeliveryType("express")}>快递配送</Button>
                {selffetchEnabled ? <Button type="button" variant={deliveryType === "selffetch" ? "primary" : "secondary"} onClick={() => setDeliveryType("selffetch")}>门店自提</Button> : null}
                {!selffetchEnabled ? <span className="app-small app-muted">门店自提未开启，仅支持快递配送</span> : null}
              </div>
            ) : <span className="app-small app-muted">虚拟商品支付后自动完成，无需配送</span>}
            {deliveryType === "selffetch" ? (
              <Field label="自提门店">
                <select className="sb-input" value={shopId} onChange={(e) => setShopId(e.target.value)}>
                  <option value="">请选择自提门店</option>
                  {shops.map((shop) => <option key={shop.id} value={shop.id}>{shop.name} · {shop.address}</option>)}
                </select>
                {selectedShop ? <p className="app-small app-muted">{selectedShop.address} · {selectedShop.business_hours || "营业时间以门店为准"} · {selectedShop.phone || "暂无电话"}</p> : null}
              </Field>
            ) : null}
          </Card>

          {deliveryType !== "selffetch" ? (<Card title="收货信息" actions={<Button variant="secondary" onClick={() => setShowAddressModal(true)}>+ 新增地址</Button>}>
            {addresses.length ? (
              <div className="mall-address-grid">
                {addresses.map((addr) => (
                  <button type="button" key={addr.id} className={`mall-address-card ${addressId === addr.id ? "active" : ""}`} onClick={() => setAddressId(addr.id)}>
                    <div className="conversation-item-top">
                      <strong>{addr.receiver_name} · {addr.receiver_phone}</strong>
                      {addr.is_default ? <Badge tone="green">默认</Badge> : null}
                    </div>
                    <p>{addr.region}{addr.detail}</p>
                  </button>
                ))}
              </div>
            ) : (
              <div className="app-actions">
                <span className="app-muted">暂无收货地址，实物商品需先添加地址</span>
                <Button variant="secondary" onClick={() => setShowAddressModal(true)}>立即添加</Button>
              </div>
            )}
            {needsAddress && !addressId ? <p className="app-small" style={{ color: "#b91c1c" }}>当前订单包含实物商品，请选择或新增收货地址</p> : null}
            <Field label="订单备注">
              <Textarea value={remark} onChange={(e) => setRemark(e.target.value)} placeholder="选填：配送时间、特殊要求等" />
            </Field>
          </Card>) : null}

          <Card title="优惠与支付">
            <div className="app-stack">
              <Field label="优惠券">
                <select className="sb-input" value={userCouponId} onChange={(e) => { setError(""); setUserCouponId(e.target.value); }}>
                  <option value="">不使用优惠券</option>
                  {(preview?.coupons ?? []).map((uc) => (
                    <option key={uc.id} value={uc.id}>
                      {uc.coupon?.title}（{uc.coupon?.type === "cash" ? `满${uc.coupon.threshold_amount}减${uc.coupon.discount_amount}` : `${((uc.coupon?.discount_rate ?? 1) * 10).toFixed(1)}折`}）
                    </option>
                  ))}
                </select>
              </Field>
              {pointsBalance > 0 ? (
                <div className="app-list-item">
                  <div className="app-list-main">
                    <strong>积分抵扣</strong>
                    <p>可用 {pointsBalance} 积分（100 分 = ¥1，单笔上限 20%）</p>
                  </div>
                  <label className="app-small" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                    <input type="checkbox" checked={usePoints} onChange={(e) => setUsePoints(e.target.checked)} /> 使用积分
                  </label>
                </div>
              ) : null}
              <div className="mall-price-breakdown">
                <div><span>商品总额</span><span>¥{(preview?.total_amount ?? payAmount).toFixed(2)}</span></div>
                <div><span>优惠券抵扣</span><span style={{ color: "#16a34a" }}>- ¥{Math.max((preview?.discount_amount ?? 0) - (preview?.points_discount ?? 0), 0).toFixed(2)}</span></div>
                {(preview?.points_discount ?? 0) > 0 ? <div><span>积分抵扣（{preview?.points_use} 分）</span><span style={{ color: "#16a34a" }}>- ¥{(preview?.points_discount ?? 0).toFixed(2)}</span></div> : null}
                <div><span>运费{preview?.shipping_details?.length ? `（${preview.shipping_details.map((d) => `${d.template_name}:${d.reason}`).join("；")}）` : ""}</span><span>¥{(preview?.shipping_fee ?? 0).toFixed(2)}</span></div>
                <div className="mall-price-final"><strong>实付金额</strong><strong>¥{payAmount.toFixed(2)}</strong></div>
              </div>
              <div className="app-actions">
                <select className="sb-input" style={{ flex: 1 }} value={method} onChange={(e) => setMethod(e.target.value)}>
                  {PAY_METHODS.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}{m.value === "balance" && balance ? `（余额 ¥${balance.balance.toFixed(2)}）` : ""}
                    </option>
                  ))}
                </select>
                {method === "balance" ? (
                  <Button variant="secondary" disabled={recharging} onClick={() => void recharge()}>{recharging ? "充值中…" : "+100 充值"}</Button>
                ) : null}
              </div>
              <div className="app-actions">
                <Button type="button" variant="secondary" onClick={() => navigate(buyNow ? "/mall" : "/mall/cart")}>返回</Button>
                <Button type="button" disabled={submitting || (needsAddress && !addressId) || (deliveryType === "selffetch" && !shopId)} onClick={() => void submit()}>
                  {submitting ? "提交中…" : `提交并支付 ¥${payAmount.toFixed(2)}`}
                </Button>
              </div>
            </div>
          </Card>
        </>
      ) : (
        <>
          <Empty>没有待结算的商品</Empty>
          <div><Button type="button" onClick={() => navigate("/mall/cart")}>返回购物车</Button></div>
        </>
      )}

      {showAddressModal ? (
        <Modal title="新增收货地址" onClose={() => setShowAddressModal(false)}>
          <div className="form-row">
            <Field label="收货人"><Input value={addressForm.receiver_name} onChange={(e) => setAddressForm((f) => ({ ...f, receiver_name: e.target.value }))} /></Field>
            <Field label="手机号"><Input value={addressForm.receiver_phone} onChange={(e) => setAddressForm((f) => ({ ...f, receiver_phone: e.target.value }))} /></Field>
          </div>
          <Field label="省市区"><Input value={addressForm.region} onChange={(e) => setAddressForm((f) => ({ ...f, region: e.target.value }))} placeholder="如：上海市浦东新区" /></Field>
          <Field label="详细地址"><Input value={addressForm.detail} onChange={(e) => setAddressForm((f) => ({ ...f, detail: e.target.value }))} placeholder="街道、门牌号等" /></Field>
          <label className="app-small"><input type="checkbox" checked={addressForm.is_default} onChange={(e) => setAddressForm((f) => ({ ...f, is_default: e.target.checked }))} /> 设为默认地址</label>
          <div className="app-actions" style={{ justifyContent: "flex-end", marginTop: 14 }}>
            <Button variant="secondary" onClick={() => setShowAddressModal(false)}>取消</Button>
            <Button onClick={() => void saveAddress()}>保存地址</Button>
          </div>
        </Modal>
      ) : null}
    </div>
  );
}
