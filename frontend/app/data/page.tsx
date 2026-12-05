"use client";
import { useEffect, useMemo, useState } from "react";
import { StackedHistogram } from "@/components/Charts";
import { Badge, Card, ErrorBox, PageHeader, Spinner, Stat } from "@/components/ui";
import { getJSON, num, upload } from "@/lib/api";

const STATUS_TONE: Record<string, any> = { "high-risk": "red", watch: "amber", loyal: "green", normal: "slate" };

export default function Dataset() {
  const [p, setP] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dim, setDim] = useState("all");

  const load = () => getJSON("/api/dataset/profile").then(setP).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  const dims = useMemo(() => (p ? Array.from(new Set(p.segments.map((s: any) => s.dimension))) as string[] : []), [p]);
  const segs = p ? p.segments.filter((s: any) => dim === "all" || s.dimension === dim) : [];

  async function onUpload(f?: File) {
    if (!f) return;
    setBusy(true); setError(null);
    try { await upload("/api/dataset/upload", f); await load(); } catch (e: any) { setError(e.message); }
    setBusy(false);
  }

  return (
    <div>
      <PageHeader title="Dataset" subtitle="IBM Telco Customer Churn (7,043 customers). Profiling and the data-quality rules DQ-1…DQ-5 from the Data Dictionary run automatically, without an LLM."
        actions={<label className="cursor-pointer rounded-lg border border-slate-200 bg-white px-3.5 py-2 text-sm font-medium hover:bg-slate-50">
          {busy ? <Spinner /> : "Upload new CSV extract"}
          <input type="file" accept=".csv" className="hidden" onChange={(e) => onUpload(e.target.files?.[0])} />
        </label>} />
      <ErrorBox error={error} />
      {!p ? <div className="flex items-center gap-2 text-sm text-ink-mute"><Spinner /> Loading profile…</div> : (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
            <Stat label="Customers" value={num(p.rows)} hint={`${p.columns_count} columns`} />
            <Stat label="Churned" value={num(p.churned)} />
            <Stat label="Churn rate" value={`${p.churn_rate_pct}%`} hint="target ≤ 20%" tone="bad" />
            <Stat label="ARPU" value={`$${p.arpu}`} hint="avg monthly charges" />
            <Stat label="MRR lost" value={`$${num(p.mrr_lost)}`} hint={`of $${num(p.mrr_total)} total MRR`} tone="bad" />
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Tenure (months): stayed vs churned"><StackedHistogram data={p.histograms.tenure_months} /></Card>
            <Card title="Monthly charges (USD): stayed vs churned"><StackedHistogram data={p.histograms.monthly_charges} /></Card>
          </div>

          <div className="grid gap-6 xl:grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)]">
            <Card title="Segment churn & lift (KPI Handbook §3)"
              actions={<select value={dim} onChange={(e) => setDim(e.target.value)} className="rounded-md border border-slate-200 px-2 py-1 text-xs">
                <option value="all">All dimensions</option>{dims.map((d) => <option key={d}>{d}</option>)}
              </select>}>
              <div className="scroll-thin max-h-[420px] overflow-auto">
                <table className="w-full text-left text-xs">
                  <thead className="sticky top-0 bg-white text-ink-mute"><tr>
                    <th className="py-1.5">Dimension</th><th>Value</th><th className="text-right">Customers</th><th className="text-right">Churn %</th><th className="pl-3">Lift</th><th>Status</th>
                  </tr></thead>
                  <tbody>{segs.map((s: any, i: number) => (
                    <tr key={i} className="border-t border-slate-100">
                      <td className="py-1.5 text-ink-mute">{s.dimension}</td><td className="font-medium">{s.value}</td>
                      <td className="text-right tabular-nums">{num(s.customers)}</td><td className="text-right tabular-nums">{s.churn_rate_pct}</td>
                      <td className="pl-3"><div className="flex items-center gap-1.5"><div className="h-1.5 rounded bg-brand" style={{ width: `${Math.min(s.lift, 3) * 30}px` }} /><span className="tabular-nums">{s.lift}</span></div></td>
                      <td><Badge tone={STATUS_TONE[s.status]}>{s.status}</Badge></td>
                    </tr>))}</tbody>
                </table>
              </div>
            </Card>
            <div className="space-y-6">
              <Card title="Data quality checks">
                <ul className="space-y-2 text-sm">{p.quality.map((q: any) => (
                  <li key={q.rule} className="flex items-start justify-between gap-3">
                    <div><div className="font-medium">{q.rule}</div><div className="text-xs text-ink-mute">{q.note}</div></div>
                    <Badge tone={q.count === 0 ? "green" : "amber"}>{q.count}</Badge>
                  </li>))}</ul>
              </Card>
              <Card title="Columns">
                <div className="scroll-thin max-h-72 overflow-auto">
                  <table className="w-full text-left text-xs"><tbody>{p.columns.map((c: any) => (
                    <tr key={c.name} className="border-t border-slate-100">
                      <td className="py-1 font-mono">{c.name}</td>
                      <td className="text-ink-mute">{c.mean != null ? `mean ${c.mean} · ${c.min}–${c.max}` : (c.top || []).map((t: any) => t.value).join(" / ")}</td>
                      <td className="text-right">{c.missing > 0 && <Badge tone="amber">{c.missing} null</Badge>}</td>
                    </tr>))}</tbody></table>
                </div>
              </Card>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
