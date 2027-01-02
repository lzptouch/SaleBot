import { useCallback, useEffect, useState } from "react";
import { Badge, Button, Card, Field, Input, Page, Textarea, statusText } from "@salebot/ui";
import {
  adminMallApi,
  type MallContentArticle,
  type MallContentActivityArea,
  type MallContentBrand,
  type MallContentDecoration,
  type MallContentFile,
  type MallContentPolicy,
  type MallContentSupplier,
  type MallLiveRoom,
} from "../api";

type TabKey = "articles" | "brands" | "suppliers" | "activities" | "policies" | "decorations" | "ads" | "live" | "files";
const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "articles", label: "文章" },
  { key: "brands", label: "品牌" },
  { key: "suppliers", label: "供应商" },
  { key: "activities", label: "活动专区" },
  { key: "policies", label: "服务政策" },
  { key: "decorations", label: "首页装修" },
  { key: "ads", label: "广告位" },
  { key: "live", label: "直播" },
  { key: "files", label: "文件" },
];

export default function MallContentPage() {
  const [tab, setTab] = useState<TabKey>("articles");
  return (
    <Page title="商城内容与装修" description="维护文章、品牌、首页装修模块、直播间与通用文件。">
      <div className="sb-tabs">
        {TABS.map((item) => (
          <button type="button" key={item.key} className={tab === item.key ? "active" : ""} onClick={() => setTab(item.key)}>
            {item.label}
          </button>
        ))}
      </div>
      {tab === "articles" ? <ArticlePanel /> : tab === "brands" ? <BrandPanel /> : tab === "suppliers" ? <SupplierPanel /> : tab === "activities" ? <ActivityPanel /> : tab === "policies" ? <PolicyPanel /> : tab === "decorations" ? <DecorationPanel /> : tab === "ads" ? <AdPanel /> : tab === "live" ? <LivePanel /> : <FilePanel />}
    </Page>
  );
}

function Feedback({ error, notice }: { error: string; notice: string }) {
  return <>{error ? <p className="app-error">{error}</p> : null}{notice ? <p className="app-success">{notice}</p> : null}</>;
}

function ArticlePanel() {
  const [items, setItems] = useState<MallContentArticle[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [form, setForm] = useState({ title: "", category: "news", summary: "", content: "", status: "published" });
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentArticles()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "文章加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    if (!form.title || !form.content) { setError("请填写标题与正文"); return; }
    setError(""); setNotice("");
    try {
      await adminMallApi.createContentArticle(form);
      setNotice("文章已保存");
      setForm({ ...form, title: "", summary: "", content: "" });
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }
  async function toggle(item: MallContentArticle) {
    try {
      await adminMallApi.updateContentArticle(item.id, { status: item.status === "published" ? "offline" : "published" });
      setNotice(item.status === "published" ? "文章已下线" : "文章已发布");
      await load();
    } catch (err) { setError(err instanceof Error ? err.message : "更新失败"); }
  }
  async function remove(id: string) {
    try { await adminMallApi.deleteContentArticle(id); setNotice("文章已删除"); await load(); } catch (err) { setError(err instanceof Error ? err.message : "删除失败"); }
  }
  return (
    <Card title="文章管理">
      <Feedback error={error} notice={notice} />
      <div className="toolbar">
        <Field label="标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
        <Field label="分类"><Input value={form.category} onChange={(e) => setForm({ ...form, category: e.target.value })} /></Field>
        <Field label="摘要"><Input value={form.summary} onChange={(e) => setForm({ ...form, summary: e.target.value })} /></Field>
        <Field label="正文"><Textarea rows={2} value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} /></Field>
        <Button onClick={() => void create()}>新增文章</Button>
      </div>
      <div className="app-list">
        {items.map((item) => (
          <div className="app-list-item" key={item.id}>
            <div className="app-list-main"><strong>{item.title}</strong><p className="app-muted">{item.category} · {item.summary || "无摘要"}</p></div>
            <div className="app-actions"><Badge tone={item.status === "published" ? "green" : "default"}>{statusText(item.status)}</Badge><Button variant="secondary" onClick={() => void toggle(item)}>{item.status === "published" ? "下线" : "发布"}</Button><Button variant="danger" onClick={() => void remove(item.id)}>删除</Button></div>
          </div>
        ))}
      </div>
    </Card>
  );
}

function BrandPanel() {
  const [items, setItems] = useState<MallContentBrand[]>([]);
  const [name, setName] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentBrands()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "品牌加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    if (!name) { setError("请填写品牌名称"); return; }
    try { await adminMallApi.createContentBrand({ name }); setName(""); setNotice("品牌已创建"); setError(""); await load(); } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }
  return (
    <Card title="品牌管理">
      <Feedback error={error} notice={notice} />
      <div className="toolbar"><Input value={name} onChange={(e) => setName(e.target.value)} placeholder="品牌名称" /><Button onClick={() => void create()}>新增品牌</Button></div>
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.name}</strong><p className="app-muted">{item.description}</p></div><Badge tone={item.status === "on" ? "green" : "default"}>{statusText(item.status)}</Badge></div>)}</div>
    </Card>
  );
}

function SupplierPanel() {
  const [items, setItems] = useState<MallContentSupplier[]>([]);
  const [form, setForm] = useState({ name: "", contact: "", phone: "" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentSuppliers()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "供应商加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    if (!form.name) { setError("请填写供应商名称"); return; }
    try { await adminMallApi.createContentSupplier(form); setNotice("供应商已创建"); setError(""); setForm({ name: "", contact: "", phone: "" }); await load(); } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }
  return (
    <Card title="供应商">
      <Feedback error={error} notice={notice} />
      <div className="toolbar">
        <Field label="名称"><Input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></Field>
        <Field label="联系人"><Input value={form.contact} onChange={(e) => setForm({ ...form, contact: e.target.value })} /></Field>
        <Field label="电话"><Input value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })} /></Field>
        <Button onClick={() => void create()}>新增供应商</Button>
      </div>
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.name}</strong><p className="app-muted">{item.contact || "未填联系人"} · {item.phone || "未填电话"}</p></div><Badge tone={item.status === "on" ? "green" : "default"}>{statusText(item.status)}</Badge></div>)}</div>
    </Card>
  );
}

function ActivityPanel() {
  const [items, setItems] = useState<MallContentActivityArea[]>([]);
  const [form, setForm] = useState({ title: "", subtitle: "", product_ids: "" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentActivityAreas()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "活动加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    if (!form.title) { setError("请填写活动标题"); return; }
    try {
      await adminMallApi.createContentActivityArea({
        title: form.title,
        subtitle: form.subtitle,
        product_ids: form.product_ids.split(",").map((id) => id.trim()).filter(Boolean),
      });
      setNotice("活动专区已创建"); setError(""); setForm({ title: "", subtitle: "", product_ids: "" }); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }
  return (
    <Card title="活动专区">
      <Feedback error={error} notice={notice} />
      <div className="toolbar">
        <Field label="标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
        <Field label="副标题"><Input value={form.subtitle} onChange={(e) => setForm({ ...form, subtitle: e.target.value })} /></Field>
        <Field label="商品 ID（逗号分隔）"><Input value={form.product_ids} onChange={(e) => setForm({ ...form, product_ids: e.target.value })} /></Field>
        <Button onClick={() => void create()}>新增活动</Button>
      </div>
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.title}</strong><p className="app-muted">{item.subtitle || "无副标题"} · {item.products.length} 件商品</p></div><Button variant="danger" onClick={() => void adminMallApi.deleteContentActivityArea(item.id).then(load)}>删除</Button></div>)}</div>
    </Card>
  );
}

function PolicyPanel() {
  const [items, setItems] = useState<MallContentPolicy[]>([]);
  const [form, setForm] = useState({ type: "service", title: "", content: "" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentPolicies()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "政策加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function save() {
    if (!form.title || !form.content) { setError("请填写政策标题与正文"); return; }
    try { await adminMallApi.saveContentPolicy(form); setNotice("政策已保存"); setError(""); setForm({ ...form, title: "", content: "" }); await load(); } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }
  return (
    <Card title="服务政策">
      <Feedback error={error} notice={notice} />
      <div className="toolbar">
        <Field label="类型"><select className="sb-input" value={form.type} onChange={(e) => setForm({ ...form, type: e.target.value })}><option value="service">服务条款</option><option value="privacy">隐私政策</option><option value="after_sale">售后政策</option></select></Field>
        <Field label="标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
        <Button onClick={() => void save()}>保存政策</Button>
      </div>
      <Textarea rows={3} value={form.content} onChange={(e) => setForm({ ...form, content: e.target.value })} placeholder="政策正文" />
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.title}</strong><p className="app-muted">{item.type} · {item.status}</p></div></div>)}</div>
    </Card>
  );
}

function AdPanel() {
  const [positions, setPositions] = useState<Array<{ id: string; code: string; name: string; scene: string; status: string }>>([]);
  const [ads, setAds] = useState<Array<{ id: string; name: string; position_name: string; image_url: string; status: string }>>([]);
  const [positionForm, setPositionForm] = useState({ code: "", name: "", scene: "home" });
  const [adForm, setAdForm] = useState({ position_id: "", name: "", image_url: "" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try {
      const [p, a] = await Promise.all([adminMallApi.contentAdPositions(), adminMallApi.contentAds()]);
      setPositions(p.items ?? []);
      setAds(a.items ?? []);
      setAdForm((current) => ({ ...current, position_id: current.position_id || p.items?.[0]?.id || "" }));
    } catch (err) { setError(err instanceof Error ? err.message : "广告加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function createPosition() {
    if (!positionForm.code || !positionForm.name) { setError("请填写广告位编码与名称"); return; }
    try { await adminMallApi.createContentAdPosition(positionForm); setNotice("广告位已创建"); setError(""); setPositionForm({ ...positionForm, code: "", name: "" }); await load(); } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }
  async function createAd() {
    if (!adForm.position_id || !adForm.name || !adForm.image_url) { setError("请选择广告位并填写广告名称与图片"); return; }
    try { await adminMallApi.createContentAd(adForm); setNotice("广告已创建"); setError(""); setAdForm({ ...adForm, name: "", image_url: "" }); await load(); } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }
  return (
    <Card title="广告位与广告">
      <Feedback error={error} notice={notice} />
      <div className="toolbar">
        <Field label="广告位编码"><Input value={positionForm.code} onChange={(e) => setPositionForm({ ...positionForm, code: e.target.value })} placeholder="home_banner" /></Field>
        <Field label="广告位名称"><Input value={positionForm.name} onChange={(e) => setPositionForm({ ...positionForm, name: e.target.value })} /></Field>
        <Button onClick={() => void createPosition()}>新增广告位</Button>
      </div>
      <div className="toolbar">
        <Field label="所属广告位"><select className="sb-input" value={adForm.position_id} onChange={(e) => setAdForm({ ...adForm, position_id: e.target.value })}>{positions.map((item) => <option key={item.id} value={item.id}>{item.name}</option>)}</select></Field>
        <Field label="广告名称"><Input value={adForm.name} onChange={(e) => setAdForm({ ...adForm, name: e.target.value })} /></Field>
        <Field label="图片地址"><Input value={adForm.image_url} onChange={(e) => setAdForm({ ...adForm, image_url: e.target.value })} /></Field>
        <Button onClick={() => void createAd()}>新增广告</Button>
      </div>
      <div className="app-list">
        {positions.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.name}</strong><p className="app-muted">{item.code} · {item.scene}</p></div><Badge tone={item.status === "on" ? "green" : "default"}>{statusText(item.status)}</Badge></div>)}
        {ads.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.name}</strong><p className="app-muted">{item.position_name} · {item.image_url}</p></div><Badge tone={item.status === "on" ? "green" : "default"}>{statusText(item.status)}</Badge></div>)}
      </div>
    </Card>
  );
}

function DecorationPanel() {
  const [items, setItems] = useState<MallContentDecoration[]>([]);
  const [title, setTitle] = useState("");
  const [json, setJson] = useState('[{"type":"banner","title":"横幅","image_url":"/mall/banner-sale.svg"}]');
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentDecorations()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "装修加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    let parsed: unknown;
    try { parsed = JSON.parse(json); } catch { setError("模块配置必须是合法 JSON 数组"); return; }
    if (!Array.isArray(parsed)) { setError("模块配置必须是数组"); return; }
    try { await adminMallApi.createContentDecoration({ title, scene: "home", items: parsed }); setNotice("装修配置已保存"); setError(""); setTitle(""); await load(); } catch (err) { setError(err instanceof Error ? err.message : "保存失败"); }
  }
  return (
    <Card title="首页装修">
      <Feedback error={error} notice={notice} />
      <div className="toolbar"><Field label="方案标题"><Input value={title} onChange={(e) => setTitle(e.target.value)} /></Field><Button onClick={() => void create()}>新增方案</Button></div>
      <Textarea rows={4} value={json} onChange={(e) => setJson(e.target.value)} placeholder='模块数组，例如 [{"type":"banner","title":"横幅","image_url":"/x.png"}]' />
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.title}</strong><p className="app-muted">场景 {item.scene} · {item.items.length} 个模块</p></div><Button variant="danger" onClick={() => void adminMallApi.deleteContentDecoration(item.id).then(load)}>删除</Button></div>)}</div>
    </Card>
  );
}

function LivePanel() {
  const [items, setItems] = useState<MallLiveRoom[]>([]);
  const [form, setForm] = useState({ title: "", anchor_name: "", cover_url: "", room_url: "", product_ids: "" });
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentLiveRooms()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "直播加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function create() {
    if (!form.title) { setError("请填写直播标题"); return; }
    try {
      await adminMallApi.createContentLiveRoom({ ...form, product_ids: form.product_ids.split(",").map((id) => id.trim()).filter(Boolean) });
      setNotice("直播间已创建"); setError(""); setForm({ ...form, title: "", product_ids: "" }); await load();
    } catch (err) { setError(err instanceof Error ? err.message : "创建失败"); }
  }
  return (
    <Card title="直播间">
      <Feedback error={error} notice={notice} />
      <div className="toolbar">
        <Field label="标题"><Input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} /></Field>
        <Field label="主播"><Input value={form.anchor_name} onChange={(e) => setForm({ ...form, anchor_name: e.target.value })} /></Field>
        <Field label="封面"><Input value={form.cover_url} onChange={(e) => setForm({ ...form, cover_url: e.target.value })} /></Field>
        <Field label="直播地址"><Input value={form.room_url} onChange={(e) => setForm({ ...form, room_url: e.target.value })} /></Field>
        <Field label="商品 ID（逗号分隔）"><Input value={form.product_ids} onChange={(e) => setForm({ ...form, product_ids: e.target.value })} /></Field>
        <Button onClick={() => void create()}>新增直播</Button>
      </div>
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.title}</strong><p className="app-muted">{item.anchor_name} · {item.room_url || "未配置地址"} · {item.products?.length ?? 0} 件商品</p></div><Button variant="danger" onClick={() => void adminMallApi.deleteContentLiveRoom(item.id).then(load)}>删除</Button></div>)}</div>
    </Card>
  );
}

function FilePanel() {
  const [items, setItems] = useState<MallContentFile[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const load = useCallback(async () => {
    try { setItems((await adminMallApi.contentFiles()).items ?? []); } catch (err) { setError(err instanceof Error ? err.message : "文件加载失败"); }
  }, []);
  useEffect(() => { void load(); }, [load]);
  async function upload(file: File | null) {
    if (!file) return;
    try { await adminMallApi.uploadContentFile(file); setNotice("文件已上传"); setError(""); await load(); } catch (err) { setError(err instanceof Error ? err.message : "上传失败"); }
  }
  return (
    <Card title="文件管理">
      <Feedback error={error} notice={notice} />
      <div className="toolbar"><input type="file" onChange={(e) => void upload(e.target.files?.[0] ?? null)} /></div>
      <div className="app-list">{items.map((item) => <div className="app-list-item" key={item.id}><div className="app-list-main"><strong>{item.filename}</strong><p className="app-muted">{item.mime} · {(item.size / 1024).toFixed(1)} KB</p></div><Button variant="danger" onClick={() => void adminMallApi.deleteContentFile(item.id).then(load)}>删除</Button></div>)}</div>
    </Card>
  );
}
