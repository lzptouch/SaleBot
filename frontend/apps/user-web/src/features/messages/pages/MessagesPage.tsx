import { useCallback, useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Badge, Button, Card, Empty, Input, Spinner } from "@salebot/ui";
import type { HotProductBoard, ServiceSession, UserMessage } from "@salebot/types";
import SalesConversation from "../../../shared/conversations/SalesConversation";
import ServiceConversation from "../../../shared/conversations/ServiceConversation";
import { formatTime } from "../../../shared/message";
import { useUserRealtime } from "../../../shared/realtime/UserRealtimeProvider";
import { messagesApi } from "../api";

type TabKey = "system" | "promotion" | "service";

function normalizeTab(raw: string | null): TabKey {
  if (raw === "sales") return "promotion";
  if (raw === "service") return "service";
  if (raw === "promotion") return "promotion";
  return "system";
}

export default function MessagesPage() {
  const [params, setParams] = useSearchParams();
  const { summary, status, refreshSummary, subscribe } = useUserRealtime();

  const tab = normalizeTab(params.get("tab"));
  const view = params.get("view") === "campaigns" ? "campaigns" : "sales";
  const sessionId = params.get("session_id") ?? "";
  const [keyword, setKeyword] = useState("");
  const [sessions, setSessions] = useState<ServiceSession[]>([]);
  const [creating, setCreating] = useState(false);

  const loadSessions = useCallback(async () => {
    try {
      setSessions(await messagesApi.serviceSessions());
    } catch {
      // 会话列表失败不阻塞消息面板
    }
  }, []);

  useEffect(() => { void loadSessions(); }, [loadSessions]);

  // 兼容旧链接 /messages?tab=sales
  useEffect(() => {
    if (params.get("tab") === "sales") {
      setParams({ tab: "promotion", view: "sales" }, { replace: true });
    }
  }, [params, setParams]);

  useEffect(() => {
    return subscribe((event) => {
      if (event.type === "message.final" && event.domain === "service") void loadSessions();
      if (event.type === "session.closed" || event.type === "handoff.updated") void loadSessions();
    });
  }, [subscribe, loadSessions]);

  function selectTab(nextTab: TabKey, nextView?: "campaigns" | "sales", nextSessionId?: string) {
    const next: Record<string, string> = { tab: nextTab };
    if (nextTab === "promotion") next.view = nextView ?? view;
    if (nextTab === "service" && nextSessionId) next.session_id = nextSessionId;
    setParams(next);
  }

  async function createAfterSales() {
    setCreating(true);
    try {
      const session = await messagesApi.createServiceSession();
      await loadSessions();
      await refreshSummary();
      selectTab("service", undefined, session.id);
    } catch {
      // 黑名单等错误由会话面板提示
    } finally {
      setCreating(false);
    }
  }

  const filteredSessions = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return sessions;
    return sessions.filter((s) => s.id.toLowerCase().includes(q) || (s.last_message ?? "").toLowerCase().includes(q));
  }, [sessions, keyword]);

  const promotionUnread = summary?.promotion_total_unread ?? 0;
  const serviceUnread = summary?.service_unread ?? 0;

  return (
    <div className="app-stack">
      <div className="app-page-title">
        <div>
          <h1>消息中心</h1>
          <p>系统通知、优惠活动与专属销售顾问、售后客服，三类会话统一入口。</p>
        </div>
        <Badge tone={status === "online" ? "green" : "default"}>{status === "online" ? "实时连接正常" : "正在连接…"}</Badge>
      </div>

      <div className="msg-center">
        <aside className="sb-card msg-sidebar">
          <div className="msg-search">
            <Input value={keyword} onChange={(e) => setKeyword(e.target.value)} placeholder="搜索会话或消息内容" aria-label="搜索会话" />
          </div>

          <div className="msg-section-label">系统通知</div>
          <button type="button" className={`msg-nav-item ${tab === "system" ? "active" : ""}`} onClick={() => selectTab("system")}>
            <span className="msg-nav-icon">📢</span>
            <div className="app-list-main">
              <div className="conversation-item-top">
                <strong>系统消息</strong>
                {(summary?.system_unread ?? 0) > 0 ? <Badge tone="orange">{summary!.system_unread}</Badge> : null}
              </div>
              <p>{summary?.previews.system?.last_text || "订单、发货、退款与平台公告"}</p>
            </div>
          </button>

          <div className="msg-section-label">营销与售前</div>
          <div className={`msg-nav-group ${tab === "promotion" ? "active-group" : ""}`}>
            <div className="msg-nav-item msg-nav-group-head">
              <span className="msg-nav-icon">🎁</span>
              <div className="app-list-main">
                <div className="conversation-item-top">
                  <strong>优惠大促与销售</strong>
                  {promotionUnread > 0 ? <Badge tone="orange">{promotionUnread}</Badge> : null}
                </div>
              </div>
            </div>
            <button type="button" className={`msg-nav-sub ${tab === "promotion" && view === "campaigns" ? "active" : ""}`} onClick={() => selectTab("promotion", "campaigns")}>
              <div className="app-list-main">
                <div className="conversation-item-top">
                  <span>优惠活动</span>
                  {(summary?.promotion_unread ?? 0) > 0 ? <Badge tone="orange">{summary!.promotion_unread}</Badge> : null}
                </div>
                <p>{summary?.previews.promotion?.last_text || "每日热销榜、优惠券与大促活动"}</p>
              </div>
            </button>
            <button type="button" className={`msg-nav-sub ${tab === "promotion" && view === "sales" ? "active" : ""}`} onClick={() => selectTab("promotion", "sales")}>
              <div className="app-list-main">
                <div className="conversation-item-top">
                  <span>专属销售顾问</span>
                  {(summary?.sales_unread ?? 0) > 0 ? <Badge tone="orange">{summary!.sales_unread}</Badge> : null}
                </div>
                <p>{summary?.previews.sales?.last_text || "咨询商品方案、报价与预约演示"}</p>
              </div>
            </button>
          </div>

          <div className="msg-section-label msg-section-row">
            <span>售后客服消息</span>
            <button type="button" className="msg-new-btn" disabled={creating} onClick={() => void createAfterSales()}>
              {creating ? "创建中…" : "+ 新建咨询"}
            </button>
          </div>
          {serviceUnread > 0 && !filteredSessions.length ? (
            <button type="button" className={`msg-nav-item ${tab === "service" ? "active" : ""}`} onClick={() => selectTab("service")}>
              <span className="msg-nav-icon">🎧</span>
              <div className="app-list-main">
                <div className="conversation-item-top"><strong>售后客服</strong><Badge tone="orange">{serviceUnread}</Badge></div>
              </div>
            </button>
          ) : null}
          <div className="msg-session-list">
            {filteredSessions.map((session) => (
              <button
                type="button"
                key={session.id}
                className={`msg-nav-sub ${tab === "service" && sessionId === session.id ? "active" : ""}`}
                onClick={() => selectTab("service", undefined, session.id)}
              >
                <div className="app-list-main">
                  <div className="conversation-item-top">
                    <span>售后会话 {session.id.slice(-6)}</span>
                    {(session.unread_count ?? 0) > 0 ? <Badge tone="orange">{session.unread_count}</Badge> : null}
                  </div>
                  <p>{session.last_message || (session.status === "closed" ? "会话已结束" : "智能客服为您服务")}</p>
                </div>
              </button>
            ))}
            {!filteredSessions.length && serviceUnread <= 0 ? (
              <button type="button" className={`msg-nav-item ${tab === "service" ? "active" : ""}`} onClick={() => selectTab("service")}>
                <span className="msg-nav-icon">🎧</span>
                <div className="app-list-main">
                  <strong>售后客服</strong>
                  <p>退款、物流与售后问题咨询</p>
                </div>
              </button>
            ) : null}
          </div>
        </aside>

        <section className="msg-content">
          {tab === "system" ? (
            <InboxPanel key="system" category="system" title="系统消息" keyword={keyword} onChanged={refreshSummary} />
          ) : tab === "promotion" && view === "campaigns" ? (
            <InboxPanel key="promotion" category="promotion" title="优惠活动" keyword={keyword} onChanged={refreshSummary} />
          ) : tab === "promotion" ? (
            <SalesConversation compact embedded onUnreadChange={refreshSummary} />
          ) : (
            <ServiceConversation compact embedded hideList initialSessionId={sessionId} onUnreadChange={refreshSummary} />
          )}
        </section>
      </div>
    </div>
  );
}

function InboxPanel({
  category,
  title,
  keyword,
  onChanged,
}: {
  category: "system" | "promotion";
  title: string;
  keyword: string;
  onChanged: () => Promise<void>;
}) {
  const [messages, setMessages] = useState<UserMessage[]>([]);
  const [board, setBoard] = useState<HotProductBoard | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [cursor, setCursor] = useState("");
  const [onlyUnread, setOnlyUnread] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const load = useCallback(async (reset = true) => {
    setLoading(true);
    setError("");
    try {
      const res = await messagesApi.list({ limit: 15, category, only_unread: onlyUnread, before: reset ? "" : cursor, paged: true });
      const items = Array.isArray(res) ? res : res.items ?? [];
      setMessages((prev) => (reset ? items : [...prev, ...items]));
      if (!Array.isArray(res)) {
        setHasMore(Boolean(res.has_more));
        setCursor(res.next_cursor ?? "");
      } else {
        setHasMore(false);
      }
      if (category === "promotion" && reset) {
        setBoard(await messagesApi.hotProducts().catch(() => null));
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "消息加载失败");
    } finally {
      setLoading(false);
    }
  }, [category, onlyUnread, cursor]);

  useEffect(() => { void load(true); }, [category, onlyUnread]); // eslint-disable-line react-hooks/exhaustive-deps

  const { subscribe } = useUserRealtime();
  useEffect(() => {
    return subscribe((event) => {
      if (event.type === "message.pushed" && (!event.data?.category || event.data.category === category)) {
        void load(true);
      }
    });
  }, [subscribe, category, load]);

  const filtered = useMemo(() => {
    const q = keyword.trim().toLowerCase();
    if (!q) return messages;
    return messages.filter((m) => m.title.toLowerCase().includes(q) || m.content.toLowerCase().includes(q));
  }, [messages, keyword]);

  async function markRead(item: UserMessage) {
    if (item.read) return;
    try {
      await messagesApi.markRead(item.id);
      setMessages((rows) => rows.map((row) => (row.id === item.id ? { ...row, read: true } : row)));
      await onChanged();
    } catch {
      // 单条已读失败不阻塞浏览
    }
  }

  async function readAll() {
    try {
      await messagesApi.readAll(category);
      setMessages((rows) => rows.map((row) => ({ ...row, read: true })));
      await onChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "标记已读失败");
    }
  }

  return (
    <Card
      title={title}
      actions={
        <div className="app-actions">
          <label className="app-small">
            <input type="checkbox" checked={onlyUnread} onChange={(e) => setOnlyUnread(e.target.checked)} /> 仅看未读
          </label>
          <Button variant="secondary" disabled={!messages.some((m) => !m.read)} onClick={() => void readAll()}>全部已读</Button>
        </div>
      }
    >
      {category === "promotion" && board?.items?.length ? (
        <div className="msg-hot-board">
          <div className="app-actions" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <strong>{board.fallback ? "累计热销榜" : "昨日热销榜"}</strong>
            <Badge tone="orange">{board.items.length} 件</Badge>
          </div>
          <div className="mall-hot-strip">
            {board.items.map((item, index) => (
              <Link to={`/mall/products/${item.product_id}`} key={item.product_id} className="mall-hot-item">
                <span className="mall-hot-rank">{index + 1}</span>
                {item.image_url ? <img src={item.image_url} alt={item.title} /> : <div className="mall-thumb-placeholder" />}
                <div className="app-list-main">
                  <strong>{item.title}</strong>
                  <p>已售 {item.sold}</p>
                  <span className="app-price-sm">¥{Number(item.price ?? 0).toFixed(2)}</span>
                </div>
              </Link>
            ))}
          </div>
        </div>
      ) : null}

      {error ? <div className="sb-error">{error}</div> : null}
      {loading && !messages.length ? (
        <Spinner label="正在加载消息…" />
      ) : filtered.length ? (
        <div className="app-list">
          {filtered.map((item) => {
            const payload = (item.payload ?? {}) as Record<string, any>;
            const orderId = payload.order_id as string | undefined;
            const campaignLink = payload.link as string | undefined;
            return (
              <div className={`msg-bubble-card ${item.read ? "" : "unread"}`} key={item.id} onClick={() => void markRead(item)}>
                <div className="conversation-item-top">
                  <div className="app-actions">
                    {!item.read ? <span className="msg-unread-dot" /> : null}
                    <strong>{item.title || "系统消息"}</strong>
                    <Badge tone={category === "system" ? "blue" : "orange"}>{item.kind}</Badge>
                  </div>
                  <span className="app-small app-muted">{formatTime(item.published_at ?? item.created_at)}</span>
                </div>
                <p className="msg-bubble-text">{item.content}</p>
                <div className="app-actions">
                  {orderId ? <Link className="app-link app-small" to={`/mall/orders/${orderId}`}>查看订单详情 →</Link> : null}
                  {campaignLink ? <Link className="app-link app-small" to={campaignLink}>前往活动会场 →</Link> : null}
                  {item.kind === "coupon_granted" ? <Link className="app-link app-small" to="/mall/coupons">查看我的优惠券 →</Link> : null}
                  {item.read ? <span className="app-small app-muted">已读</span> : <Button variant="secondary" onClick={(e) => { e.stopPropagation(); void markRead(item); }}>标记已读</Button>}
                </div>
              </div>
            );
          })}
        </div>
      ) : (
        <Empty>{onlyUnread ? "没有未读消息" : "暂无消息"}</Empty>
      )}
      {hasMore ? (
        <div style={{ textAlign: "center", marginTop: 14 }}>
          <Button variant="secondary" disabled={loading} onClick={() => void load(false)}>{loading ? "加载中…" : "加载更多"}</Button>
        </div>
      ) : null}
    </Card>
  );
}
