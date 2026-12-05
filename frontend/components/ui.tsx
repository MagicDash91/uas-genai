import React from "react";

export function Card({ title, actions, children, className = "" }: {
  title?: React.ReactNode; actions?: React.ReactNode; children: React.ReactNode; className?: string;
}) {
  return (
    <section className={`rounded-xl border border-slate-200 bg-white ${className}`}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-3 border-b border-slate-100 px-4 py-3">
          <h2 className="text-sm font-semibold text-ink">{title}</h2>
          {actions}
        </header>
      )}
      <div className="p-4">{children}</div>
    </section>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: string; actions?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div>
        <h1 className="text-xl font-semibold tracking-tight text-ink">{title}</h1>
        {subtitle && <p className="mt-1 max-w-3xl text-sm text-ink-mute">{subtitle}</p>}
      </div>
      {actions}
    </div>
  );
}

export function Stat({ label, value, hint, tone = "default" }: {
  label: string; value: React.ReactNode; hint?: React.ReactNode; tone?: "default" | "bad" | "good" | "warn";
}) {
  const color = { default: "text-ink", bad: "text-rose-600", good: "text-emerald-600", warn: "text-amber-600" }[tone];
  return (
    <div className="rounded-xl border border-slate-200 bg-white px-4 py-3">
      <div className="text-xs font-medium uppercase tracking-wide text-ink-mute">{label}</div>
      <div className={`mt-1 text-2xl font-semibold tabular-nums ${color}`}>{value}</div>
      {hint && <div className="mt-0.5 text-xs text-ink-mute">{hint}</div>}
    </div>
  );
}

const BADGE = {
  slate: "bg-slate-100 text-slate-700",
  green: "bg-emerald-50 text-emerald-700 ring-emerald-200",
  red: "bg-rose-50 text-rose-700 ring-rose-200",
  amber: "bg-amber-50 text-amber-800 ring-amber-200",
  blue: "bg-sky-50 text-sky-700 ring-sky-200",
  violet: "bg-violet-50 text-violet-700 ring-violet-200",
  teal: "bg-cyan-50 text-cyan-800 ring-cyan-200",
};
export type Tone = keyof typeof BADGE;

export function Badge({ children, tone = "slate" }: { children: React.ReactNode; tone?: Tone }) {
  return (
    <span className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset ring-transparent ${BADGE[tone]}`}>
      {children}
    </span>
  );
}

export const ROUTE_TONE: Record<string, Tone> = { rag: "violet", sql: "blue", python: "teal", blocked: "red", safety: "red" };

export function Button({ children, onClick, disabled, variant = "primary", type = "button", className = "" }: {
  children: React.ReactNode; onClick?: () => void; disabled?: boolean; variant?: "primary" | "ghost" | "danger";
  type?: "button" | "submit"; className?: string;
}) {
  const v = {
    primary: "bg-brand text-white hover:bg-brand-dark disabled:bg-slate-300",
    ghost: "border border-slate-200 bg-white text-ink hover:bg-slate-50 disabled:text-slate-400",
    danger: "border border-rose-200 bg-white text-rose-700 hover:bg-rose-50",
  }[variant];
  return (
    <button type={type} onClick={onClick} disabled={disabled}
      className={`inline-flex items-center justify-center gap-2 rounded-lg px-3.5 py-2 text-sm font-medium transition disabled:cursor-not-allowed ${v} ${className}`}>
      {children}
    </button>
  );
}

export function Spinner({ className = "h-4 w-4" }: { className?: string }) {
  return <span className={`inline-block animate-spin rounded-full border-2 border-current border-r-transparent ${className}`} />;
}

export function ErrorBox({ error }: { error?: string | null }) {
  if (!error) return null;
  return <div className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{error}</div>;
}

export function DataTable({ columns, rows, max = 50 }: { columns: string[]; rows: any[][]; max?: number }) {
  if (!columns?.length) return null;
  return (
    <div className="scroll-thin max-h-80 overflow-auto rounded-lg border border-slate-200">
      <table className="w-full text-left text-xs">
        <thead className="sticky top-0 bg-slate-50">
          <tr>{columns.map((c) => <th key={c} className="px-2.5 py-1.5 font-semibold text-ink-soft">{c}</th>)}</tr>
        </thead>
        <tbody>
          {rows.slice(0, max).map((r, i) => (
            <tr key={i} className="border-t border-slate-100">
              {r.map((v, j) => <td key={j} className="whitespace-nowrap px-2.5 py-1.5 tabular-nums text-ink-soft">{String(v ?? "")}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function Details({ summary, children, open = false }: { summary: React.ReactNode; children: React.ReactNode; open?: boolean }) {
  return (
    <details open={open} className="group rounded-lg border border-slate-200 bg-slate-50/50">
      <summary className="cursor-pointer select-none px-3 py-2 text-xs font-medium text-ink-soft">{summary}</summary>
      <div className="border-t border-slate-200 p-3">{children}</div>
    </details>
  );
}

export function Code({ children }: { children: string }) {
  return (
    <pre className="scroll-thin max-h-72 overflow-auto rounded-lg bg-slate-900 p-3 font-mono text-[11.5px] leading-relaxed text-slate-100">
      {children}
    </pre>
  );
}

export function ScoreBar({ score, threshold }: { score: number | null; threshold?: number }) {
  const pct = score == null ? 0 : Math.round(score * 100);
  const pass = score != null && threshold != null && score >= threshold;
  return (
    <div className="flex items-center gap-2">
      <div className="relative h-1.5 w-20 rounded-full bg-slate-200">
        <div className={`absolute left-0 top-0 h-1.5 rounded-full ${pass ? "bg-emerald-500" : "bg-rose-500"}`} style={{ width: `${pct}%` }} />
        {threshold != null && <div className="absolute -top-0.5 h-2.5 w-px bg-slate-500" style={{ left: `${threshold * 100}%` }} />}
      </div>
      <span className="w-9 text-right font-mono text-[11px] tabular-nums text-ink-soft">{score == null ? "err" : score.toFixed(2)}</span>
    </div>
  );
}
