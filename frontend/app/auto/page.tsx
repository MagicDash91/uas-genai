"use client";
import { useEffect, useState } from "react";
import { SpecChart } from "@/components/Charts";
import Markdown from "@/components/Markdown";
import { Badge, Button, Card, Code, DataTable, Details, ErrorBox, PageHeader, Spinner, Stat } from "@/components/ui";
import { API, getJSON, num, streamSSE, usd } from "@/lib/api";

const STAGES: [string, string][] = [
  ["profile", "Profile & data quality"],
  ["model", "Churn risk model"],
  ["plan", "LLM plans deep-dives"],
  ["analysis", "Run deep-dive analyses"],
  ["knowledge", "Retrieve retention plays (RAG)"],
  ["report", "Write & ground the report"],
];

export default function AutoAnalysis() {
  const [stages, setStages] = useState<Record<string, any>>({});
  const [report, setReport] = useState<any>(null);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [history, setHistory] = useState<any[]>([]);

  const loadHistory = () => getJSON("/api/reports").then(setHistory).catch(() => {});
  useEffect(() => { loadHistory(); }, []);

  async function run() {
    setRunning(true); setError(null); setReport(null); setStages({});
    try {
      await streamSSE("/api/auto-analysis", {}, (e) => {
        if (e.type === "stage") setStages((s) => {
          const key = e.stage.startsWith("analysis_") ? "analysis" : e.stage;
          const prev = s[key] || {};
          if (key === "analysis") {
            const items = { ...(prev.items || {}), [e.stage]: { status: e.status, data: e.data } };
            const allDone = Object.values(items).every((x: any) => x.status === "done");
            return { ...s, analysis: { status: allDone && Object.keys(items).length >= (s.plan?.data?.length || 0) ? "done" : "running", items } };
          }
          return { ...s, [key]: { status: e.status, data: e.data ?? prev.data } };
        });
        if (e.type === "done") getJSON(`/api/reports/${e.data.id}`).then(setReport);
        if (e.type === "error") setError(e.message);
      });
    } catch (err: any) { setError(err.message); }
    setRunning(false);
    loadHistory();
  }

  const open = (id: string) => { setStages({}); getJSON(`/api/reports/${id}`).then(setReport); };
  const prof = report?.profile || stages.profile?.data;
  const model = report?.model || stages.model?.data;
  const analyses: any[] = report?.analyses || Object.values(stages.analysis?.items || {}).filter((x: any) => x.status === "done").map((x: any) => x.data);

  return (
    <div>
      <PageHeader title="Automated Churn Analysis"
        subtitle="One click runs the Monthly Churn Review SOP: profiling and data-quality checks, segment drivers, a logistic-regression risk model, LLM-planned deep-dive queries, retention plays retrieved from the knowledge base, and a grounded executive report."
        actions={<Button onClick={run} disabled={running}>{running ? <><Spinner /> Running…</> : "Run automated analysis"}</Button>} />
      <ErrorBox error={error} />

      <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="Pipeline">
            <ol className="space-y-2.5">
              {STAGES.map(([k, label]) => {
                const st = stages[k]?.status || (report ? "done" : "idle");
                return (
                  <li key={k} className="flex items-center gap-2.5 text-sm">
                    <span className={`grid h-5 w-5 place-items-center rounded-full text-[10px] font-bold ${st === "done" ? "bg-emerald-500 text-white" : st === "running" ? "bg-brand text-white" : "bg-slate-200 text-slate-500"}`}>
                      {st === "done" ? "✓" : st === "running" ? <Spinner className="h-3 w-3" /> : "·"}
                    </span>
                    <span className={st === "idle" ? "text-ink-mute" : "text-ink"}>{label}</span>
                  </li>
                );
              })}
            </ol>
          </Card>
          <Card title="Previous reports">
            {history.length === 0 ? <p className="text-xs text-ink-mute">No reports yet.</p> : (
              <ul className="space-y-1.5">
                {history.map((h) => (
                  <li key={h.id}>
                    <button onClick={() => open(h.id)} className={`w-full rounded-md px-2 py-1.5 text-left text-xs hover:bg-slate-50 ${report?.id === h.id ? "bg-brand-soft" : ""}`}>
                      <div className="font-medium text-ink">{new Date(h.created_at).toLocaleString()}</div>
                      <div className="text-ink-mute">churn {h.churn_rate_pct}% · AUC {h.auc} · {usd(h.cost_usd)}</div>
                      {h.trigger && h.trigger !== "manual" && <div className="mt-0.5"><Badge tone="amber">triggered by CDC alert</Badge></div>}
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="min-w-0 space-y-6">
          {!prof && !running && (
            <Card><p className="text-sm text-ink-mute">Press <b>Run automated analysis</b> to generate this month&apos;s churn review, or open a previous report.</p></Card>
          )}
          {prof && (
            <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
              <Stat label="Churn rate" value={`${prof.churn_rate_pct}%`} hint={`target ≤ 20% · n = ${num(prof.rows)}`} tone={prof.churn_rate_pct > 20 ? "bad" : "good"} />
              <Stat label="MRR lost to churn" value={`$${num(prof.mrr_lost)}`} hint={`$${num(prof.mrr_lost * 12)} / year`} tone="bad" />
              <Stat label="Model ROC-AUC" value={model ? model.auc_mean.toFixed(3) : "…"} hint="acceptable ≥ 0.80" tone={model ? (model.acceptable ? "good" : "warn") : "default"} />
              <Stat label="Revenue at risk" value={model ? `$${num(model.revenue_at_risk_monthly)}` : "…"} hint="per month, active customers" tone="warn" />
            </div>
          )}

          {(stages.profile?.data?.high_risk_segments || report?.high_risk_segments) && (
            <Card title="High-risk segments (lift ≥ 1.5, n ≥ 100)">
              <DataTable columns={["dimension", "value", "customers", "churn rate %", "lift"]}
                rows={(report?.high_risk_segments || stages.profile.data.high_risk_segments).map((s: any) => [s.dimension, s.value, s.customers, s.churn_rate_pct, s.lift])} />
            </Card>
          )}

          {model && (
            <div className="grid gap-6 xl:grid-cols-2">
              <Card title="Churn risk tiers (active customers)">
                <div className="grid grid-cols-3 gap-2 text-center">
                  {(["high", "medium", "low"] as const).map((t) => (
                    <div key={t} className="rounded-lg bg-slate-50 py-3">
                      <div className={`text-xl font-semibold tabular-nums ${t === "high" ? "text-rose-600" : t === "medium" ? "text-amber-600" : "text-emerald-600"}`}>{num(model.tiers[t])}</div>
                      <div className="text-xs capitalize text-ink-mute">{t}</div>
                    </div>
                  ))}
                </div>
                <div className="mt-3 text-xs text-ink-mute">Risk-increasing features</div>
                <div className="mt-1 flex flex-wrap gap-1">{model.risk_increasing.map((f: any) => <Badge key={f.feature} tone="red">{f.feature} +{f.coef}</Badge>)}</div>
              </Card>
              <Card title="Top 15 customers by expected revenue saved">
                <DataTable columns={["customer", "p(churn)", "monthly $", "contract", "tenure", "exp. saved $"]}
                  rows={model.top_at_risk.map((c: any) => [c.customer_id, c.churn_probability, c.monthly_charges, c.contract, c.tenure_months, c.expected_revenue_saved])} />
              </Card>
            </div>
          )}

          {stages.plan?.data && !report && (
            <Card title="Deep-dives planned by the LLM">
              <ul className="space-y-1.5 text-sm">{stages.plan.data.map((p: any, i: number) => <li key={i}><Badge tone={p.route === "sql" ? "blue" : "teal"}>{p.route}</Badge> {p.question}</li>)}</ul>
            </Card>
          )}

          {analyses.length > 0 && (
            <div className="grid gap-6 xl:grid-cols-2">
              {analyses.map((a: any, i: number) => (
                <Card key={i} title={<span><Badge tone={a.route === "sql" ? "blue" : "teal"}>{a.route}</Badge> <span className="ml-1">{a.question}</span></span>}>
                  {a.chart && <SpecChart spec={a.chart} height={220} />}
                  {a.chart_png && (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img alt="Deep-dive chart" src={`data:image/png;base64,${a.chart_png}`} className="mb-2 max-h-72 rounded-md" />
                  )}
                  <Markdown>{a.answer}</Markdown>
                  <div className="mt-2 space-y-2">
                    {a.sql && <Details summary="SQL"><Code>{a.sql}</Code></Details>}
                    {a.columns?.length > 0 && <Details summary="Result"><DataTable columns={a.columns} rows={a.rows} /></Details>}
                  </div>
                </Card>
              ))}
            </div>
          )}

          {report && (
            <Card title="Executive report"
              actions={<div className="flex items-center gap-2">
                <Badge tone={report.grounding.grounded ? "green" : "amber"}>{report.grounding.grounded ? "numbers grounded" : "grounding warning"}</Badge>
                <Badge>{report.duration_s}s · {usd(report.usage.total_cost_usd)}</Badge>
                <a href={`${API}/api/reports/${report.id}/markdown`} className="rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium hover:bg-slate-50">Download .md</a>
              </div>}>
              <Markdown>{report.markdown}</Markdown>
              <div className="mt-4"><Details summary={`Knowledge-base excerpts used (${report.knowledge.length})`}>
                <ul className="space-y-1 text-xs">{report.knowledge.map((k: any, i: number) => <li key={i}><Badge tone="violet">KB{i + 1}</Badge> {k.source} · {k.kind === "pptx" ? "slide" : "page"} {k.page}</li>)}</ul>
              </Details></div>
              <p className="mt-2 text-xs text-ink-mute">Grounding check: {report.grounding.detail}</p>
            </Card>
          )}
        </div>
      </div>
    </div>
  );
}
