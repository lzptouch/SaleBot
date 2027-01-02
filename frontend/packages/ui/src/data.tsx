import { useCallback, useEffect, useState, type FormEvent, type ReactNode } from "react";
import { api } from "@salebot/api-client";
import type { Message } from "@salebot/types";
import { Badge, Button, Card, DataTable, Empty, Field, Input, Spinner, Textarea } from "./index";
import { statusText } from "./format";

export type Data = Record<string, any>;
export type Column = { key: string; label: string; render?: (row: Data) => ReactNode };
export type ActionField = {
  name: string;
  label: string;
  type?: "text" | "password" | "number" | "textarea" | "select";
  options?: { value: string; label: string }[];
  required?: boolean;
  placeholder?: string;
  initial?: string;
};

export function asItems<T = Data>(value: unknown): T[] {
  if (Array.isArray(value)) return value as T[];
  if (value && typeof value === "object" && Array.isArray((value as Data).items)) return (value as Data).items as T[];
  return [];
}

export function text(value: unknown, fallback = "—") {
  if (value === null || value === undefined || value === "") return fallback;
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

export function time(value: unknown) {
  if (!value) return "—";
  const date = new Date(String(value));
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("zh-CN");
}

export function useResource<T>(path: string) {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const reload = useCallback(async () => {
    setLoading(true);
    setError("");
    try { setData(await api.get<T>(path)); }
    catch (err) { setError(err instanceof Error ? err.message : "加载失败"); }
    finally { setLoading(false); }
  }, [path]);
  useEffect(() => { void reload(); }, [reload]);
  return { data, loading, error, reload };
}

export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const run = useCallback(async <T,>(operation: () => Promise<T>, success = "操作成功") => {
    setBusy(true);
    setError("");
    setMessage("");
    try {
      const result = await operation();
      setMessage(success);
      return result;
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作失败");
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, message, run, setError, setMessage };
}

export function Feedback({ error, message }: { error?: string; message?: string }) {
  return <>{error && <div className="notice error" role="alert">{error}</div>}{message && <div className="notice success" role="status">{message}</div>}</>;
}

export function Page({ title, description, children, actions }: { title: string; description?: string; children: ReactNode; actions?: ReactNode }) {
  return <><div className="page-head"><div><h1>{title}</h1>{description && <p>{description}</p>}</div><div className="actions">{actions}</div></div>{children}</>;
}

export function LoadingError({ loading, error }: { loading: boolean; error: string }) {
  if (loading) return <Spinner />;
  if (error) return <div className="notice error" role="alert">加载失败：{error}</div>;
  return null;
}

const STATUS_DANGER = new Set(["high", "critical", "rejected", "block", "blocked", "disabled", "failed", "revoked", "cancelled", "expired", "offline", "error"]);
const STATUS_WARNING = new Set(["pending", "medium", "urgent", "waiting", "processing", "running", "connecting", "degraded"]);
const STATUS_GOOD = new Set(["approved", "delivered", "completed", "resolved", "enabled", "pass", "published", "active", "online", "success", "settled", "ready", "connected", "paid", "accepted", "closed"]);
const STATUS_KEYS = new Set(["status", "state", "risk_level", "verdict"]);

const JSON_KEY_LABELS: Record<string, string> = {
  total: "总数", count: "数量", items: "条目", message: "说明", success: "是否成功",
  status: "状态", state: "状态", risk_level: "风险等级", verdict: "结论",
  enabled: "是否启用", active: "启用", online: "在线", name: "名称",
  created_at: "创建时间", updated_at: "更新时间", finished_at: "完成时间",
  started_at: "开始时间", account_id: "账号编号", candidate_id: "候选编号",
  order_id: "订单编号", order_no: "订单号", session_id: "会话编号",
  thread_id: "线程编号", ticket_id: "工单编号", image_id: "图像编号",
  score: "得分", rate: "比例", ratio: "比例", avg_csat: "平均满意度",
  users: "用户总数", agents: "客服坐席", reviewers: "审核员",
  service_sessions: "客服会话", active_sessions: "活跃会话",
  candidates: "销售候选", pending_candidates: "待审候选", open_tickets: "未结工单",
  auto_approved: "自动通过", auto_rate: "自动通过率", qa_total: "质检总数",
  qa_pass: "质检通过", qa_pass_rate: "质检通过率",
};

export function Status({ value }: { value: unknown }) {
  const status = String(value ?? "unknown");
  const key = status.toLowerCase();
  const danger = STATUS_DANGER.has(key) || value === 0;
  const warning = STATUS_WARNING.has(key);
  const good = STATUS_GOOD.has(key) || value === 1;
  return <Badge tone={danger ? "red" : warning ? "orange" : good ? "green" : "default"}>{statusText(status)}</Badge>;
}

function JsonScalar({ name, value }: { name: string; value: unknown }) {
  if (typeof value === "boolean") return <span className={`sb-json-bool ${value ? "is-true" : "is-false"}`}>{value ? "是" : "否"}</span>;
  if (value === null || value === undefined || value === "") return <span className="sb-json-null">—</span>;
  const text = String(value);
  if (typeof value === "string" && /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}/.test(value)) {
    return <time dateTime={value}>{time(value)}</time>;
  }
  if (STATUS_KEYS.has(name) && typeof value === "string") return <Status value={value} />;
  return <span>{text}</span>;
}

export function Json({ value, compact = false }: { value: unknown; compact?: boolean }) {
  if (value === null || value === undefined || value === "") return <Empty>暂无记录</Empty>;
  const wrapperClass = `sb-json${compact ? " sb-json-compact" : ""}`;
  if (Array.isArray(value)) {
    return (
      <div className={wrapperClass}>
        <div className="sb-json-array-summary"><strong>{value.length}</strong> 条记录</div>
        {value.length > 0 && (
          <details className="sb-json-details">
            <summary>查看原始 JSON</summary>
            <pre className="json-view">{JSON.stringify(value, null, 2)}</pre>
          </details>
        )}
      </div>
    );
  }
  if (typeof value === "object") {
    const entries = Object.entries(value as Data);
    const scalarEntries = entries.filter(([, item]) => item === null || item === undefined || ["string", "number", "boolean"].includes(typeof item));
    const nestedCount = entries.length - scalarEntries.length;
    return (
      <div className={wrapperClass}>
        {scalarEntries.length > 0 && (
          <dl className="sb-json-kv">
            {scalarEntries.map(([key, item]) => (
              <div className="sb-json-kv-item" key={key}>
                <dt title={key}>{JSON_KEY_LABELS[key] ?? key}</dt>
                <dd><JsonScalar name={key} value={item} /></dd>
              </div>
            ))}
          </dl>
        )}
        {nestedCount > 0 && <p className="sb-json-nested">另有 {nestedCount} 项嵌套数据</p>}
        {entries.length > 0 && (
          <details className="sb-json-details">
            <summary>查看原始 JSON</summary>
            <pre className="json-view">{JSON.stringify(value, null, 2)}</pre>
          </details>
        )}
      </div>
    );
  }
  return <pre className="json-view">{JSON.stringify(value, null, 2)}</pre>;
}

export function Messages({ items, empty = "暂无消息" }: { items?: Message[]; empty?: string }) {
  if (!items?.length) return <Empty>{empty}</Empty>;
  return <div className="message-list">{items.map((message, index) => <article className="message" key={message.id || message.msg_id || index}><div className="message-meta"><Badge>{text(message.sender_role || message.type, "系统")}</Badge><span>{time(message.created_at)}</span></div><p>{message.content}</p>{(message.cards ?? []).filter((card: Data) => card?.kind === "order" || card?.kind === "refund").map((card: Data, cardIndex: number) => <p key={`order-${cardIndex}`} className="muted">{card.kind === "refund" ? "退款" : "订单"} {text(card.order_no)} · {text(card.status_label || card.status)} · ¥{text(card.pay_amount, "0")}</p>)}{(message.cards ?? []).filter((card: Data) => card?.kind === "product").map((card: Data, cardIndex: number) => <p key={`product-${cardIndex}`} className="muted">商品：{text(card.title)} · ¥{text(card.price, "0")}{typeof card.stock === "number" ? ` · 库存 ${card.stock}` : ""}</p>)}{message.recalled && <span className="danger-text">已撤回</span>}</article>)}</div>;
}

export function RecordTable({ items, columns, onOpen, openLabel = "详情", actions }: { items: Data[]; columns: Column[]; onOpen?: (row: Data) => void; openLabel?: string; actions?: (row: Data) => ReactNode }) {
  const hasOps = Boolean(onOpen || actions);
  const headers = [...columns.map((c) => c.label), ...(hasOps ? ["操作"] : [])];
  return <DataTable headers={headers} rows={items.map((row) => [...columns.map((column) => <span className="cell-content">{column.render ? column.render(row) : text(row[column.key])}</span>), ...(hasOps ? [<span className="cell-content">{onOpen ? <Button variant="secondary" onClick={() => onOpen(row)}>{openLabel}</Button> : null}{actions ? actions(row) : null}</span>] : [])])} />;
}

export function ResourceCard({ title, path }: { title: string; path: string }) {
  const resource = useResource<unknown>(path);
  return <Card title={title} actions={<Button variant="secondary" onClick={() => void resource.reload()}>刷新</Button>}><LoadingError loading={resource.loading} error={resource.error} />{!resource.loading && !resource.error && <Json value={resource.data} />}</Card>;
}

export function ActionForm({ title, fields, submitLabel = "提交", onSubmit, onSuccess }: { title: string; fields: ActionField[]; submitLabel?: string; onSubmit: (values: Data) => Promise<unknown>; onSuccess?: (result: unknown) => void | Promise<void> }) {
  const [values, setValues] = useState<Data>(() => Object.fromEntries(fields.map((field) => [field.name, field.initial ?? ""])));
  const action = useAction();
  async function submit(event: FormEvent) {
    event.preventDefault();
    const result = await action.run(() => onSubmit(values));
    if (result !== undefined) {
      await onSuccess?.(result);
      setValues(Object.fromEntries(fields.map((field) => [field.name, field.initial ?? ""])));
    }
  }
  return <Card title={title}><Feedback error={action.error} message={action.message} /><form onSubmit={(e) => void submit(e)}>{fields.map((field) => <Field label={field.label} key={field.name}>{field.type === "textarea" ? <Textarea value={values[field.name]} placeholder={field.placeholder} required={field.required} onChange={(e) => setValues({ ...values, [field.name]: e.target.value })} /> : field.type === "select" ? <select className="sb-input" value={values[field.name]} required={field.required} onChange={(e) => setValues({ ...values, [field.name]: e.target.value })}>{field.options?.map((option) => <option value={option.value} key={option.value}>{option.label}</option>)}</select> : <Input type={field.type || "text"} value={values[field.name]} placeholder={field.placeholder} required={field.required} onChange={(e) => setValues({ ...values, [field.name]: e.target.value })} />}</Field>)}<Button type="submit" disabled={action.busy}>{action.busy ? "提交中…" : submitLabel}</Button></form></Card>;
}

export function DetailGrid({ data, keys }: { data: Data; keys: [string, string][] }) {
  return <dl className="detail-grid">{keys.map(([key, label]) => <div key={key}><dt>{label}</dt><dd>{text(data[key])}</dd></div>)}</dl>;
}
