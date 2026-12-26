import { useCallback, useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, Empty, Field, Input, Spinner } from "@salebot/ui";
import type { HotProductBoard, MallBalance, MallBanner, MallCategoryNode, MallCoupon, MallProduct } from "@salebot/types";
import { mallApi } from "../api";
import { MallBannerCarousel } from "../components/MallBannerCarousel";
import { MallProductCard } from "../components/MallProductCard";
import { MallSpecModal } from "../components/MallSpecModal";
import { MallToolbar } from "../components/MallToolbar";
import SeckillSection from "../components/SeckillSection";
import { ErrorMessage, SuccessMessage, errorText } from "../../../shared/message";

const SORTS = [
  { value: "default", label: "综合排序" },
  { value: "sales", label: "销量优先" },
  { value: "price_asc", label: "价格从低到高" },
  { value: "price_desc", label: "价格从高到低" },
  { value: "newest", label: "最新上架" },
];
const PAGE_SIZE = 12;

export default function MallHomePage() {
  const [params, setParams] = useSearchParams();
  const keyword = params.get("q") ?? "";
  const categoryId = params.get("category_id") ?? "";

  const [items, setItems] = useState<MallProduct[]>([]);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("default");
  const [priceMin, setPriceMin] = useState("");
  const [priceMax, setPriceMax] = useState("");
  const [priceRange, setPriceRange] = useState<{ min?: number; max?: number }>({});

  const [tree, setTree] = useState<MallCategoryNode[]>([]);
  const [banners, setBanners] = useState<MallBanner[]>([]);
  const [intervalSeconds, setIntervalSeconds] = useState(5);
  const [featured, setFeatured] = useState<MallProduct[]>([]);
  const [hotBoard, setHotBoard] = useState<HotProductBoard | null>(null);
  const [balance, setBalance] = useState<MallBalance | null>(null);
  const [coupons, setCoupons] = useState<MallCoupon[]>([]);
  const [ordersSummary, setOrdersSummary] = useState({ pending: 0, shipped: 0 });

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [specProduct, setSpecProduct] = useState<MallProduct | null>(null);
  const [recharging, setRecharging] = useState(false);

  const loadProducts = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await mallApi.products({
        q: keyword,
        category_id: categoryId,
        sort,
        page,
        page_size: PAGE_SIZE,
        price_min: priceRange.min,
        price_max: priceRange.max,
      });
      setItems(data.items ?? []);
      setTotal(data.total ?? 0);
    } catch (err) {
      setError(errorText(err, "商品加载失败"));
    } finally {
      setLoading(false);
    }
  }, [keyword, categoryId, sort, page, priceRange]);

  useEffect(() => { void loadProducts(); }, [loadProducts]);

  useEffect(() => {
    let cancelled = false;
    Promise.allSettled([
      mallApi.categoryTree().then((d) => { if (!cancelled) setTree(d.items ?? []); }),
      mallApi.banners().then((d) => { if (!cancelled) { setBanners(d.items ?? []); setIntervalSeconds(d.interval_seconds ?? 5); } }),
      mallApi.recommends("featured").then((d) => { if (!cancelled) setFeatured(d.items ?? []); }),
      mallApi.hotProducts().then((d) => { if (!cancelled) setHotBoard(d); }),
      mallApi.balance().then((d) => { if (!cancelled) setBalance(d); }),
      mallApi.coupons().then((d) => { if (!cancelled) setCoupons(d.items ?? []); }),
      mallApi.orders({ status: "created", page_size: 1 }).then((d) => { if (!cancelled) setOrdersSummary((s) => ({ ...s, pending: d.total ?? 0 })); }),
      mallApi.orders({ status: "shipped", page_size: 1 }).then((d) => { if (!cancelled) setOrdersSummary((s) => ({ ...s, shipped: d.total ?? 0 })); }),
    ]).catch(() => {});
    return () => { cancelled = true; };
  }, []);

  function patchParams(next: Record<string, string>) {
    const merged = new URLSearchParams(params);
    Object.entries(next).forEach(([key, value]) => {
      if (value) merged.set(key, value);
      else merged.delete(key);
    });
    setPage(1);
    setParams(merged);
  }

  function addToCart(product: MallProduct) {
    setError("");
    setNotice("");
    const skus = product.skus ?? [];
    if (skus.length > 1) {
      setSpecProduct(product);
      return;
    }
    const sku = skus[0];
    if (!sku) {
      setError("该商品暂无可用规格");
      return;
    }
    mallApi.addToCart(sku.id, 1)
      .then(() => setNotice(`已加入购物车：${product.title}`))
      .catch((err) => setError(errorText(err, "加入购物车失败")));
  }

  async function quickRecharge() {
    setRecharging(true);
    setError("");
    try {
      const result = await mallApi.recharge(100);
      setBalance(result.balance);
      setNotice("演示充值成功：余额 +¥100.00");
    } catch (err) {
      setError(errorText(err, "充值失败"));
    } finally {
      setRecharging(false);
    }
  }

  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const activeCoupons = coupons.filter((c) => c.can_claim).length;

  return (
    <div className="app-stack mall-home">
      <MallToolbar
        keyword={keyword}
        onSearch={(q) => patchParams({ q })}
        action={<Badge tone="green">{total} 件商品</Badge>}
      />

      <ErrorMessage>{error}</ErrorMessage>
      <SuccessMessage>{notice}</SuccessMessage>

      <div className="mall-hero">
        <div className="sb-card mall-category-panel">
          <h3>全部商品分类</h3>
          <button type="button" className={`mall-cat-item ${!categoryId ? "active" : ""}`} onClick={() => patchParams({ category_id: "" })}>
            全部商品
          </button>
          {tree.map((root) => (
            <div key={root.id} className="mall-cat-group">
              <button
                type="button"
                className={`mall-cat-item ${categoryId === root.id ? "active" : ""}`}
                onClick={() => patchParams({ category_id: root.id })}
              >
                <span>{root.icon} {root.name}</span>
                <span className="app-small app-muted">{root.product_count}</span>
              </button>
              {root.children?.length ? (
                <div className="mall-cat-children">
                  {root.children.map((child) => (
                    <button
                      type="button"
                      key={child.id}
                      className={categoryId === child.id ? "active" : ""}
                      onClick={() => patchParams({ category_id: child.id })}
                    >
                      {child.name}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          ))}
        </div>

        <div className="mall-hero-center">
          {banners.length ? (
            <MallBannerCarousel banners={banners} intervalSeconds={intervalSeconds} />
          ) : (
            <div className="mall-hero-fallback">欢迎来到 SaleBot 优选商城，浏览下方精选好物</div>
          )}
          <div className="mall-quick-nav">
            <Link to="#hot-board" className="mall-quick-item"><span>🔥</span><strong>每日热销</strong><small>昨日成交 TOP5</small></Link>
            <Link to="/mall/coupons" className="mall-quick-item"><span>🎟️</span><strong>领券中心</strong><small>{activeCoupons} 张可领</small></Link>
            <button type="button" className="mall-quick-item" onClick={() => { setSort("newest"); window.scrollTo({ top: 480, behavior: "smooth" }); }}><span>✨</span><strong>新品首发</strong><small>最新上架好物</small></button>
            <Link to="/messages?tab=service" className="mall-quick-item"><span>🎧</span><strong>售后客服</strong><small>7×24 智能响应</small></Link>
          </div>
        </div>

        <div className="sb-card mall-user-card">
          <div className="mall-user-head">
            <div className="mall-avatar">购</div>
            <div>
              <strong>我的购物卡</strong>
              <p className="app-small app-muted">余额支付 · 极速到账</p>
            </div>
          </div>
          <div className="mall-wallet">
            <span className="app-small app-muted">钱包余额（元）</span>
            <div className="app-actions" style={{ justifyContent: "space-between" }}>
              <strong>¥{(balance?.balance ?? 0).toFixed(2)}</strong>
              <Button variant="secondary" disabled={recharging} onClick={() => void quickRecharge()}>{recharging ? "充值中…" : "+100 演示充值"}</Button>
            </div>
          </div>
          <div className="mall-order-stats">
            <Link to="/mall/orders?status=created"><strong>{ordersSummary.pending}</strong><span>待付款</span></Link>
            <Link to="/mall/orders?status=shipped"><strong>{ordersSummary.shipped}</strong><span>待收货</span></Link>
            <Link to="/mall/coupons"><strong>{activeCoupons}</strong><span>优惠券</span></Link>
          </div>
        </div>
      </div>

      {featured.length ? (
        <Card title="精选推荐" actions={<Badge tone="blue">运营精选</Badge>}>
          <div className="mall-grid-4">
            {featured.map((product) => <MallProductCard key={product.id} product={product} onAdd={addToCart} />)}
          </div>
        </Card>
      ) : null}

      <SeckillSection />

      {hotBoard?.items?.length ? (
        <div id="hot-board">
          <Card title="每日热销榜" actions={<Badge tone="orange">{hotBoard.fallback ? "累计热销" : "昨日成交 TOP5"}</Badge>}>
            <div className="mall-hot-strip">
              {hotBoard.items.map((item, index) => (
                <Link to={`/mall/products/${item.product_id}`} key={item.product_id} className="mall-hot-item">
                  <span className="mall-hot-rank">{index + 1}</span>
                  {item.image_url ? <img src={item.image_url} alt={item.title} /> : <div className="mall-thumb-placeholder" />}
                  <div className="app-list-main">
                    <strong>{item.title}</strong>
                    <p>已售 {item.sold} · 库存 {item.stock}</p>
                    <span className="app-price-sm">¥{Number(item.price ?? 0).toFixed(2)}</span>
                  </div>
                </Link>
              ))}
            </div>
          </Card>
        </div>
      ) : null}

      <Card
        title="全部商品"
        actions={
          <div className="app-actions">
            <select className="sb-input" style={{ width: "auto" }} value={sort} onChange={(e) => { setSort(e.target.value); setPage(1); }}>
              {SORTS.map((s) => <option key={s.value} value={s.value}>{s.label}</option>)}
            </select>
          </div>
        }
      >
        <div className="app-actions" style={{ marginBottom: 14 }}>
          <Field label="价格区间（元）">
            <div className="app-actions">
              <Input type="number" min={0} style={{ width: 110 }} placeholder="最低价" value={priceMin} onChange={(e) => setPriceMin(e.target.value)} />
              <span>—</span>
              <Input type="number" min={0} style={{ width: 110 }} placeholder="最高价" value={priceMax} onChange={(e) => setPriceMax(e.target.value)} />
              <Button variant="secondary" onClick={() => { setPage(1); setPriceRange({ min: priceMin ? Number(priceMin) : undefined, max: priceMax ? Number(priceMax) : undefined }); }}>确定</Button>
            </div>
          </Field>
        </div>

        {loading ? (
          <Spinner label="正在加载商品…" />
        ) : items.length ? (
          <div className="mall-grid-4">
            {items.map((product) => <MallProductCard key={product.id} product={product} onAdd={addToCart} />)}
          </div>
        ) : (
          <Empty>没有找到符合条件的商品，换个关键词或分类试试</Empty>
        )}

        {totalPages > 1 ? (
          <div className="app-actions" style={{ justifyContent: "center", marginTop: 18 }}>
            <Button type="button" variant="secondary" disabled={page <= 1} onClick={() => setPage(page - 1)}>上一页</Button>
            <span className="app-muted">第 {page} / {totalPages} 页</span>
            <Button type="button" variant="secondary" disabled={page >= totalPages} onClick={() => setPage(page + 1)}>下一页</Button>
          </div>
        ) : null}
      </Card>

      {specProduct ? (
        <MallSpecModal
          product={specProduct}
          onClose={() => setSpecProduct(null)}
          onConfirm={async (sku, quantity) => {
            await mallApi.addToCart(sku.id, quantity);
            setNotice(`已加入购物车：${specProduct.title}（${sku.spec_text}）× ${quantity}`);
          }}
        />
      ) : null}
    </div>
  );
}
