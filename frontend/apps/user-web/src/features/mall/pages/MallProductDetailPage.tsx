import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Badge, Button, Card, Empty, Field, Input, Spinner } from "@salebot/ui";
import type { MallCoupon, MallProduct, MallSku } from "@salebot/types";
import { mallApi, type MallReview } from "../api";
import { MallProductCard } from "../components/MallProductCard";
import { MallToolbar } from "../components/MallToolbar";
import { FavoriteButton } from "./MallFavoritesPage";
import { ErrorMessage, SuccessMessage, errorText } from "../../../shared/message";
import { BUY_NOW_KEY } from "../../../shared/localData";

function newViewToken(): string {
  const cryptoApi = globalThis.crypto as Crypto | undefined;
  if (cryptoApi?.randomUUID) return cryptoApi.randomUUID();
  return `vt-${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
}

export default function MallProductDetailPage() {
  const { productId = "" } = useParams();
  const navigate = useNavigate();
  const [product, setProduct] = useState<MallProduct | null>(null);
  const [skuId, setSkuId] = useState("");
  const [quantity, setQuantity] = useState(1);
  const [activeImage, setActiveImage] = useState("");
  const [coupons, setCoupons] = useState<MallCoupon[]>([]);
  const [related, setRelated] = useState<MallProduct[]>([]);
  const [reviews, setReviews] = useState<{ items: MallReview[]; total: number; summary: { avg_rating: number; review_count: number; distribution: Record<string, number> } } | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const viewTokenRef = useRef<{ productId: string; token: string }>({ productId: "", token: "" });
  if (viewTokenRef.current.productId !== productId) {
    viewTokenRef.current = { productId, token: newViewToken() };
  }

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await mallApi.product(productId, viewTokenRef.current.token);
      setProduct(data);
      const first = data.skus?.find((s) => s.stock > 0) ?? data.skus?.[0];
      setSkuId(first?.id ?? "");
      setActiveImage(first?.image_url || data.image_url || data.gallery?.[0] || "");
      const [couponRes, recommendRes, reviewRes] = await Promise.allSettled([mallApi.coupons(), mallApi.recommends("featured"), mallApi.productReviews(productId)]);
      if (reviewRes.status === "fulfilled") setReviews(reviewRes.value);
      if (couponRes.status === "fulfilled") {
        setCoupons((couponRes.value.items ?? []).filter((c) => c.can_claim && (c.scope_type === "all" || (c.scope_type === "product" && (c.scope_ids ?? []).includes(data.id)))));
      }
      if (recommendRes.status === "fulfilled") {
        setRelated((recommendRes.value.items ?? []).filter((p) => p.id !== data.id).slice(0, 4));
      }
    } catch (err) {
      setError(errorText(err, "商品详情加载失败"));
    } finally {
      setLoading(false);
    }
  }, [productId]);

  useEffect(() => { void load(); }, [load]);

  const skus: MallSku[] = product?.skus ?? [];
  const selectedSku = skus.find((s) => s.id === skuId);
  const unitPrice = selectedSku?.price ?? product?.price ?? 0;
  const stock = selectedSku?.stock ?? product?.stock ?? 0;
  const soldOut = stock <= 0;
  const gallery = Array.from(new Set([...(selectedSku?.image_url ? [selectedSku.image_url] : []), ...(product?.gallery ?? []), ...(product?.image_url ? [product.image_url] : [])]));

  async function addToCart() {
    setError("");
    setNotice("");
    if (!skuId) {
      setError("请先选择商品规格");
      return;
    }
    try {
      await mallApi.addToCart(skuId, quantity);
      setNotice(`已加入购物车：${product?.title ?? ""}`);
    } catch (err) {
      setError(errorText(err, "加入购物车失败"));
    }
  }

  function buyNow() {
    if (!skuId || !product) return;
    // 虚拟与实物都必须先落 sessionStorage：结算页 buy_now 模式只从该入口读商品，
    // 不写的话虚拟商品「立即购买」到结算页会读不到商品（既有缺陷修复）。
    sessionStorage.setItem(BUY_NOW_KEY, JSON.stringify({ sku_id: skuId, product_id: product.id, quantity }));
    navigate("/mall/checkout?buy_now=1");
  }

  async function claim(id: string) {
    setError("");
    try {
      await mallApi.claimCoupon(id);
      setNotice("领券成功，结算时可选择使用");
      setCoupons((rows) => rows.filter((c) => c.id !== id));
    } catch (err) {
      setError(errorText(err, "领券失败"));
    }
  }

  if (loading) return <Spinner label="正在加载商品…" />;
  if (!product) {
    return (
      <div className="app-stack">
        <ErrorMessage>{error}</ErrorMessage>
        <Empty>商品不存在或已下架</Empty>
        <Button type="button" variant="secondary" onClick={() => navigate("/mall")}>返回商城</Button>
      </div>
    );
  }

  return (
    <div className="app-stack">
      <MallToolbar />
      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      <div className="mall-detail-layout">
        <div className="sb-card mall-gallery">
          <div className="mall-gallery-main">
            {activeImage ? <img src={activeImage} alt={product.title} /> : <div className="mall-thumb-placeholder">{product.title.slice(0, 1)}</div>}
          </div>
          {gallery.length > 1 ? (
            <div className="mall-gallery-thumbs">
              {gallery.map((url) => (
                <button type="button" key={url} className={activeImage === url ? "active" : ""} onClick={() => setActiveImage(url)}>
                  <img src={url} alt={`${product.title} 缩略图`} />
                </button>
              ))}
            </div>
          ) : null}
        </div>

        <Card title="商品信息">
          <div className="app-stack">
            <div>
              <h2 style={{ margin: "0 0 6px" }}>{product.title}</h2>
              <p className="app-muted">{product.subtitle || product.description}</p>
            </div>
            <div className="mall-price-panel">
              <div className="app-price"><strong>¥{unitPrice.toFixed(2)}</strong></div>
              <span className="app-small app-muted">已售 {product.sales ?? 0} · 浏览 {product.views ?? 0}{product.review_count ? ` · 评分 ${Number(product.avg_rating ?? 0).toFixed(1)}（${product.review_count} 条评价）` : ""} · {product.category}</span>
            </div>

            {coupons.length ? (
              <div className="mall-coupon-strip">
                <span className="app-small">可领优惠券：</span>
                {coupons.map((coupon) => (
                  <button type="button" key={coupon.id} className="mall-coupon-chip" onClick={() => void claim(coupon.id)}>
                    {coupon.type === "cash" ? `满${coupon.threshold_amount}减${coupon.discount_amount}` : `${(coupon.discount_rate * 10).toFixed(1)}折`} · 点击领取
                  </button>
                ))}
              </div>
            ) : null}

            <Field label="选择规格">
              <div className="mall-spec-buttons">
                {skus.map((sku) => (
                  <button
                    type="button"
                    key={sku.id}
                    disabled={sku.stock <= 0}
                    className={skuId === sku.id ? "active" : ""}
                    onClick={() => { setSkuId(sku.id); if (sku.image_url) setActiveImage(sku.image_url); }}
                  >
                    <strong>{sku.spec_text || sku.code}</strong>
                    <span>¥{sku.price.toFixed(2)} · 库存 {sku.stock}</span>
                  </button>
                ))}
                {!skus.length ? <Empty>该商品暂无可用规格</Empty> : null}
              </div>
            </Field>

            <div className="app-actions">
              <Field label="数量">
                <Input
                  type="number"
                  min={1}
                  max={Math.max(1, stock)}
                  value={quantity}
                  onChange={(e) => setQuantity(Math.max(1, Math.min(Math.max(1, stock), Number(e.target.value) || 1)))}
                />
              </Field>
              <div className="app-muted" style={{ paddingTop: 22 }}>
                {soldOut ? "当前规格缺货" : `可售 ${stock} 件`} · 小计 <strong>¥{(unitPrice * quantity).toFixed(2)}</strong>
              </div>
            </div>

            <div className="app-actions">
              <Button type="button" disabled={soldOut || !skuId} onClick={() => void addToCart()}>加入购物车</Button>
              <Button type="button" variant="secondary" disabled={soldOut || !skuId} onClick={buyNow}>立即购买</Button>
              <FavoriteButton
                key={`${product.favorited}-${product.favorite_count ?? 0}`}
                productId={product.id}
                favorited={Boolean(product.favorited)}
                count={product.favorite_count ?? 0}
                onChanged={(fav, count) => setProduct((current) => current ? { ...current, favorited: fav, favorite_count: count } : current)}
              />
              <Button type="button" variant="secondary" onClick={() => navigate("/messages?tab=service")}>咨询售后客服</Button>
            </div>
            <div className="app-actions">
              <Badge tone={product.delivery_type === "physical" ? "blue" : "default"}>
                {product.delivery_type === "physical" ? "实物商品 · 顺丰/快递发货" : "虚拟商品 · 支付后自动完成"}
              </Badge>
              <Badge tone="green">7 天无理由退款</Badge>
            </div>
          </div>
        </Card>
      </div>

      <div className="app-grid-2">
        <Card title="商品详情">
          <p style={{ whiteSpace: "pre-wrap", lineHeight: 1.9 }}>{product.detail || product.description || "暂无更多图文介绍"}</p>
        </Card>
        <Card title="商品参数与服务保障">
          <div className="app-list">
            <div className="app-list-item"><span>商品编码</span><strong>{product.sku}</strong></div>
            <div className="app-list-item"><span>所属分类</span><strong>{product.category || "未分类"}</strong></div>
            <div className="app-list-item"><span>发货方式</span><strong>{product.delivery_type === "physical" ? "快递配送（需填写收货地址）" : "在线交付（支付即完成）"}</strong></div>
            <div className="app-list-item"><span>售后保障</span><strong>订单进度系统通知 · 在线客服售后</strong></div>
          </div>
        </Card>
      </div>

      <Card title={`商品评价${reviews?.summary?.review_count ? `（${reviews.summary.avg_rating.toFixed(1)} 分 · ${reviews.summary.review_count} 条）` : ""}`}>
        {!reviews?.items?.length ? (
          <Empty>暂无评价，完成订单后即可发表第一条评价</Empty>
        ) : (
          <div className="app-stack">
            <div className="mall-review-distribution">
              {[5, 4, 3, 2, 1].map((star) => {
                const count = reviews?.summary?.distribution?.[String(star)] ?? 0;
                const total = reviews?.summary?.review_count || 1;
                return (
                  <div key={star} className="mall-review-dist-row">
                    <span className="app-small">{star} 星</span>
                    <div className="mall-review-dist-bar"><span style={{ width: `${Math.round((count / total) * 100)}%` }} /></div>
                    <span className="app-small app-muted">{count}</span>
                  </div>
                );
              })}
            </div>
            {reviews.items.map((review) => (
              <div className="app-list-item mall-review-item" key={review.id}>
                <div className="app-list-main">
                  <div><Badge tone={review.rating >= 4 ? "green" : review.rating === 3 ? "default" : "red"}>{review.rating} 星</Badge> <span className="app-small app-muted">{review.created_at ? new Date(review.created_at).toLocaleString("zh-CN") : ""}</span></div>
                  <p style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{review.content}</p>
                  {review.images?.length ? (
                    <div className="app-actions" style={{ marginTop: 8 }}>
                      {review.images.map((url) => <img key={url} src={url} alt="评价图片" style={{ width: 72, height: 72, objectFit: "cover", borderRadius: 10 }} />)}
                    </div>
                  ) : null}
                  {review.reply ? <p className="app-small" style={{ color: "#1570ef" }}>商家回复：{review.reply}</p> : null}
                </div>
                <button type="button" className="app-link" style={{ border: 0, background: "none", cursor: "pointer" }} onClick={() => void mallApi.reviewHelpful(review.id).catch(() => {})}>有用 {review.helpful_count ?? 0}</button>
              </div>
            ))}
          </div>
        )}
      </Card>

      {related.length ? (
        <Card title="为你推荐">
          <div className="mall-grid-4">
            {related.map((item) => <MallProductCard key={item.id} product={item} />)}
          </div>
        </Card>
      ) : null}
    </div>
  );
}
