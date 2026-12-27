import { useCallback, useEffect, useState } from "react";
import {
  Badge,
  Button,
  Card,
  Feedback,
  Field,
  Input,
  Modal,
  Page,
  RecordTable,
  Spinner,
  Textarea,
  formatTime,
  type Data,
} from "@salebot/ui";
import type { MallBanner, MallCategoryNode, MallProduct } from "@salebot/types";
import { adminMallApi, type MallReview, type SeckillSession } from "../api";

type TabKey = "banners" | "categories" | "recommends" | "coupons" | "reviews" | "seckill" | "reconcile" | "refundAuto";
const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "banners", label: "轮播 Banner" },
  { key: "categories", label: "类目树" },
  { key: "recommends", label: "精选推荐池" },
  { key: "coupons", label: "优惠券与推送" },
  { key: "reviews", label: "评价审核" },
  { key: "seckill", label: "秒杀场次" },
  { key: "reconcile", label: "对账中心" },
  { key: "refundAuto", label: "退款自动化" },
];

export default function MallOperationsPage() {
  const [tab, setTab] = useState<TabKey>("banners");
  return (
    <Page title="商城运营与营销" description="配置首页轮播图、二级类目、精选推荐池，发放优惠券并推送大促活动。">
      <div className="sb-tabs">
        {TABS.map((item) => (
          <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>
            {item.label}
          </button>
        ))}
      </div>
      {tab === "banners" ? <BannerPanel /> : tab === "categories" ? <CategoryPanel /> : tab === "recommends" ? <RecommendPanel /> : tab === "coupons" ? <CouponPanel /> : tab === "reviews" ? <ReviewPanel /> : tab === "reconcile" ? <ReconcilePanel /> : tab === "refundAuto" ? <RefundAutoPanel /> : <SeckillPanel />}
      <PointsAndRemindPanel />
    </Page>
  );
}

function SeckillPanel() {
  const [items, setItems] = useState<SeckillSession[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({ title: "", starts_at: "", ends_at: "" });
  const [itemForms, setItemForms] = useState<Record<string, { sku_id: string; seckill_price: string; activity_stock: string }>>({});

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems((await adminMallApi.seckillSessions()).items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "秒杀场次加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function createSession() {
    if (!form.title || !form.starts_at || !form.ends_at) {
      setError("请填写场次标题与起止时间");
      return;
    }
    try {
      await adminMallApi.createSeckillSession({
        title: form.title,
        starts_at: new Date(form.starts_at).toISOString(),
        ends_at: new Date(form.ends_at).toISOString(),
      });
      setNotice("秒杀场次已创建");
      setForm({ title: "", starts_at: "", ends_at: "" });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "创建失败");
    }
  }

  async function toggleSession(session: SeckillSession) {
    try {
      await adminMallApi.updateSeckillSession(session.id, { status: session.status === "on" ? "off" : "on" });
      setNotice(session.status === "on" ? "场次已下线" : "场次已上线");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    }
  }

  async function addItem(sessionId: string) {
    const itemForm = itemForms[sessionId] ?? { sku_id: "", seckill_price: "", activity_stock: "" };
    if (!itemForm.sku_id || !itemForm.seckill_price) {
      setError("请填写规格 ID 与秒杀价");
      return;
    }
    try {
      await adminMallApi.addSeckillItem(sessionId, {
        sku_id: itemForm.sku_id.trim(),
        seckill_price: Number(itemForm.seckill_price),
        activity_stock: Number(itemForm.activity_stock || 0),
      });
      setNotice("秒杀商品已加入场次");
      setItemForms((current) => ({ ...current, [sessionId]: { sku_id: "", seckill_price: "", activity_stock: "" } }));
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "加入失败");
    }
  }

  async function removeItem(itemId: string) {
    try {
      await adminMallApi.removeSeckillItem(itemId);
      setNotice("秒杀商品已移除");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "移除失败");
    }
  }

  return (
    <Card title="秒杀场次管理" actions={<Button variant="secondary" onClick={() => void load()}>刷新</Button>}>
      <Feedback error={error} message={notice} />
      <div className="toolbar">
        <Field label="场次标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="例：元旦狂欢秒杀" /></Field>
        <Field label="开始时间"><Input type="datetime-local" value={form.starts_at} onChange={(e) => setForm({ ...form, starts_at: e.target.value })} /></Field>
        <Field label="结束时间"><Input type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></Field>
        <Button onClick={() => void createSession()}>创建场次</Button>
      </div>
      {loading ? <Spinner /> : (
        <div className="app-list">
          {items.map((session) => {
            const itemForm = itemForms[session.id] ?? { sku_id: "", seckill_price: "", activity_stock: "" };
            return (
              <div className="app-list-item" key={session.id} style={{ alignItems: "flex-start" }}>
                <div className="app-list-main">
                  <div>
                    <strong>{session.title}</strong>{" "}
                    <Badge tone={session.status === "on" ? "green" : "default"}>{session.status === "on" ? "上线" : "下线"}</Badge>{" "}
                    {session.live ? <Badge tone="red">进行中</Badge> : null}
                  </div>
                  <p className="muted">{formatTime(session.starts_at)} ~ {formatTime(session.ends_at)}</p>
                  {session.items.map((item) => (
                    <p className="muted" key={item.id}>
                      {item.product?.title ?? item.sku_id}（{item.sku?.spec_text || "默认"}）· 秒杀价 ¥{item.seckill_price.toFixed(2)} · 活动库存 {item.activity_stock} · 已抢 {item.sold}{" "}
                      {item.sold === 0 ? <Button variant="danger" onClick={() => void removeItem(item.id)}>移除</Button> : null}
                    </p>
                  ))}
                  <div className="toolbar" style={{ marginTop: 8 }}>
                    <Input value={itemForm.sku_id} onChange={(e) => setItemForms((c) => ({ ...c, [session.id]: { ...itemForm, sku_id: e.target.value } }))} placeholder="规格 ID（psku_...）" />
                    <Input value={itemForm.seckill_price} onChange={(e) => setItemForms((c) => ({ ...c, [session.id]: { ...itemForm, seckill_price: e.target.value } }))} placeholder="秒杀价" />
                    <Input value={itemForm.activity_stock} onChange={(e) => setItemForms((c) => ({ ...c, [session.id]: { ...itemForm, activity_stock: e.target.value } }))} placeholder="活动库存" />
                    <Button variant="secondary" onClick={() => void addItem(session.id)}>加入商品</Button>
                  </div>
                </div>
                <Button variant="secondary" onClick={() => void toggleSession(session)}>{session.status === "on" ? "下线" : "上线"}</Button>
              </div>
            );
          })}
          {!items.length ? <p className="muted">还没有秒杀场次</p> : null}
        </div>
      )}
    </Card>
  );
}

function ReviewPanel() {
  const [status, setStatus] = useState("");
  const [items, setItems] = useState<MallReview[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [replyFor, setReplyFor] = useState("");
  const [replyText, setReplyText] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems((await adminMallApi.reviews({ status, page_size: 50 })).items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "评价加载失败");
    } finally {
      setLoading(false);
    }
  }, [status]);
  useEffect(() => { void load(); }, [load]);

  async function moderate(id: string, action: "approve" | "hide" | "show", reply = "") {
    try {
      await adminMallApi.moderateReview(id, { action, reply });
      setNotice(action === "approve" ? "已通过审核" : action === "hide" ? "已隐藏" : "已恢复展示");
      setReplyFor("");
      setReplyText("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    }
  }

  const STATUS_LABELS: Record<string, string> = { visible: "展示中", pending: "待审核", hidden: "已隐藏" };
  return (
    <Card title="商品评价管理" actions={
      <div className="toolbar">
        <select className="sb-input" style={{ width: "auto" }} value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">全部</option>
          <option value="pending">待审核</option>
          <option value="visible">展示中</option>
          <option value="hidden">已隐藏</option>
        </select>
        <Button variant="secondary" onClick={() => void load()}>刷新</Button>
      </div>
    }>
      <Feedback error={error} message={notice} />
      {loading ? <Spinner /> : (
        <div className="app-list">
          {items.map((review) => (
            <div className="app-list-item" key={review.id} style={{ alignItems: "flex-start" }}>
              <div className="app-list-main">
                <div>
                  <Badge tone={review.rating >= 4 ? "green" : review.rating === 3 ? "default" : "red"}>{review.rating} 星</Badge>{" "}
                  <Badge>{STATUS_LABELS[review.status] ?? review.status}</Badge>{" "}
                  <span className="muted">商品 {review.product_id.slice(-6)} · {formatTime(review.created_at)}</span>
                </div>
                <p style={{ whiteSpace: "pre-wrap", marginTop: 6 }}>{review.content}</p>
                {review.reply ? <p className="muted">商家回复:{review.reply}</p> : null}
                {replyFor === review.id ? (
                  <div className="toolbar" style={{ marginTop: 8 }}>
                    <Input value={replyText} onChange={(e) => setReplyText(e.target.value)} placeholder="商家回复内容" />
                    <Button onClick={() => void moderate(review.id, "show", replyText)}>提交回复</Button>
                    <Button variant="secondary" onClick={() => setReplyFor("")}>取消</Button>
                  </div>
                ) : null}
              </div>
              <div className="toolbar">
                {review.status === "pending" ? <Button onClick={() => void moderate(review.id, "approve")}>通过</Button> : null}
                {review.status === "visible" ? <Button variant="secondary" onClick={() => void moderate(review.id, "hide")}>隐藏</Button> : null}
                {review.status === "hidden" ? <Button variant="secondary" onClick={() => void moderate(review.id, "show")}>恢复</Button> : null}
                <Button variant="secondary" onClick={() => { setReplyFor(replyFor === review.id ? "" : review.id); setReplyText(review.reply ?? ""); }}>回复</Button>
              </div>
            </div>
          ))}
          {!items.length ? <p className="muted">暂无评价记录</p> : null}
        </div>
      )}
    </Card>
  );
}

function BannerPanel() {
  const [items, setItems] = useState<MallBanner[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [editing, setEditing] = useState<Partial<MallBanner> | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      setItems((await adminMallApi.banners()).items ?? []);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Banner 加载失败");
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function save() {
    if (!editing?.title || !editing.image_url) {
      setError("标题与图片地址不能为空");
      return;
    }
    try {
      if (editing.id) await adminMallApi.updateBanner(editing.id, editing);
      else await adminMallApi.createBanner(editing);
      setNotice("Banner 已保存");
      setEditing(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  }

  return (
    <Card title="首页轮播图" actions={<Button onClick={() => setEditing({ title: "", image_url: "", link_type: "product", link_value: "", sort_order: items.length + 1, status: "on" })}>+ 新增 Banner</Button>}>
      <Feedback error={error} message={notice} />
      {loading ? <Spinner /> : (
        <RecordTable
          items={items as unknown as Data[]}
          columns={[
            { key: "image_url", label: "预览", render: (r) => <img src={String(r.image_url)} alt="" style={{ width: 120, height: 44, objectFit: "cover", borderRadius: 6 }} /> },
            { key: "title", label: "标题" },
            { key: "link_type", label: "跳转", render: (r) => `${r.link_type} → ${r.link_value || "—"}` },
            { key: "sort_order", label: "排序" },
            { key: "status", label: "状态", render: (r) => <Badge tone={r.status === "on" ? "green" : "default"}>{r.status === "on" ? "在线" : "停用"}</Badge> },
          ]}
          actions={(row) => (
            <div className="app-actions">
              <Button variant="secondary" onClick={() => setEditing(items.find((b) => b.id === row.id) ?? null)}>编辑</Button>
              <Button variant="danger" onClick={() => void adminMallApi.deleteBanner(String(row.id)).then(load)}>删除</Button>
            </div>
          )}
        />
      )}
      {editing ? (
        <Modal title={editing.id ? "编辑 Banner" : "新增 Banner"} onClose={() => setEditing(null)}>
          <Field label="标题"><Input value={editing.title ?? ""} onChange={(e) => setEditing({ ...editing, title: e.target.value })} /></Field>
          <Field label="图片地址"><Input value={editing.image_url ?? ""} onChange={(e) => setEditing({ ...editing, image_url: e.target.value })} placeholder="/mall/banner-sale.svg 或 https://..." /></Field>
          <div className="form-row">
            <Field label="跳转类型">
              <select className="sb-input" value={editing.link_type ?? "product"} onChange={(e) => setEditing({ ...editing, link_type: e.target.value as MallBanner["link_type"] })}>
                <option value="product">商品详情</option><option value="category">类目</option><option value="url">站内/外链</option><option value="activity">活动</option>
              </select>
            </Field>
            <Field label="跳转值"><Input value={editing.link_value ?? ""} onChange={(e) => setEditing({ ...editing, link_value: e.target.value })} placeholder="商品ID / SKU / URL" /></Field>
          </div>
          <div className="form-row">
            <Field label="排序"><Input type="number" value={editing.sort_order ?? 0} onChange={(e) => setEditing({ ...editing, sort_order: Number(e.target.value) })} /></Field>
            <Field label="状态">
              <select className="sb-input" value={editing.status ?? "on"} onChange={(e) => setEditing({ ...editing, status: e.target.value })}>
                <option value="on">上线</option><option value="off">停用</option>
              </select>
            </Field>
          </div>
          <div className="toolbar"><Button onClick={() => void save()}>保存</Button><Button variant="secondary" onClick={() => setEditing(null)}>取消</Button></div>
        </Modal>
      ) : null}
    </Card>
  );
}

function CategoryPanel() {
  const [tree, setTree] = useState<MallCategoryNode[]>([]);
  const [name, setName] = useState("");
  const [parentId, setParentId] = useState("");
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try { setTree((await adminMallApi.categoryTree()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "类目加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function add() {
    if (!name.trim()) return;
    try {
      await adminMallApi.createCategory({ name: name.trim(), parent_id: parentId });
      setName("");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "新增失败"); }
  }

  return (
    <Card title="二级类目树">
      {error ? <Feedback error={error} /> : null}
      <div className="toolbar" style={{ marginBottom: 14 }}>
        <Field label="父类目（留空为一级类目）">
          <select className="sb-input" value={parentId} onChange={(e) => setParentId(e.target.value)}>
            <option value="">一级类目</option>
            {tree.map((node) => <option key={node.id} value={node.id}>{node.name}</option>)}
          </select>
        </Field>
        <Field label="类目名称"><Input value={name} onChange={(e) => setName(e.target.value)} /></Field>
        <Button onClick={() => void add()}>新增类目</Button>
      </div>
      <div className="app-list">
        {tree.map((root) => (
          <div key={root.id} className="app-list-item">
            <div className="app-list-main">
              <strong>{root.name}（{root.product_count} 件商品）</strong>
              <p>{root.children.map((c) => `${c.name}(${c.product_count})`).join(" · ") || "暂无子类目"}</p>
            </div>
            <div className="app-actions">
              <Badge tone={root.status === "on" ? "green" : "default"}>{root.status === "on" ? "启用" : "停用"}</Badge>
              <Button variant="secondary" onClick={() => void adminMallApi.updateCategory(root.id, { status: root.status === "on" ? "off" : "on" }).then(load)}>切换状态</Button>
              <Button variant="danger" onClick={() => void adminMallApi.deleteCategory(root.id).then(load).catch((err) => setError(err.message))}>删除</Button>
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

function RecommendPanel() {
  const [products, setProducts] = useState<MallProduct[]>([]);
  const [selected, setSelected] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const load = useCallback(async () => {
    try {
      const [rec, list] = await Promise.all([adminMallApi.recommends(), adminMallApi.products({ page_size: 50 })]);
      setProducts(rec.items ?? []);
      if (!selected && list.items?.[0]) setSelected(list.items[0].id);
    } catch (err) { setError(err instanceof Error ? err.message : "加载失败"); }
  }, [selected]);
  useEffect(() => { void load(); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Card title="精选推荐池（featured）">
      <Feedback error={error} message={notice} />
      <div className="toolbar" style={{ marginBottom: 14 }}>
        <Field label="选择商品">
          <select className="sb-input" value={selected} onChange={(e) => setSelected(e.target.value)}>
            {products.map((p) => <option key={p.id} value={p.id}>{p.title}</option>)}
          </select>
        </Field>
        <Button onClick={() => void adminMallApi.saveRecommend({ pool: "featured", product_id: selected }).then(() => { setNotice("已加入推荐池"); void load(); }).catch((err) => setError(err.message))}>加入推荐</Button>
      </div>
      <div className="app-list">
        {products.map((p) => (
          <div key={p.id} className="app-list-item">
            <div className="app-list-main"><strong>{p.title}</strong><p>¥{p.price.toFixed(2)} · 销量 {p.sales}</p></div>
            <Badge tone="green">展示中</Badge>
          </div>
        ))}
      </div>
    </Card>
  );
}

function CouponPanel() {
  const [form, setForm] = useState({ title: "", type: "cash", threshold_amount: 200, discount_amount: 30, discount_rate: 0.9, total_quantity: 100, per_user_limit: 1, valid_type: "relative", valid_days: 30, ends_at: "" });
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [pushForm, setPushForm] = useState({ title: "", content: "", link: "/mall", account_ids: "" });

  async function create() {
    setError(""); setNotice("");
    try {
      const payload: Record<string, unknown> = { ...form };
      if (form.valid_type === "fixed" && !form.ends_at) {
        setError("固定有效期券需填写结束时间");
        return;
      }
      if (form.valid_type === "relative") delete payload.ends_at;
      const created = await adminMallApi.createCoupon(payload as Parameters<typeof adminMallApi.createCoupon>[0]);
      setNotice(`优惠券「${created.title}」创建成功，可立即定向发放`);
      setForm((f) => ({ ...f, title: "" }));
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }

  return (
    <>
      <Card title="新建优惠券模板">
        <Feedback error={error} message={notice} />
        <div className="form-row">
          <Field label="券名称"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} placeholder="如：新人满 200 减 30" /></Field>
          <Field label="类型">
            <select className="sb-input" value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}>
              <option value="cash">满减券</option><option value="discount">折扣券</option>
            </select>
          </Field>
        </div>
        <div className="form-row">
          <Field label="使用门槛（元，0 为无门槛）"><Input type="number" value={form.threshold_amount} onChange={(e) => setForm({ ...form, threshold_amount: Number(e.target.value) })} /></Field>
          {form.type === "cash" ? (
            <Field label="减免金额（元）"><Input type="number" value={form.discount_amount} onChange={(e) => setForm({ ...form, discount_amount: Number(e.target.value) })} /></Field>
          ) : (
            <Field label="折扣率（0.9 = 9 折）"><Input type="number" step="0.05" min="0.1" max="0.99" value={form.discount_rate} onChange={(e) => setForm({ ...form, discount_rate: Number(e.target.value) })} /></Field>
          )}
        </div>
        <div className="form-row">
          <Field label="发行总量（0 为不限量）"><Input type="number" value={form.total_quantity} onChange={(e) => setForm({ ...form, total_quantity: Number(e.target.value) })} /></Field>
          <Field label="每人限领"><Input type="number" min={1} value={form.per_user_limit} onChange={(e) => setForm({ ...form, per_user_limit: Number(e.target.value) })} /></Field>
        </div>
        <div className="form-row">
          <Field label="有效期类型">
            <select className="sb-input" value={form.valid_type} onChange={(e) => setForm({ ...form, valid_type: e.target.value })}>
              <option value="relative">领取后 N 天有效</option><option value="fixed">固定截止日期</option>
            </select>
          </Field>
          {form.valid_type === "relative" ? (
            <Field label="有效天数"><Input type="number" min={1} value={form.valid_days} onChange={(e) => setForm({ ...form, valid_days: Number(e.target.value) })} /></Field>
          ) : (
            <Field label="截止日期"><Input type="datetime-local" value={form.ends_at} onChange={(e) => setForm({ ...form, ends_at: e.target.value })} /></Field>
          )}
        </div>
        <div className="toolbar"><Button onClick={() => void create()}>创建优惠券</Button></div>
      </Card>

      <Card title="定向发券与大促推送">
        <p className="muted">创建券后可在下方输入券 ID 发放；留空账号列表则发放给全部用户。也可单独推送优惠大促消息到「优惠大促与销售」会话。</p>
        <GrantBox onError={setError} onNotice={setNotice} />
        <div className="toolbar" style={{ marginTop: 14 }}>
          <Field label="推送标题"><Input value={pushForm.title} onChange={(e) => setPushForm({ ...pushForm, title: e.target.value })} /></Field>
          <Field label="跳转链接"><Input value={pushForm.link} onChange={(e) => setPushForm({ ...pushForm, link: e.target.value })} /></Field>
        </div>
        <Field label="推送正文"><Textarea value={pushForm.content} onChange={(e) => setPushForm({ ...pushForm, content: e.target.value })} /></Field>
        <Field label="指定用户 ID（逗号分隔，留空为全量）"><Input value={pushForm.account_ids} onChange={(e) => setPushForm({ ...pushForm, account_ids: e.target.value })} /></Field>
        <div className="toolbar">
          <Button variant="secondary" onClick={() => void adminMallApi.pushCampaign({
            title: pushForm.title,
            content: pushForm.content,
            link: pushForm.link,
            account_ids: pushForm.account_ids.split(",").map((s) => s.trim()).filter(Boolean),
          }).then((r) => setNotice(`优惠推送成功，已送达 ${r.delivered} 位用户`)).catch((err) => setError(err.message))}>发送优惠推送</Button>
        </div>
        <p className="muted">最近操作时间：{formatTime(new Date().toISOString())}</p>
      </Card>
    </>
  );
}

function PointsAndRemindPanel() {
  const [pointsCfg, setPointsCfg] = useState({ earn_per_yuan: 1, points_per_yuan: 100, max_redeem_percent: 0.2, enabled: true });
  const [remindCfg, setRemindCfg] = useState({ cart_remind_enabled: true, repurchase_remind_enabled: true });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async () => {
    try {
      const [p, r] = await Promise.allSettled([adminMallApi.pointsConfig(), adminMallApi.remindConfig()]);
      if (p.status === "fulfilled") setPointsCfg(p.value);
      if (r.status === "fulfilled") setRemindCfg(r.value);
    } catch (err) {
      setError(err instanceof Error ? err.message : "配置加载失败");
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  async function savePoints() {
    try {
      await adminMallApi.savePointsConfig(pointsCfg);
      setNotice("积分配置已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  }

  async function saveRemind() {
    try {
      await adminMallApi.saveRemindConfig(remindCfg);
      setNotice("营销自动化开关已保存");
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  }

  return (
    <>
      <Card title="积分配置">
        <Feedback error={error} message={notice} />
        <div className="toolbar">
          <Field label="每元返积分"><Input type="number" min={0} value={pointsCfg.earn_per_yuan} onChange={(e) => setPointsCfg({ ...pointsCfg, earn_per_yuan: Number(e.target.value) })} /></Field>
          <Field label="积分抵现汇率（分/元）"><Input type="number" min={1} value={pointsCfg.points_per_yuan} onChange={(e) => setPointsCfg({ ...pointsCfg, points_per_yuan: Number(e.target.value) })} /></Field>
          <Field label="单笔抵现上限（0~1）"><Input type="number" min={0} max={1} step={0.05} value={pointsCfg.max_redeem_percent} onChange={(e) => setPointsCfg({ ...pointsCfg, max_redeem_percent: Number(e.target.value) })} /></Field>
          <label className="app-small" style={{ display: "flex", alignItems: "center", gap: 6, paddingTop: 22 }}>
            <input type="checkbox" checked={pointsCfg.enabled} onChange={(e) => setPointsCfg({ ...pointsCfg, enabled: e.target.checked })} /> 启用积分
          </label>
          <Button onClick={() => void savePoints()}>保存积分配置</Button>
        </div>
      </Card>
      <Card title="营销自动化开关">
        <div className="toolbar">
          <label className="app-small" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={remindCfg.cart_remind_enabled} onChange={(e) => setRemindCfg({ ...remindCfg, cart_remind_enabled: e.target.checked })} /> 加购未付款 30 分钟提醒
          </label>
          <label className="app-small" style={{ display: "flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={remindCfg.repurchase_remind_enabled} onChange={(e) => setRemindCfg({ ...remindCfg, repurchase_remind_enabled: e.target.checked })} /> 完成订单 30 天复购唤醒
          </label>
          <Button onClick={() => void saveRemind()}>保存开关</Button>
        </div>
        <p className="muted">提醒消息走「优惠大促与销售」会话，dedup_key 幂等（加购按天、复购按订单）。</p>
      </Card>
    </>
  );
}

function GrantBox({ onError, onNotice }: { onError: (msg: string) => void; onNotice: (msg: string) => void }) {
  const [couponId, setCouponId] = useState("");
  const [accounts, setAccounts] = useState("");
  return (
    <div className="toolbar">
      <Field label="优惠券 ID"><Input value={couponId} onChange={(e) => setCouponId(e.target.value)} placeholder="cpn_..." /></Field>
      <Field label="用户 ID（逗号分隔，留空全量）"><Input value={accounts} onChange={(e) => setAccounts(e.target.value)} /></Field>
      <Button onClick={() => void adminMallApi.grantCoupon(couponId, accounts.split(",").map((s) => s.trim()).filter(Boolean)).then((r) => onNotice(`发券成功：已发放 ${r.granted} 张并推送通知`)).catch((err) => onError(err.message))}>发放优惠券</Button>
    </div>
  );
}

function ReconcilePanel() {
  const [channel, setChannel] = useState("sandbox");
  const [raw, setRaw] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [diffs, setDiffs] = useState<Data[]>([]);
  const [loading, setLoading] = useState(false);

  async function loadDiffs() {
    const data = await adminMallApi.reconcileDiffs("pending");
    setDiffs(data.items as Data[]);
  }
  useEffect(() => { void loadDiffs().catch(() => undefined); }, []);

  async function doImport() {
    setMessage("");
    setError("");
    let records: unknown;
    try {
      records = JSON.parse(raw);
    } catch {
      setError("记录必须是 JSON 数组，如 [{\"txn_id\":\"T1\",\"order_no\":\"O1\",\"amount\":100,\"status\":\"success\"}]");
      return;
    }
    try {
      setLoading(true);
      const result = await adminMallApi.reconcileImport(channel, records as Data[]);
      setMessage(`导入 ${result.imported} 条：匹配 ${result.matched} · 新建差异 ${result.diffs_created} · 跳过 ${result.skipped}`);
      await loadDiffs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "导入失败");
    } finally {
      setLoading(false);
    }
  }

  async function resolve(row: Data, action: "resolve" | "ignore") {
    try {
      await adminMallApi.reconcileResolve(Number(row.id), action, action === "resolve" ? "人工核对一致" : "确认无需处理");
      setMessage(`差异单 ${row.id} 已${action === "resolve" ? "核销" : "忽略"}`);
      await loadDiffs();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
    }
  }

  return (
    <Card title="支付对账（W3-5）">
      <Feedback error={error} message={message} />
      <div style={{ display: "flex", gap: 8, marginBottom: 10, alignItems: "center" }}>
        <Input value={channel} onChange={(e) => setChannel(e.target.value)} style={{ width: 140 }} aria-label="对账渠道" />
        <Button disabled={loading || !raw.trim()} onClick={() => void doImport()}>导入对账记录</Button>
      </div>
      <Textarea value={raw} onChange={(e) => setRaw(e.target.value)} placeholder='[{"txn_id":"T1","order_no":"O1","amount":100,"status":"success"}]' style={{ minHeight: 90 }} aria-label="对账记录 JSON" />
      <h3 style={{ margin: "12px 0 6px", fontSize: 14 }}>待处理差异（{diffs.length}）</h3>
      {!diffs.length && <p className="app-small app-muted">暂无待处理差异单。</p>}
      {!!diffs.length && (
        <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
          {diffs.slice(0, 20).map((row) => (
            <div key={String(row.id)} style={{ border: "1px solid #e2e8f0", borderRadius: 8, padding: "8px 10px" }}>
              <div className="app-small">
                <Badge tone={row.diff_type === "missing_local" ? "red" : "default"}>{String(row.diff_type)}</Badge>
                <span className="app-muted"> · {String(row.channel)} · {String(row.txn_id)} · {String(row.detail)}{row.created_at ? ` · ${formatTime(row.created_at)}` : ""}</span>
              </div>
              <div className="app-actions" style={{ marginTop: 6 }}>
                <Button variant="secondary" onClick={() => void resolve(row, "resolve")}>核销</Button>
                <Button variant="secondary" onClick={() => void resolve(row, "ignore")}>忽略</Button>
              </div>
            </div>
          ))}
        </div>
      )}
    </Card>
  );
}

function RefundAutoPanel() {
  const [enabled, setEnabled] = useState(false);
  const [maxAmount, setMaxAmount] = useState("50");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loaded, setLoaded] = useState(false);

  useEffect(() => {
    adminMallApi.refundAutoRule().then((rule) => {
      setEnabled(Boolean(rule.enabled));
      setMaxAmount(String(rule.max_amount));
      setLoaded(true);
    }).catch(() => setLoaded(true));
  }, []);

  async function save() {
    setMessage("");
    setError("");
    try {
      const rule = await adminMallApi.saveRefundAutoRule({ enabled, max_amount: Number(maxAmount) || 0 });
      setMessage(`已保存：${rule.enabled ? "开启" : "关闭"} · 阈值 ¥${rule.max_amount}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存失败");
    }
  }

  return (
    <Card title="退款自动审批规则（W3-6）">
      <Feedback error={error} message={message} />
      {!loaded && <Spinner />}
      {loaded && (
        <div style={{ display: "flex", flexDirection: "column", gap: 10, maxWidth: 420 }}>
          <Field label="自动审批开关">
            <label style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} aria-label="自动审批开关" />
              <span className="app-small">{enabled ? "已开启：满足条件的售后单自动审批并执行" : "已关闭：全部售后单走人工审核"}</span>
            </label>
          </Field>
          <Field label="金额阈值（元，仅退款、已支付订单生效）">
            <Input value={maxAmount} onChange={(e) => setMaxAmount(e.target.value)} aria-label="金额阈值" />
          </Field>
          <div><Button onClick={() => void save()}>保存规则</Button></div>
        </div>
      )}
    </Card>
  );
}
