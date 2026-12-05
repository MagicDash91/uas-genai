"use client";
import { useEffect, useState } from "react";
import { Badge, Card, ErrorBox, PageHeader, Stat } from "@/components/ui";
import { getJSON, num } from "@/lib/api";

function Flow({ steps }: { steps: string[] }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5 text-xs">
      {steps.map((s, i) => (
        <span key={s} className="flex items-center gap-1.5">
          <span className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 font-medium text-ink-soft">{s}</span>
          {i < steps.length - 1 && <span className="text-ink-mute">→</span>}
        </span>
      ))}
    </div>
  );
}

const ago = (iso?: string) => {
  if (!iso) return "never";
  const s = Math.round((Date.now() - new Date(iso).getTime()) / 1000);
  return s < 60 ? `${s}s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : new Date(iso).toLocaleString();
};

export default function LiveCDC() {
  const [s, setS] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const load = () => getJSON("/api/cdc/status").then((x) => { setS(x); setError(null); }).catch((e) => setError(e.message));
    load();
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, []);

  const kb = s?.kb_indexer, cu = s?.customer_consumer;
  const connectorState = s?.connector?.connector?.state;

  return (
    <div>
      <PageHeader title="Live CDC (Debezium + Kafka)"
        subtitle="Change data capture keeps the copilot in sync with the source systems. Debezium reads Postgres' write-ahead log, publishes every insert, update and delete to Kafka, and two consumers apply them: one re-embeds changed document pages into Qdrant, the other updates the analytics database, recomputes the churn KPI and triggers the automated analysis when an alert rule fires." />
      <ErrorBox error={error} />
      {s && (
        <div className="space-y-6">
          <div className="flex flex-wrap gap-2 text-xs">
            <Badge tone={s.doc_source === "postgres" ? "green" : "slate"}>documents: {s.doc_source === "postgres" ? "CDC (Postgres)" : "files (CDC off)"}</Badge>
            <Badge tone={s.customer_source === "postgres" ? "green" : "slate"}>customers: {s.customer_source === "postgres" ? "CDC (Postgres)" : "CSV (CDC off)"}</Badge>
            {s.connector && <Badge tone={connectorState === "RUNNING" ? "green" : "red"}>Debezium connector: {connectorState || s.connector.error || "unknown"}</Badge>}
            <Badge>Kafka {s.kafka}</Badge>
            {s.background_analysis?.active && <Badge tone="amber">automated analysis running (CDC alert)</Badge>}
          </div>

          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <Stat label="Live churn rate" value={`${s.kpis.churn_rate_pct}%`} hint={`target ≤ ${s.target_pct}% · re-run at +${s.alert_delta_pts} pts`} tone={s.kpis.churn_rate_pct > s.target_pct ? "bad" : "good"} />
            <Stat label="Customers" value={num(s.kpis.customers)} hint={`${num(s.kpis.churned)} churned`} />
            <Stat label="Baseline (last review)" value={cu?.baseline_rate != null ? `${cu.baseline_rate}%` : "-"} hint="churn rate when the last automated analysis ran" />
            <Stat label="MRR lost" value={`$${num(s.kpis.mrr_lost)}`} hint="per month, from the live data" tone="bad" />
          </div>

          <div className="grid gap-6 xl:grid-cols-2">
            <Card title="Customer-data CDC">
              <Flow steps={["Postgres customers", "Debezium", `Kafka ${s.topics.customers}`, "customer_consumer", "SQLite + KPI alerts"]} />
              {!cu ? <p className="mt-4 text-sm text-ink-mute">Consumer has not run yet. Start it with <code>python cdc/customer_consumer.py</code>.</p> : (
                <>
                  <div className="mt-4 grid grid-cols-4 gap-2 text-center text-xs">
                    {[["status", cu.status], ["events", num(cu.events)], ["last lag", `${cu.last_lag_s ?? "-"}s`], ["last batch", ago(cu.last_batch_at)]].map(([k, v]) => (
                      <div key={k} className="rounded-lg bg-slate-50 py-2"><div className="font-semibold text-ink">{v}</div><div className="text-ink-mute">{k}</div></div>
                    ))}
                  </div>
                  <h3 className="mt-5 text-xs font-semibold uppercase tracking-wide text-ink-mute">Alerts</h3>
                  {(cu.alerts || []).length === 0 ? <p className="mt-1 text-xs text-ink-mute">No alert yet.</p> : (
                    <ul className="mt-1 space-y-1.5">{cu.alerts.map((a: any, i: number) => (
                      <li key={i} className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs">
                        <div className="font-medium text-amber-900">{a.reason}</div>
                        <div className="text-amber-800">{ago(a.at)} · {a.action}</div>
                      </li>))}</ul>
                  )}
                  <h3 className="mt-5 text-xs font-semibold uppercase tracking-wide text-ink-mute">Recent changes</h3>
                  <ul className="scroll-thin mt-1 max-h-64 space-y-1 overflow-auto text-xs">
                    {(cu.recent || []).map((e: any, i: number) => (
                      <li key={i} className="flex flex-wrap items-center gap-1.5 border-b border-slate-100 py-1">
                        <Badge tone={e.op === "c" ? "green" : e.op === "d" ? "red" : "blue"}>{{ c: "insert", u: "update", d: "delete" }[e.op as string] || e.op}</Badge>
                        <span className="font-mono">{e.customer_id}</span>
                        {Object.entries(e.changes || {}).map(([k, v]: any) => <span key={k} className="text-ink-mute">{k}: {String(v[0])} → <b className="text-ink">{String(v[1])}</b></span>)}
                        <span className="ml-auto text-ink-mute">{ago(e.at)}</span>
                      </li>))}
                  </ul>
                </>
              )}
            </Card>

            <Card title="Knowledge-base CDC">
              <Flow steps={["Postgres document_pages", "Debezium", `Kafka ${s.topics.documents}`, "kb_indexer", "Qdrant"]} />
              {!kb ? <p className="mt-4 text-sm text-ink-mute">Indexer has not run yet. Start it with <code>python cdc/kb_indexer.py</code>.</p> : (
                <>
                  <div className="mt-4 grid grid-cols-4 gap-2 text-center text-xs">
                    {[["status", kb.status], ["pages indexed", num(kb.pages_changed)], ["chunks embedded", num(kb.chunks_embedded)], ["last lag", `${kb.last_lag_s ?? "-"}s`]].map(([k, v]) => (
                      <div key={k} className="rounded-lg bg-slate-50 py-2"><div className="font-semibold text-ink">{v}</div><div className="text-ink-mute">{k}</div></div>
                    ))}
                  </div>
                  <p className="mt-3 text-xs text-ink-mute">Only chunks whose text changed are re-embedded; a page is upserted before its old chunks are deleted, so it never disappears from search.</p>
                  <h3 className="mt-5 text-xs font-semibold uppercase tracking-wide text-ink-mute">Recent pages</h3>
                  <ul className="scroll-thin mt-1 max-h-64 space-y-1 overflow-auto text-xs">
                    {(kb.recent || []).map((e: any, i: number) => (
                      <li key={i} className="flex items-center gap-1.5 border-b border-slate-100 py-1">
                        <Badge tone={e.action === "deleted" ? "red" : "violet"}>{e.action}</Badge>
                        <span className="truncate">{e.doc}</span><span className="text-ink-mute">p. {e.page}</span>
                        <span className="ml-auto text-ink-mute">{ago(e.at)}</span>
                      </li>))}
                  </ul>
                </>
              )}
            </Card>
          </div>
        </div>
      )}
    </div>
  );
}
