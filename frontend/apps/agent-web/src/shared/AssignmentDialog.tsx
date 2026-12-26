import { useCallback, useEffect, useRef, useState } from "react";
import { Badge, Button } from "@salebot/ui";
import { api } from "@salebot/api-client";

export interface AssignmentNotice {
  taskId: string;
  refId: string;
  domain: string;
  intent: string;
  riskLevel: string;
  acceptDeadline?: string;
}

export function remainingSeconds(deadline?: string, now: number = Date.now(), fallbackSec = 60): number {
  const target = deadline ? Date.parse(deadline) : now + fallbackSec * 1000;
  if (Number.isNaN(target)) return fallbackSec;
  return Math.max(0, Math.ceil((target - now) / 1000));
}

export function AssignmentDialog() {
  const [queue, setQueue] = useState<AssignmentNotice[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = queue[0] ?? null;
  const [now, setNow] = useState(() => Date.now());
  const closingRef = useRef<Set<string>>(new Set());

  useEffect(() => {
    const onEvent = (raw: Event) => {
      const event = (raw as CustomEvent).detail as { type?: string; domain?: string; data?: Record<string, unknown> } | undefined;
      const data = event?.data;
      if (event?.type !== "agent.assigned" || data?.mode !== "confirm_accept" || !data.task_id) return;
      const notice: AssignmentNotice = {
        taskId: String(data.task_id),
        refId: String(data.ref_id ?? ""),
        domain: String(event.domain ?? "service"),
        intent: String(data.intent ?? "客户请求"),
        riskLevel: String(data.risk_level ?? "normal"),
        acceptDeadline: typeof data.accept_deadline === "string" ? data.accept_deadline : undefined,
      };
      setQueue((prev) => (prev.some((item) => item.taskId === notice.taskId) ? prev : [...prev, notice]));
    };
    window.addEventListener("salebot:agent-event", onEvent);
    return () => window.removeEventListener("salebot:agent-event", onEvent);
  }, []);

  const dismiss = useCallback((taskId: string) => {
    closingRef.current.delete(taskId);
    setQueue((prev) => prev.filter((item) => item.taskId !== taskId));
    setError("");
  }, []);

  const respond = useCallback(async (notice: AssignmentNotice, action: "accept" | "decline") => {
    if (closingRef.current.has(notice.taskId)) return;
    closingRef.current.add(notice.taskId);
    setBusy(true);
    setError("");
    try {
      await api.post(`/agent/tasks/${encodeURIComponent(notice.taskId)}/${action}`, {});
      dismiss(notice.taskId);
    } catch (err) {
      closingRef.current.delete(notice.taskId);
      setError(err instanceof Error ? err.message : "操作失败，请重试");
    } finally {
      setBusy(false);
    }
  }, [dismiss]);

  useEffect(() => {
    if (!current) return;
    const timer = window.setInterval(() => setNow(Date.now()), 250);
    return () => window.clearInterval(timer);
  }, [current?.taskId]);

  useEffect(() => {
    if (current && remainingSeconds(current.acceptDeadline, now) <= 0) {
      void respond(current, "decline");
    }
  }, [current, now, respond]);

  if (!current) return null;
  const left = remainingSeconds(current.acceptDeadline, now);

  return (
    <div className="assign-overlay" role="dialog" aria-modal="true" aria-label="新分配会话">
      <div className="sb-card assign-dialog">
        <div className="sb-card-head">
          <h2>新会话等待接单</h2>
          <Badge tone={current.riskLevel === "high" || current.riskLevel === "critical" ? "red" : "default"}>
            {current.riskLevel}
          </Badge>
        </div>
        <p className="app-muted">会话：<code>{current.refId}</code></p>
        <p>客户意图：{current.intent}</p>
        <div className={`assign-countdown ${left <= 5 ? "urgent" : ""}`}>{left}s</div>
        {error && <div className="sb-error" role="alert">{error}</div>}
        <div className="assign-actions">
          <Button variant="secondary" disabled={busy} onClick={() => void respond(current, "decline")}>拒接</Button>
          <Button disabled={busy} onClick={() => void respond(current, "accept")}>{busy ? "处理中…" : "接单"}</Button>
        </div>
      </div>
    </div>
  );
}

export default AssignmentDialog;
