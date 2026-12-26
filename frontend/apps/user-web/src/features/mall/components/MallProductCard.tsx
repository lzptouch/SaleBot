import { Badge, Button } from "@salebot/ui";
import type { MallProduct } from "@salebot/types";
import { useNavigate } from "react-router-dom";

export function MallProductCard({ product, onAdd }: { product: MallProduct; onAdd?: (p: MallProduct) => void }) {
  const navigate = useNavigate();
  const soldOut = (product.stock ?? 0) <= 0;
  const startsAt = product.min_price > 0 && product.min_price < product.price;
  const multiSpec = (product.skus?.length ?? 0) > 1;
  return (
    <div className="mall-product-card">
      <button type="button" className="mall-product-thumb" onClick={() => navigate(`/mall/products/${product.id}`)}>
        {product.image_url ? (
          <img src={product.image_url} alt={product.title} loading="lazy" />
        ) : (
          <div className="mall-thumb-placeholder">{product.title.slice(0, 1)}</div>
        )}
      </button>
      <div className="mall-product-body">
        <div className="mall-product-tags">
          <Badge tone={product.delivery_type === "physical" ? "blue" : "default"}>
            {product.delivery_type === "physical" ? "实物" : "虚拟"}
          </Badge>
          {soldOut ? <Badge tone="red">缺货</Badge> : null}
        </div>
        <strong className="mall-product-title" title={product.title}>{product.title}</strong>
        <p className="mall-product-subtitle">{product.subtitle || product.description || "品质保障 · 售后无忧"}</p>
        <div className="mall-product-meta">
          <span>已售 {product.sales ?? 0}</span>
          <span>浏览 {product.views ?? 0}</span>
        </div>
        <div className="mall-product-foot">
          <div className="app-price">
            <strong>¥{(startsAt ? product.min_price : product.price).toFixed(2)}</strong>
            {startsAt ? <span className="app-small app-muted">起</span> : null}
          </div>
          <div className="app-actions">
            <Button type="button" variant="secondary" onClick={() => navigate(`/mall/products/${product.id}`)}>详情</Button>
            <Button type="button" disabled={soldOut} onClick={() => onAdd?.(product)}>
              {multiSpec ? "选规格" : "加购"}
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
