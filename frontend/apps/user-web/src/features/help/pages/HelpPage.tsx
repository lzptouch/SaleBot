import { useCallback, useEffect, useState, type FormEvent } from "react";
import { Badge, Button, Card, Empty, Field, Input, Spinner } from "@salebot/ui";
import { api } from "@salebot/api-client";
import { ErrorMessage, SuccessMessage, errorText, type AnyRecord } from "../../../shared/message";

export default function HelpPage() {
  const [q, setQ] = useState("");
  const [items, setItems] = useState<AnyRecord[]>([]);
  const [total, setTotal] = useState(0);
  const [selected, setSelected] = useState<AnyRecord | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const load = useCallback(async (keyword = q) => {
    setLoading(true);
    setError("");
    try {
      const data = await api.get<{ items: AnyRecord[]; total: number }>(`/user/help/articles?q=${encodeURIComponent(keyword)}`);
      setItems(data.items ?? []);
      setTotal(data.total ?? 0);
    } catch (err) {
      setError(errorText(err, "帮助文章加载失败"));
    } finally {
      setLoading(false);
    }
  }, [q]);

  useEffect(() => { void load(""); }, []); // eslint-disable-line react-hooks/exhaustive-deps

  async function search(event: FormEvent) {
    event.preventDefault();
    setSelected(null);
    await load(q);
  }

  async function open(slug: string) {
    setError("");
    try {
      setSelected(await api.get<AnyRecord>(`/user/help/articles/${encodeURIComponent(slug)}`));
    } catch (err) {
      setError(errorText(err, "文章详情加载失败"));
    }
  }

  async function feedback(slug: string, helpful: boolean) {
    try {
      await api.post(`/user/help/articles/${encodeURIComponent(slug)}/feedback`, { helpful });
      setNotice(helpful ? "感谢反馈，很高兴帮到您" : "已收到反馈，我们会继续完善");
    } catch (err) {
      setError(errorText(err, "反馈提交失败"));
    }
  }

  return (
    <div>
      <div className="app-page-title">
        <div><h1>帮助中心</h1><p>搜索订单物流、退换货、套餐价格与转人工指引，快速自助解决问题。</p></div>
        <Badge tone="green">{total} 篇指南</Badge>
      </div>
      <ErrorMessage>{error}</ErrorMessage><SuccessMessage>{notice}</SuccessMessage>
      <Card title="搜索帮助文档">
        <form className="app-actions" onSubmit={search}>
          <Field label="关键词"><Input value={q} onChange={(e) => setQ(e.target.value)} placeholder="例如：物流、退货、价格" /></Field>
          <Button type="submit">搜索</Button>
          <Button type="button" variant="secondary" onClick={() => { setQ(""); void load(""); }}>全部文章</Button>
        </form>
      </Card>
      <div className="chat-layout">
        <Card title="文章列表">
          {loading ? <Spinner /> : <div className="conversation-list app-stack">
            {items.map((item) => <button type="button" key={item.id} className={`conversation-item ${selected?.slug === item.slug ? "active" : ""}`} onClick={() => void open(item.slug)}>
              <div className="conversation-item-top"><strong>{item.title}</strong><Badge>{item.category}</Badge></div>
              <p>{item.summary || "点击查看完整指引"}</p>
            </button>)}
            {!items.length && <Empty>未找到相关帮助文章，可转人工客服咨询</Empty>}
          </div>}
        </Card>
        <Card title={selected ? selected.title : "文章详情"}>
          {!selected ? <Empty>从左侧选择一篇文章查看详情</Empty> : <div className="app-stack">
            <div className="app-small app-muted">{selected.category} · 阅读 {selected.view_count} 次 · {selected.helpful_count} 人觉得有帮助</div>
            <p style={{ lineHeight: 1.9, whiteSpace: "pre-wrap" }}>{selected.content}</p>
            <div className="app-actions">
              <Button variant="secondary" onClick={() => void feedback(selected.slug, true)}>有帮助</Button>
              <Button variant="secondary" onClick={() => void feedback(selected.slug, false)}>没解决我的问题</Button>
            </div>
          </div>}
        </Card>
      </div>
    </div>
  );
}
