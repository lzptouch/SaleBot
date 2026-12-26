import type { FormEvent, ReactNode } from "react";
import "./styles.css";

export function Button({ children, variant = "primary", ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: "primary" | "secondary" | "danger" }) {
  return <button className={`sb-button sb-button-${variant}`} {...props}>{children}</button>;
}

export function Input(props: React.InputHTMLAttributes<HTMLInputElement>) {
  return <input className="sb-input" {...props} />;
}

export function Textarea(props: React.TextareaHTMLAttributes<HTMLTextAreaElement>) {
  return <textarea className="sb-input sb-textarea" {...props} />;
}

export function Card({ children, title, actions }: { children: ReactNode; title?: ReactNode; actions?: ReactNode }) {
  return <section className="sb-card">{(title || actions) && <div className="sb-card-head"><h2>{title}</h2><div>{actions}</div></div>}{children}</section>;
}

export function Badge({ children, tone = "default" }: { children: ReactNode; tone?: string }) {
  return <span className={`sb-badge sb-badge-${tone}`}>{children}</span>;
}

export function Spinner({ label = "加载中…" }: { label?: string }) {
  return <div className="sb-center"><span className="sb-spinner" />{label}</div>;
}

export function Empty({ children = "暂无数据" }: { children?: ReactNode }) {
  return <div className="sb-empty">{children}</div>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return <label className="sb-field"><span>{label}</span>{children}</label>;
}

export function Modal({ title, children, onClose }: { title: string; children: ReactNode; onClose: () => void }) {
  return <div className="sb-modal-mask" onClick={onClose}><div className="sb-modal" onClick={(event) => event.stopPropagation()}><div className="sb-card-head"><h2>{title}</h2><Button variant="secondary" onClick={onClose}>关闭</Button></div>{children}</div></div>;
}

export function DataTable({ headers, rows }: { headers: string[]; rows: ReactNode[][] }) {
  return <div className="sb-table-wrap"><table className="sb-table"><thead><tr>{headers.map((header) => <th key={header}>{header}</th>)}</tr></thead><tbody>{rows.length ? rows.map((row, index) => <tr key={index}>{row.map((cell, cellIndex) => <td key={cellIndex}>{cell}</td>)}</tr>) : <tr><td colSpan={headers.length}><Empty /></td></tr>}</tbody></table></div>;
}

export function InlineForm({ onSubmit, children, submit = "提交" }: { onSubmit: () => void; children: ReactNode; submit?: string }) {
  function submitForm(event: FormEvent) {
    event.preventDefault();
    onSubmit();
  }
  return <form className="sb-form" onSubmit={submitForm}>{children}<Button type="submit">{submit}</Button></form>;
}
