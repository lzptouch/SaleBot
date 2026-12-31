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
  const specs = product.specs ?? [];
  const firstSku = skus[0];
  const initialValues: Record<string, string> = {};
  specs.forEach((spec) => {
    const fromSku = firstSku?.spec_value_ids?.find((valueId) => spec.values.some((item) => item.id === valueId));
    initialValues[spec.id] = fromSku ?? spec.values[0]?.id ?? "";
  });
  const [selectedValues, setSelectedValues] = useState<Record<string, string>>(initialValues);
  const [skuId, setSkuId] = useState(firstSku?.id ?? "");
  const [quantity, setQuantity] = useState(1);
  const [submitting, setSubmitting] = useState(false);
  const selected = specs.length
    ? skus.find((sku) => specs.every((spec) => (sku.spec_value_ids ?? []).includes(selectedValues[spec.id] ?? "")))
    : skus.find((sku) => sku.id === skuId) ?? firstSku;

  async function confirm() {
    if (!selected || selected.stock <= 0 || submitting) return;
    setSubmitting(true);
    try {
      await onConfirm(selected, quantity);
      onClose();
    } finally {
      setSubmitting(false);
    }
  }

  function chooseValue(specId: string, valueId: string) {
    setSelectedValues((current) => ({ ...current, [specId]: valueId }));
    setQuantity(1);
  }

  return (
    <Modal title={`选择规格 · ${product.title}`} onClose={onClose}>
      <div className="app-stack">
        {specs.length ? (
          specs.map((spec) => (
            <div key={spec.id} className="app-stack">
              <strong>{spec.name}</strong>
              <div className="app-actions">
                {spec.values.map((value) => (
                  <Button
                    key={value.id}
                    type="button"
                    variant={selectedValues[spec.id] === value.id ? "primary" : "secondary"}
                    onClick={() => chooseValue(spec.id, value.id)}
                  >
                    {value.value}
                  </Button>
                ))}
              </div>
            </div>
          ))
        ) : (
          <div className="app-list">
            {skus.map((sku) => (
              <label key={sku.id} className={`mall-spec-row ${skuId === sku.id ? "active" : ""} ${sku.stock <= 0 ? "disabled" : ""}`}>
                <input type="radio" name="mall-sku" checked={skuId === sku.id} disabled={sku.stock <= 0} onChange={() => setSkuId(sku.id)} />
                <span className="app-list-main">
                  <strong>{sku.spec_value_text || sku.spec_text || sku.code}</strong>
                  <span className="app-small app-muted">库存 {sku.stock} 件</span>
                </span>
                <strong className="app-price-sm">¥{sku.price.toFixed(2)}</strong>
              </label>
            ))}
          </div>
        )}
        {specs.length ? (
          <div className="app-list-item">
            <span className="app-list-main">
              <strong>{selected ? selected.spec_value_text || selected.spec_text || selected.code : "该规格组合暂时无货"}</strong>
              <span className="app-small app-muted">{selected ? `库存 ${selected.stock} 件 · 规格价 ¥${selected.price.toFixed(2)}` : "请更换规格组合"}</span>
            </span>
          </div>
        ) : null}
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
