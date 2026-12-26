import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  Empty,
  Feedback,
  Field,
  Input,
  LoadingError,
  Modal,
  Page,
  RecordTable,
  Spinner,
  Textarea,
  type Data,
} from "@salebot/ui";
import type { MallCategoryNode, MallProduct, MallSku } from "@salebot/types";
import { adminMallApi, type ProductPayload, type SkuPayload } from "../api";

const PRODUCT_STATUS: Record<string, string> = {
  draft: "草稿",
  on: "在售",
  off: "已下架",
};

const DELIVERY_TYPES = [
  { value: "virtual", label: "虚拟商品" },
  { value: "physical", label: "实物商品" },
];

type SkuDraft = { code: string; spec_text: string; price: number; stock: number };

const EMPTY_SKU: SkuDraft = { code: "", spec_text: "", price: 0, stock: 0 };

export default function MallProductsPage() {
  const [products, setProducts] = useState<MallProduct[]>([]);
  const [keyword, setKeyword] = useState("");
  const [category, setCategory] = useState("");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const [detail, setDetail] = useState<MallProduct | null>(null);
  const [skus, setSkus] = useState<MallSku[]>([]);
  const [showCreate, setShowCreate] = useState(false);
  const [editing, setEditing] = useState<MallProduct | null>(null);
  const [editHasSku, setEditHasSku] = useState(false);
  const [editDraft, setEditDraft] = useState<ProductPayload>({ title: "", price: 0, delivery_type: "virtual" });
  const [skuDraft, setSkuDraft] = useState<SkuDraft>(EMPTY_SKU);
  const [editingSku, setEditingSku] = useState<MallSku | null>(null);
  const [skuEditDraft, setSkuEditDraft] = useState<SkuPayload>({ code: "", price: 0, stock: 0 });
  const [categoryTree, setCategoryTree] = useState<MallCategoryNode[]>([]);

  const [draft, setDraft] = useState<ProductPayload>({
    title: "",
    subtitle: "",
    category: "",
    price: 0,
    delivery_type: "virtual",
    description: "",
    detail: "",
    skus: [{ ...EMPTY_SKU }],
  });

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const data = await adminMallApi.products({ q: keyword, category, page_size: 50 });
      setProducts(data.items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "商品列表加载失败");
    } finally {
      setLoading(false);
    }
  }, [keyword, category]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    adminMallApi.categoryTree().then((d) => setCategoryTree(d.items ?? [])).catch(() => {});
  }, []);

  async function openDetail(product: MallProduct) {
    setDetail(product);
    setSkus([]);
    setNotice("");
    setError("");
    try {
      const data = await adminMallApi.product(product.id);
      setDetail(data);
      setSkus(data.skus ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "商品详情加载失败");
    }
  }

  async function publish(product: MallProduct, action: "on" | "off" | "draft") {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await adminMallApi.publishProduct(product.id, action);
      setNotice(action === "on" ? `已上架「${product.title}」` : action === "off" ? `已下架「${product.title}」` : `已转为草稿「${product.title}」`);
      await load();
      if (detail?.id === product.id) setDetail({ ...detail, status: action });
    } catch (err) {
      setError(err instanceof Error ? err.message : "状态变更失败");
    } finally {
      setBusy(false);
    }
  }

  async function adjustStock(sku: MallSku, delta: number) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const result = await adminMallApi.adjustStock(sku.id, delta);
      setNotice(`规格「${sku.spec_text || sku.code}」库存已调整为 ${result.stock}`);
      setSkus((rows) => rows.map((row) => (row.id === sku.id ? { ...row, stock: result.stock } : row)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "库存调整失败");
    } finally {
      setBusy(false);
    }
  }

  async function createProduct(event: React.FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await adminMallApi.createProduct({
        ...draft,
        skus: (draft.skus ?? []).map((sku) => ({
          code: sku.code || undefined,
          spec_text: sku.spec_text,
          price: Number(sku.price) || 0,
          stock: Number(sku.stock) || 0,
        })),
      });
      setNotice(`商品「${draft.title}」已创建`);
      setShowCreate(false);
      setDraft({
        title: "",
        subtitle: "",
        category: "",
        price: 0,
        delivery_type: "virtual",
        description: "",
        detail: "",
        skus: [{ ...EMPTY_SKU }],
      });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "商品创建失败");
    } finally {
      setBusy(false);
    }
  }

  function updateSku(index: number, patch: Partial<SkuDraft>) {
    setDraft((prev) => {
      const rows = [...(prev.skus ?? [])];
      rows[index] = { ...rows[index], ...patch };
      return { ...prev, skus: rows };
    });
  }

  async function startEdit(product: MallProduct) {
    setEditing(product);
    setEditDraft({
      title: product.title,
      subtitle: product.subtitle ?? "",
      category: product.category ?? "",
      image_url: product.image_url ?? "",
      sku: product.sku,
      price: Number(product.price ?? 0),
      delivery_type: product.delivery_type,
      description: product.description ?? "",
      detail: product.detail ?? "",
      vendor: "",
      status: product.status,
    });
    // 基准价是否可改取决于有没有规格：有规格时 SPU 价格由 SKU 最低价聚合覆盖，改了也不生效。
    // 列表接口只带在售规格摘要，这里拉一次管理端详情拿全量规格，避免误判。
    try {
      const full = await adminMallApi.product(product.id);
      setEditHasSku((full.skus?.length ?? 0) > 0);
    } catch {
      setEditHasSku((product.skus?.length ?? 0) > 0);
    }
  }

  async function submitEdit(event: React.FormEvent) {
    event.preventDefault();
    if (!editing) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const payload: Partial<ProductPayload> = { ...editDraft, price: Number(editDraft.price) || 0 };
      // 有规格时 SPU 基准价由规格最低价聚合决定，提交基准价没有意义，直接不带。
      if (editHasSku) delete payload.price;
      const updated = await adminMallApi.updateProduct(editing.id, payload);
      setNotice(`商品「${updated.title}」已更新`);
      setEditing(null);
      await load();
      if (detail?.id === updated.id) await refreshDetail(updated.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "商品更新失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeProduct(product: MallProduct) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await adminMallApi.deleteProduct(product.id);
      setNotice(`商品「${product.title}」已删除`);
      if (detail?.id === product.id) {
        setDetail(null);
        setSkus([]);
      }
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "商品删除失败");
    } finally {
      setBusy(false);
    }
  }

  async function refreshDetail(productId: string) {
    /** 规格或商品变动后重新拉管理端详情，让聚合值（总库存 / 最低价 / 浏览量 / 购买量）与库对齐。 */
    const full = await adminMallApi.product(productId);
    setDetail(full);
    setSkus(full.skus ?? []);
  }

  async function submitSku(event: React.FormEvent) {
    event.preventDefault();
    if (!detail) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const created = await adminMallApi.createSku(detail.id, {
        code: skuDraft.code,
        spec_text: skuDraft.spec_text,
        price: Number(skuDraft.price) || 0,
        stock: Number(skuDraft.stock) || 0,
      });
      setNotice(`规格「${created.spec_text || created.code}」已新增`);
      setSkuDraft({ ...EMPTY_SKU });
      await refreshDetail(detail.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "规格新增失败");
    } finally {
      setBusy(false);
    }
  }

  function startEditSku(sku: MallSku) {
    setEditingSku(sku);
    setSkuEditDraft({
      code: sku.code,
      spec_text: sku.spec_text ?? "",
      price: Number(sku.price ?? 0),
      stock: Number(sku.stock ?? 0),
      status: sku.status,
    });
  }

  async function submitSkuEdit(event: React.FormEvent) {
    event.preventDefault();
    if (!editingSku) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const updated = await adminMallApi.updateSku(editingSku.id, {
        ...skuEditDraft,
        price: Number(skuEditDraft.price) || 0,
        stock: Number(skuEditDraft.stock) || 0,
      });
      setNotice(`规格「${updated.spec_text || updated.code}」已更新`);
      setEditingSku(null);
      if (detail) await refreshDetail(detail.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "规格更新失败");
    } finally {
      setBusy(false);
    }
  }

  async function removeSku(sku: MallSku) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await adminMallApi.deleteSku(sku.id);
      setNotice(`规格「${sku.spec_text || sku.code}」已删除`);
      if (detail) await refreshDetail(detail.id);
    } catch (err) {
      setError(err instanceof Error ? err.message : "规格删除失败");
    } finally {
      setBusy(false);
    }
  }

  return (
    <Page
      title="商城商品管理"
      description="维护商品与规格库存，商品上架前会经过合规复核。"
      actions={
        <div className="filters">
          <Button variant="secondary" onClick={() => void load()}>刷新</Button>
          <Button onClick={() => setShowCreate((v) => !v)}>{showCreate ? "收起新建表单" : "新建商品"}</Button>
        </div>
      }
    >
      <Feedback error={error} message={notice} />

      {showCreate ? (
        <Card title="新建商品">
          <form onSubmit={(e) => void createProduct(e)} className="sb-form">
            <div className="form-row">
              <Field label="商品标题">
                <Input value={draft.title} onChange={(e) => setDraft({ ...draft, title: e.target.value })} required />
              </Field>
              <Field label="副标题">
                <Input value={draft.subtitle ?? ""} onChange={(e) => setDraft({ ...draft, subtitle: e.target.value })} />
              </Field>
            </div>
            <div className="form-row">
              <Field label="二级类目">
                <CategorySelect tree={categoryTree} value={draft.category_id ?? ""} onChange={(id, name) => setDraft({ ...draft, category_id: id, category: name })} />
              </Field>
              <Field label="SPU 编码">
                <Input value={draft.sku ?? ""} onChange={(e) => setDraft({ ...draft, sku: e.target.value })} placeholder="留空自动生成" />
              </Field>
            </div>
            <div className="form-row">
              <Field label="基准价">
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={draft.price}
                  onChange={(e) => setDraft({ ...draft, price: Number(e.target.value) || 0 })}
                  required
                />
              </Field>
              <Field label="交付类型">
                <select
                  className="sb-input"
                  value={draft.delivery_type}
                  onChange={(e) => setDraft({ ...draft, delivery_type: e.target.value as "virtual" | "physical" })}
                >
                  {DELIVERY_TYPES.map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="商品描述">
              <Textarea value={draft.description ?? ""} onChange={(e) => setDraft({ ...draft, description: e.target.value })} />
            </Field>
            <div className="form-row">
              <Field label="主图地址">
                <Input value={draft.image_url ?? ""} onChange={(e) => setDraft({ ...draft, image_url: e.target.value })} placeholder="/mall/saas-pro.svg" />
              </Field>
              <Field label="图集地址（逗号分隔）">
                <Input
                  value={(draft.gallery ?? []).join(",")}
                  onChange={(e) => setDraft({ ...draft, gallery: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })}
                />
              </Field>
            </div>

            <Card title="规格与库存">
              <div className="sb-form">
                {(draft.skus ?? []).map((sku, index) => (
                  <div className="form-row" key={index}>
                    <Field label="规格文案">
                      <Input value={sku.spec_text} onChange={(e) => updateSku(index, { spec_text: e.target.value })} placeholder="如：红色 / L 码" />
                    </Field>
                    <Field label="规格编码">
                      <Input value={sku.code} onChange={(e) => updateSku(index, { code: e.target.value })} placeholder="留空自动生成" />
                    </Field>
                    <Field label="单价">
                      <Input
                        type="number"
                        step="0.01"
                        min="0"
                        value={sku.price}
                        onChange={(e) => updateSku(index, { price: Number(e.target.value) || 0 })}
                      />
                    </Field>
                    <Field label="库存">
                      <Input
                        type="number"
                        min="0"
                        value={sku.stock}
                        onChange={(e) => updateSku(index, { stock: Number(e.target.value) || 0 })}
                      />
                    </Field>
                  </div>
                ))}
                <Button
                  type="button"
                  variant="secondary"
                  onClick={() =>
                    setDraft((prev) => ({
                      ...prev,
                      skus: [...(prev.skus ?? []), { code: "", spec_text: "", price: prev.price, stock: 0 }],
                    }))
                  }
                >
                  添加规格
                </Button>
              </div>
            </Card>

            <Button type="submit" disabled={busy}>{busy ? "提交中…" : "创建商品"}</Button>
          </form>
        </Card>
      ) : null}

      <Card title="商品列表">
        <div className="filters">
          <Input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="搜索标题或 SPU 编码" />
          <Input value={category} onChange={(e) => setCategory(e.target.value)} placeholder="类目" />
        </div>
        <LoadingError loading={loading} error={error && products.length ? error : ""} />
        {loading ? (
          <Spinner label="正在加载商品…" />
        ) : products.length ? (
          <RecordTable
            items={products as unknown as Data[]}
            columns={[
              { key: "title", label: "标题" },
              { key: "category", label: "类目", render: (r) => r.category || "未分类" },
              { key: "price", label: "价格", render: (r) => `¥${Number(r.price ?? 0).toFixed(2)}` },
              { key: "stock", label: "总库存" },
              { key: "sales", label: "购买量", render: (r) => Number(r.sales ?? 0) },
              { key: "views", label: "浏览量", render: (r) => Number(r.views ?? 0) },
              {
                key: "status",
                label: "状态",
                render: (r) => <Badge tone={r.status === "on" ? "green" : r.status === "off" ? "red" : "default"}>{PRODUCT_STATUS[String(r.status)] ?? String(r.status)}</Badge>,
              },
              { key: "delivery_type", label: "交付", render: (r) => (r.delivery_type === "physical" ? "实物" : "虚拟") },
              {
                key: "actions",
                label: "商品操作",
                render: (r) => {
                  const product = r as unknown as MallProduct;
                  return (
                    <div className="filters">
                      <Button variant="secondary" disabled={busy} onClick={() => startEdit(product)}>编辑</Button>
                      <Button variant="danger" disabled={busy} onClick={() => void removeProduct(product)}>删除</Button>
                    </div>
                  );
                },
              },
            ]}
            onOpen={(row) => void openDetail(row as unknown as MallProduct)}
            openLabel="规格与库存"
          />
        ) : (
          <Empty>没有符合条件的商品</Empty>
        )}
      </Card>

      {detail ? (
        <Card
          title={`规格与库存 · ${detail.title}`}
          actions={
            <div className="filters">
              <Button variant="secondary" disabled={busy} onClick={() => startEdit(detail)}>编辑商品</Button>
              <Button variant="secondary" disabled={busy} onClick={() => void publish(detail, "on")}>上架</Button>
              <Button variant="secondary" disabled={busy} onClick={() => void publish(detail, "off")}>下架</Button>
              <Button variant="secondary" disabled={busy} onClick={() => void publish(detail, "draft")}>转草稿</Button>
              <Button variant="danger" disabled={busy} onClick={() => void removeProduct(detail)}>删除商品</Button>
            </div>
          }
        >
          <div className="filters">
            <span className="muted">浏览量 {detail.views ?? 0}</span>
            <span className="muted">购买量 {detail.sales ?? 0}</span>
            <span className="muted">总库存 {detail.stock ?? 0}</span>
          </div>
          {skus.length ? (
            <RecordTable
              items={skus as unknown as Data[]}
              columns={[
                { key: "code", label: "编码" },
                { key: "spec_text", label: "规格" },
                { key: "price", label: "单价", render: (r) => `¥${Number(r.price ?? 0).toFixed(2)}` },
                { key: "stock", label: "库存" },
                { key: "sold", label: "已售" },
                { key: "status", label: "状态" },
                {
                  key: "actions",
                  label: "操作",
                  render: (r) => {
                    const sku = r as unknown as MallSku;
                    return (
                      <div className="filters">
                        <Button variant="secondary" disabled={busy} onClick={() => startEditSku(sku)}>编辑</Button>
                        <Button variant="danger" disabled={busy} onClick={() => void removeSku(sku)}>删除</Button>
                      </div>
                    );
                  },
                },
              ]}
            />
          ) : (
            <Empty>该商品暂无规格记录</Empty>
          )}
          {skus.length ? (
            <div className="toolbar">
              {skus.map((sku) => (
                <div className="filters" key={sku.id}>
                  <span className="muted">
                    {sku.spec_text || sku.code}（{sku.stock}）
                  </span>
                  <Button variant="secondary" disabled={busy} onClick={() => void adjustStock(sku, -1)}>-1</Button>
                  <Button variant="secondary" disabled={busy} onClick={() => void adjustStock(sku, 1)}>+1</Button>
                  <Button variant="secondary" disabled={busy} onClick={() => void adjustStock(sku, 10)}>+10</Button>
                </div>
              ))}
            </div>
          ) : null}

          <Card title="新增规格">
            <form onSubmit={(e) => void submitSku(e)} className="sb-form">
              <div className="form-row">
                <Field label="规格文案">
                  <Input value={skuDraft.spec_text} onChange={(e) => setSkuDraft({ ...skuDraft, spec_text: e.target.value })} placeholder="如：红色 / L 码" />
                </Field>
                <Field label="规格编码">
                  <Input value={skuDraft.code} onChange={(e) => setSkuDraft({ ...skuDraft, code: e.target.value })} required />
                </Field>
              </div>
              <div className="form-row">
                <Field label="单价">
                  <Input
                    type="number"
                    step="0.01"
                    min="0"
                    value={skuDraft.price}
                    onChange={(e) => setSkuDraft({ ...skuDraft, price: Number(e.target.value) || 0 })}
                    required
                  />
                </Field>
                <Field label="库存">
                  <Input
                    type="number"
                    min="0"
                    value={skuDraft.stock}
                    onChange={(e) => setSkuDraft({ ...skuDraft, stock: Number(e.target.value) || 0 })}
                  />
                </Field>
              </div>
              <Button type="submit" disabled={busy}>{busy ? "提交中…" : "新增规格"}</Button>
            </form>
          </Card>
        </Card>
      ) : null}

      {editing ? (
        <Modal title={`编辑商品 · ${editing.title}`} onClose={() => setEditing(null)}>
          <form onSubmit={(e) => void submitEdit(e)} className="sb-form">
            <div className="form-row">
              <Field label="商品标题">
                <Input value={editDraft.title ?? ""} onChange={(e) => setEditDraft({ ...editDraft, title: e.target.value })} required />
              </Field>
              <Field label="副标题">
                <Input value={editDraft.subtitle ?? ""} onChange={(e) => setEditDraft({ ...editDraft, subtitle: e.target.value })} />
              </Field>
            </div>
            <div className="form-row">
              <Field label="二级类目">
                <CategorySelect tree={categoryTree} value={editDraft.category_id ?? ""} onChange={(id, name) => setEditDraft({ ...editDraft, category_id: id, category: name })} />
              </Field>
              <Field label="SPU 编码">
                <Input value={editDraft.sku ?? ""} onChange={(e) => setEditDraft({ ...editDraft, sku: e.target.value })} />
              </Field>
            </div>
            <div className="form-row">
              <Field label={editHasSku ? "基准价（由规格最低价决定）" : "基准价"}>
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={editDraft.price}
                  disabled={editHasSku}
                  onChange={(e) => setEditDraft({ ...editDraft, price: Number(e.target.value) || 0 })}
                  required
                />
              </Field>
              <Field label="交付类型">
                <select
                  className="sb-input"
                  value={editDraft.delivery_type}
                  onChange={(e) => setEditDraft({ ...editDraft, delivery_type: e.target.value as "virtual" | "physical" })}
                >
                  {DELIVERY_TYPES.map((item) => (
                    <option key={item.value} value={item.value}>{item.label}</option>
                  ))}
                </select>
              </Field>
            </div>
            <Field label="商品描述">
              <Textarea value={editDraft.description ?? ""} onChange={(e) => setEditDraft({ ...editDraft, description: e.target.value })} />
            </Field>
            <div className="form-row">
              <Field label="主图地址">
                <Input value={editDraft.image_url ?? ""} onChange={(e) => setEditDraft({ ...editDraft, image_url: e.target.value })} placeholder="/mall/saas-pro.svg" />
              </Field>
              <Field label="图集地址（逗号分隔，最多 9 张）">
                <Input
                  value={(editDraft.gallery ?? []).join(",")}
                  onChange={(e) => setEditDraft({ ...editDraft, gallery: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })}
                  placeholder="/mall/saas-pro.svg,/mall/keyboard.svg"
                />
              </Field>
            </div>
            <div className="filters">
              <Button type="submit" disabled={busy}>{busy ? "保存中…" : "保存修改"}</Button>
              <Button type="button" variant="secondary" onClick={() => setEditing(null)}>取消</Button>
            </div>
          </form>
        </Modal>
      ) : null}

      {editingSku ? (
        <Modal title={`编辑规格 · ${editingSku.code}`} onClose={() => setEditingSku(null)}>
          <form onSubmit={(e) => void submitSkuEdit(e)} className="sb-form">
            <div className="form-row">
              <Field label="规格编码">
                <Input value={skuEditDraft.code} onChange={(e) => setSkuEditDraft({ ...skuEditDraft, code: e.target.value })} required />
              </Field>
              <Field label="规格文案">
                <Input value={skuEditDraft.spec_text ?? ""} onChange={(e) => setSkuEditDraft({ ...skuEditDraft, spec_text: e.target.value })} />
              </Field>
            </div>
            <div className="form-row">
              <Field label="单价">
                <Input
                  type="number"
                  step="0.01"
                  min="0"
                  value={skuEditDraft.price}
                  onChange={(e) => setSkuEditDraft({ ...skuEditDraft, price: Number(e.target.value) || 0 })}
                  required
                />
              </Field>
              <Field label="库存">
                <Input
                  type="number"
                  min="0"
                  value={skuEditDraft.stock}
                  onChange={(e) => setSkuEditDraft({ ...skuEditDraft, stock: Number(e.target.value) || 0 })}
                />
              </Field>
            </div>
            <div className="filters">
              <Button type="submit" disabled={busy}>{busy ? "保存中…" : "保存修改"}</Button>
              <Button type="button" variant="secondary" onClick={() => setEditingSku(null)}>取消</Button>
            </div>
          </form>
        </Modal>
      ) : null}
    </Page>
  );
}

function CategorySelect({ tree, value, onChange }: { tree: MallCategoryNode[]; value: string; onChange: (id: string, name: string) => void }) {
  return (
    <select
      className="sb-input"
      value={value}
      onChange={(e) => {
        const id = e.target.value;
        const parent = tree.find((r) => r.id === id || r.children.some((c) => c.id === id));
        const child = parent?.children.find((c) => c.id === id);
        onChange(id, id ? (child?.name ?? parent?.name ?? "") : "");
      }}
    >
      <option value="">未分类</option>
      {tree.map((root) => (
        <optgroup key={root.id} label={root.name}>
          <option value={root.id}>{root.name}（全部）</option>
          {root.children.map((child) => (
            <option key={child.id} value={child.id}>{child.name}</option>
          ))}
        </optgroup>
      ))}
    </select>
  );
}
