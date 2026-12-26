import { useState } from "react";
import { Button, Field, Input, Modal } from "@salebot/ui";
import type { MallProduct, MallSku } from "@salebot/types";

export function MallSpecModal({
  product,
  onClose,
  onConfirm,
}: {
  product: MallProduct;
  onClose: () => void;
  onConfirm: (sku: MallSku, quantity: number) => Promise<void>;
}) {
  const skus = product.skus ?? [];
  const [skuId, setSkuId] = useState(skus[0]?.id ?? "");
  const [quantity, setQuantity] = useState(1);
  const [submitting, setSubmitting] = useState(false);
  const selected = skus.find((sku) => sku.id === skuId);

  async function confirm() {
    if (!selected || submitting) return;
    setSubmitting(true);
    try {
      await onConfirm(selected, quantity);
      onClose();
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Modal title={`选择规格 · ${product.title}`} onClose={onClose}>
      <div className="app-stack">
        <div className="app-list">
          {skus.map((sku) => (
            <label key={sku.id} className={`mall-spec-row ${skuId === sku.id ? "active" : ""} ${sku.stock <= 0 ? "disabled" : ""}`}>
              <input type="radio" name="mall-sku" checked={skuId === sku.id} disabled={sku.stock <= 0} onChange={() => setSkuId(sku.id)} />
              <span className="app-list-main">
                <strong>{sku.spec_text || sku.code}</strong>
                <span className="app-small app-muted">库存 {sku.stock} 件</span>
              </span>
              <strong className="app-price-sm">¥{sku.price.toFixed(2)}</strong>
            </label>
          ))}
        </div>
        <Field label="购买数量">
          <Input
            type="number"
            min={1}
            max={Math.max(1, selected?.stock ?? 1)}
            value={quantity}
            onChange={(e) => setQuantity(Math.max(1, Math.min(selected?.stock || 1, Number(e.target.value) || 1)))}
          />
        </Field>
        <div className="app-actions" style={{ justifyContent: "flex-end" }}>
          <Button variant="secondary" onClick={onClose}>取消</Button>
          <Button disabled={!selected || selected.stock <= 0 || submitting} onClick={() => void confirm()}>
            {submitting ? "加入中…" : "确认加入购物车"}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
