import { useCallback, useEffect, useState } from "react";
import { Link, useLocation } from "react-router-dom";
import { ApiError } from "@salebot/api-client";
import { Badge, Button, Card, Empty, Spinner } from "@salebot/ui";
import { mallApi, type ContentActivityArea, type ContentArticle, type ContentHome, type ContentPolicy, type LiveRoom } from "../api";
import { MallToolbar } from "../components/MallToolbar";
import { ErrorMessage, errorText, formatTime } from "../../../shared/message";

type TabKey = "articles" | "activities" | "live" | "policies";
const TABS: Array<{ key: TabKey; label: string }> = [
  { key: "articles", label: "文章资讯" },
  { key: "activities", label: "活动专区" },
  { key: "live", label: "直播间" },
  { key: "policies", label: "服务政策" },
];

const POLICY_TABS = [
  { key: "service", label: "服务条款" },
  { key: "privacy", label: "隐私政策" },
  { key: "after_sale", label: "售后政策" },
] as const;

function tabFromPath(pathname: string): TabKey {
  if (pathname.includes("/mall/live")) return "live";
  if (pathname.includes("/mall/policy")) return "policies";
  return "articles";
}

function policyFromPath(pathname: string): "service" | "privacy" | "after_sale" | null {
  const match = pathname.match(/\/mall\/policy\/(service|privacy|after_sale)/);
  return match ? (match[1] as "service" | "privacy" | "after_sale") : null;
}

export default function MallContentPage() {
  const location = useLocation();
  const initialPolicy = policyFromPath(location.pathname);
  const [tab, setTab] = useState<TabKey>(tabFromPath(location.pathname));
  const [articles, setArticles] = useState<ContentArticle[]>([]);
  const [activities, setActivities] = useState<ContentActivityArea[]>([]);
  const [rooms, setRooms] = useState<LiveRoom[]>([]);
  const [home, setHome] = useState<ContentHome | null>(null);
  const [policy, setPolicy] = useState<ContentPolicy | null>(null);
  const [policyType, setPolicyType] = useState<"service" | "privacy" | "after_sale">(initialPolicy ?? "service");
  const [selectedArticle, setSelectedArticle] = useState<ContentArticle | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [a, act, live, content] = await Promise.all([
        mallApi.articles(),
        mallApi.activityAreas(),
        mallApi.liveRooms(),
        mallApi.contentHome(),
      ]);
      setArticles(a.items ?? []);
      setActivities(act.items ?? []);
      setRooms(live.items ?? []);
      setHome(content);
    } catch (err) {
      setError(errorText(err, "内容加载失败"));
    } finally {
      setLoading(false);
    }
  }, []);
  useEffect(() => { void load(); }, [load]);

  useEffect(() => {
    setTab(tabFromPath(location.pathname));
    const code = policyFromPath(location.pathname);
    if (code) setPolicyType(code);
  }, [location.pathname]);

  useEffect(() => {
    if (tab !== "policies") return;
    mallApi.policy(policyType)
      .then((data) => { setPolicy(data); setError(""); })
      .catch((err) => {
        setPolicy(null);
        // 未配置某类政策属于合法空态，展示「暂无政策内容」而不是红色报错
        if (err instanceof ApiError && err.status === 404) setError("");
        else setError(errorText(err, "政策加载失败"));
      });
  }, [tab, policyType]);

  function linkFor(item: { link_type: string; link_value: string }): string {
    if (item.link_type === "product") return `/mall/products/${item.link_value}`;
    if (item.link_type === "category") return `/mall?category_id=${encodeURIComponent(item.link_value)}`;
    return item.link_value || "/mall";
  }

  const decorationItems = home?.decorations.flatMap((item) => item.items) ?? [];

  return (
    <div className="app-stack">
      <MallToolbar />
      <div className="app-page-title">
        <div><h1>发现与内容</h1><p>浏览商城文章、活动专区、直播间与平台服务政策。</p></div>
      </div>
      <ErrorMessage>{error}</ErrorMessage>

      {decorationItems.length ? (
        <Card title="首页装修">
          <div className="mall-grid-3">
            {decorationItems.map((item) =>
              item.image_url ? (
                <Link key={item.id} to={linkFor(item)} className="mall-coupon-card">
                  <img src={item.image_url} alt={item.title || "装修模块"} style={{ width: 120, height: 80, objectFit: "cover", borderRadius: 12 }} />
                  <span className="app-list-main"><strong>{item.title || item.type}</strong></span>
                </Link>
              ) : (
                <div key={item.id} className="mall-coupon-card"><span className="app-list-main"><strong>{item.title || item.type}</strong></span></div>
              ),
            )}
          </div>
        </Card>
      ) : null}

      <div className="app-actions">
        {TABS.map((item) => (
          <Button key={item.key} variant={tab === item.key ? "primary" : "secondary"} onClick={() => { setTab(item.key); setSelectedArticle(null); }}>
            {item.label}
          </Button>
        ))}
        <Badge tone="blue">{home?.hot_searches?.length ?? 0} 个热搜词</Badge>
      </div>

      {loading ? <Spinner /> : tab === "articles" ? (
        <Card title="文章资讯" actions={selectedArticle ? <Button variant="secondary" onClick={() => setSelectedArticle(null)}>返回列表</Button> : undefined}>
          {selectedArticle ? (
            <div className="app-stack">
              <h2>{selectedArticle.title}</h2>
              <p className="app-small app-muted">{formatTime(selectedArticle.published_at)} · {selectedArticle.category}</p>
              {selectedArticle.cover_url ? <img src={selectedArticle.cover_url} alt={selectedArticle.title} style={{ maxWidth: "100%", borderRadius: 16 }} /> : null}
              <p style={{ whiteSpace: "pre-wrap" }}>{selectedArticle.content}</p>
            </div>
          ) : articles.length ? (
            <div className="app-list">
              {articles.map((article) => (
                <button type="button" key={article.id} className="app-list-item" onClick={() => setSelectedArticle(article)} style={{ textAlign: "left", background: "none", border: 0, cursor: "pointer" }}>
                  <span className="app-list-main">
                    <strong>{article.title}</strong>
                    <span className="app-small app-muted">{article.summary || article.content.slice(0, 80)} · {formatTime(article.published_at)}</span>
                  </span>
                  <Badge>{article.category}</Badge>
                </button>
              ))}
            </div>
          ) : <Empty>暂无文章</Empty>}
        </Card>
      ) : tab === "activities" ? (
        <div className="app-stack">
          {activities.length ? activities.map((area) => (
            <Card key={area.id} title={area.title} actions={area.active ? <Badge tone="green">进行中</Badge> : <Badge>未开始或已结束</Badge>}>
              <p className="app-muted">{area.subtitle} · {formatTime(area.starts_at)} ~ {formatTime(area.ends_at)}</p>
              <div className="mall-grid-3">
                {area.products.map((product) => (
                  <Link key={product.id} to={`/mall/products/${product.id}`} className="mall-coupon-card">
                    {product.image_url ? <img src={product.image_url} alt={product.title} style={{ width: 80, height: 80, objectFit: "cover", borderRadius: 12 }} /> : null}
                    <span className="app-list-main"><strong>{product.title}</strong><span className="app-small app-muted">¥{product.price.toFixed(2)}</span></span>
                  </Link>
                ))}
              </div>
            </Card>
          )) : <Empty>暂无活动专区</Empty>}
        </div>
      ) : tab === "live" ? (
        <div className="app-stack">
          {rooms.length ? rooms.map((room) => (
            <Card key={room.id} title={room.title} actions={<Badge tone="orange">{room.anchor_name || "主播"}</Badge>}>
              <p className="app-muted">直播时间 {formatTime(room.starts_at)} ~ {formatTime(room.ends_at)}</p>
              {room.room_url ? <p><a className="app-link" href={room.room_url} target="_blank" rel="noreferrer">打开直播间</a></p> : <p className="app-small app-muted">未配置外部直播间地址，当前展示直播商品列表。</p>}
              <div className="mall-grid-3">
                {room.products.map((product) => (
                  <Link key={product.id} to={`/mall/products/${product.id}`} className="mall-coupon-card"><span className="app-list-main"><strong>{product.title}</strong><span className="app-small app-muted">¥{product.price.toFixed(2)}</span></span></Link>
                ))}
              </div>
            </Card>
          )) : <Empty>暂无直播间</Empty>}
        </div>
      ) : (
        <Card title="服务政策">
          <div className="app-actions" style={{ marginBottom: 12 }}>
            {POLICY_TABS.map((item) => (
              <Button key={item.key} variant={policyType === item.key ? "primary" : "secondary"} onClick={() => setPolicyType(item.key)}>{item.label}</Button>
            ))}
          </div>
          {policy ? (
            <div className="app-stack">
              <h2>{policy.title}</h2>
              <p style={{ whiteSpace: "pre-wrap" }}>{policy.content}</p>
            </div>
          ) : <Empty>暂无政策内容</Empty>}
        </Card>
      )}
    </div>
  );
}
