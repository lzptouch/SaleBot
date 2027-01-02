import { API_BASE_URL } from "./config";

export function formatPrice(value: number | string | null | undefined): string {
  const amount = Number(value ?? 0);
  if (!Number.isFinite(amount)) return "¥0.00";
  return `¥${amount.toFixed(2)}`;
}

export function formatCount(value: number | string | null | undefined): string {
  const count = Number(value ?? 0);
  if (count >= 10000) return `${(count / 10000).toFixed(1)}万`;
  return String(Number.isFinite(count) ? count : 0);
}

export function resolveAssetUrl(value: string | null | undefined): string {
  const raw = String(value || "").trim();
  if (!raw) return "";
  if (/^https?:\/\//i.test(raw) || raw.startsWith("data:") || raw.startsWith("//")) return raw;
  return `${API_BASE_URL}/${raw.replace(/^\/+/, "")}`;
}
