import type { ReactNode } from "react";
import { Badge } from "./index";
import { statusText } from "./format";

export function StatusBadge({ value, statusNames }: { value?: string; statusNames?: Record<string, string> }) {
  const success = ["active", "accepted", "resolved", "closed", "online"].includes(value ?? "");
  const danger = ["cancelled", "critical", "urgent", "offline", "expired"].includes(value ?? "");
  return <Badge tone={success ? "green" : danger ? "red" : "default"}>{statusText(value, statusNames)}</Badge>;
}

export function ErrorMessage({ children }: { children?: ReactNode }) {
  return children ? <div className="sb-error" role="alert">{children}</div> : null;
}

export function SuccessMessage({ children }: { children?: ReactNode }) {
  return children ? <div className="app-success" role="status">{children}</div> : null;
}
