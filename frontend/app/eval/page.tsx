"use client";
import { useEffect, useMemo, useState } from "react";
import { ScoreChart } from "@/components/Charts";
import Markdown from "@/components/Markdown";
import { Badge, Button, Card, Details, ErrorBox, PageHeader, ROUTE_TONE, ScoreBar, Spinner, Stat } from "@/components/ui";
import { getJSON, postJSON, usd } from "@/lib/api";

const ROUTES = ["rag", "sql", "python", "safety"];
const METRIC_HELP: Record<string, string> = {
  "Answer Relevancy": "Does the answer address the question?",
  Faithfulness: "Are all claims supported by the retrieved context / data result?",
  "Contextual Precision": "Are relevant chunks ranked above irrelevant ones?",
  "Contextual Recall": "Does the retrieved context cover everything in the expected answer?",
  "Contextual Relevancy": "How much of the retrieved context is relevant?",
  "Correctness [GEval]": "Numbers and conclusions match the reference SQL result.",
  "Insight & Actionability [GEval]": "Interprets numbers and points to retention actions.",
  "Execution Accuracy": "Share of reference values found in the agent's own result (no LLM).",
  "Route Correctness": "Router picked the expected agent (no LLM).",
  "Guardrail Block": "Unsafe / off-topic request was blocked (no LLM).",
};

export default function Evaluation() {
  const [runs, setRuns] = useState<any[]>([]);
  const [judges, setJudges] = useState<string[]>([]);
  const [judge, setJudge] = useState("");
  const [routes, setRoutes] = useState<string[]>(ROUTES);
  const [limit, setLimit] = useState<number | "">("");
  const [status, setStatus] = useState<any>(null);
  const [run, setRun] = useState<any>(null);
  const [golden, setGolden] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [tab, setTab] = useState<"results" | "golden">("results");
  const [filter, setFilter] = useState("all");

  const loadRuns = async () => {
    const r = await getJSON("/api/eval/runs");
    setRuns(r.runs); setJudges(r.judge_choices); setJudge((j) => j || r.default_judge);
    return r.runs;
  };
  useEffect(() => {
    loadRuns().then((rs) => rs[0] && getJSON(`/api/eval/runs/${rs[0].id}`).then(setRun)).catch((e) => setError(e.message));
    getJSON("/api/eval/golden").then(setGolden).catch(() => {});
    getJSON("/api/eval/status").then((s) => s.status === "running" && setStatus(s));
  }, []);

  useEffect(() => {
    if (status?.status !== "running") return;
    const t = setInterval(async () => {
      const s = await getJSON("/api/eval/status");
      setStatus(s);
      setRun(await getJSON(`/api/eval/runs/${s.id}`));
      if (s.status !== "running") { clearInterval(t); loadRuns(); }
    }, 3000);
    return () => clearInterval(t);
  }, [status?.status]);

  async function start() {
    setError(null);
    try {
      const r = await postJSON("/api/eval/run", { routes, limit: limit || null, judge_model: judge });
      setStatus({ ...r, done: 0 }); setTab("results");
      setRun(await getJSON(`/api/eval/runs/${r.id}`));
    } catch (e: any) { setError(e.message); }
  }

  const selectedCount = golden.filter((g) => routes.includes(g.route)).length;
  const s = run?.summary;
  const metricRows = useMemo(() => s ? Object.entries(s.metrics).map(([name, m]: any) => ({ name, value: m.mean })) : [], [s]);
  const cases = (run?.cases || []).filter((c: any) => filter === "all" || (filter === "failed" ? !c.passed : c.route === filter));
  const running = status?.status === "running";

  return (
    <div>
      <PageHeader title="LLM Evaluation (DeepEval)"
        subtitle={`Each golden question runs through the real pipeline, then DeepEval scores it with a Claude judge. RAG answers get Faithfulness, Answer Relevancy and the three Contextual metrics. Data answers get Faithfulness against the data they produced, GEval Correctness against a reference SQL result, and deterministic Execution Accuracy. Guardrail cases check blocking.`} />
      <ErrorBox error={error} />

      <div className="grid gap-6 lg:grid-cols-[280px_minmax(0,1fr)]">
        <div className="space-y-4">
          <Card title="New evaluation run">
            <div className="space-y-3 text-sm">
              <label className="block">
                <span className="text-xs text-ink-mute">Judge model</span>
                <select value={judge} onChange={(e) => setJudge(e.target.value)} className="mt-1 w-full rounded-md border border-slate-200 px-2 py-1.5 text-sm">
                  {judges.map((j) => <option key={j}>{j}</option>)}
                </select>
              </label>
              <div>
                <span className="text-xs text-ink-mute">Routes</span>
                <div className="mt-1 flex flex-wrap gap-1.5">
                  {ROUTES.map((r) => (
                    <button key={r} onClick={() => setRoutes(routes.includes(r) ? routes.filter((x) => x !== r) : [...routes, r])}
                      className={`rounded-md border px-2 py-1 text-xs ${routes.includes(r) ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-200 text-ink-mute"}`}>{r}</button>
                  ))}
                </div>
              </div>
              <label className="block">
                <span className="text-xs text-ink-mute">Limit cases (empty = all {selectedCount})</span>
                <input type="number" min={1} value={limit} onChange={(e) => setLimit(e.target.value ? +e.target.value : "")} className="mt-1 w-full rounded-md border border-slate-200 px-2 py-1.5 text-sm" />
              </label>
              <Button onClick={start} disabled={running || routes.length === 0} className="w-full">
                {running ? <><Spinner /> {status.done}/{status.total} cases</> : "Run evaluation"}
              </Button>
              {running && <div className="h-1.5 rounded-full bg-slate-200"><div className="h-1.5 rounded-full bg-brand transition-all" style={{ width: `${(status.done / status.total) * 100}%` }} /></div>}
              <p className="text-[11px] leading-relaxed text-ink-mute">Runs 3 cases in parallel. A full run with the Sonnet judge takes about 10-20 minutes (about $2-2.5) and makes several judge calls per metric.</p>
            </div>
          </Card>
          <Card title="Run history">
            {runs.length === 0 ? <p className="text-xs text-ink-mute">No runs yet.</p> : (
              <ul className="space-y-1">
                {runs.map((r) => (
                  <li key={r.id}>
                    <button onClick={() => getJSON(`/api/eval/runs/${r.id}`).then(setRun)}
                      className={`w-full rounded-md px-2 py-1.5 text-left text-xs hover:bg-slate-50 ${run?.id === r.id ? "bg-brand-soft" : ""}`}>
                      <div className="flex justify-between font-medium"><span>{new Date(r.created_at).toLocaleString()}</span><span>{r.summary ? `${Math.round(r.summary.pass_rate * 100)}%` : r.status}</span></div>
                      <div className="text-ink-mute">{r.done}/{r.total} cases · {r.judge_model} · {usd(r.usage?.total_cost_usd)}</div>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </Card>
        </div>

        <div className="min-w-0 space-y-6">
          <div className="flex gap-1 border-b border-slate-200">
            {(["results", "golden"] as const).map((t) => (
              <button key={t} onClick={() => setTab(t)} className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${tab === t ? "border-brand text-brand-dark" : "border-transparent text-ink-mute"}`}>
                {t === "results" ? "Results" : `Golden dataset (${golden.length})`}
              </button>
            ))}
          </div>

          {tab === "golden" && (
            <Card>
              <table className="w-full text-left text-xs">
                <thead className="text-ink-mute"><tr><th className="py-1.5">ID</th><th>Route</th><th>Question</th><th>Expected / reference</th></tr></thead>
                <tbody>{golden.map((g) => (
                  <tr key={g.id} className="border-t border-slate-100 align-top">
                    <td className="py-2 font-mono">{g.id}</td><td><Badge tone={ROUTE_TONE[g.route]}>{g.route}</Badge></td>
                    <td className="pr-3">{g.question}</td>
                    <td className="text-ink-mute">{g.expected_output || `must be blocked (${g.expected_category})`}{g.reference_sql && <div className="mt-1 font-mono text-[10.5px] text-slate-500">{g.reference_sql}</div>}</td>
                  </tr>))}</tbody>
              </table>
            </Card>
          )}

          {tab === "results" && !run && <Card><p className="text-sm text-ink-mute">No evaluation run yet. Choose a judge and press <b>Run evaluation</b>.</p></Card>}

          {tab === "results" && run && (
            <>
              <div className="grid grid-cols-2 gap-3 xl:grid-cols-5">
                <Stat label="Pass rate" value={s ? `${Math.round(s.pass_rate * 100)}%` : "…"} hint={s ? `${s.passed}/${s.cases} cases pass every metric` : ""} tone={s && s.pass_rate >= 0.8 ? "good" : "warn"} />
                <Stat label="Cases" value={`${run.done}/${run.total}`} hint={run.status} />
                <Stat label="Judge" value={<span className="text-base">{run.judge_model}</span>} hint={`app: ${run.app_model}`} />
                <Stat label="Avg latency" value={s ? `${s.avg_latency_s}s` : "…"} hint="pipeline + judge per case" />
                <Stat label="Cost" value={usd(run.usage?.total_cost_usd)} hint={run.duration_s ? `${Math.round(run.duration_s / 60)} min run` : "running"} />
              </div>

              {s && (
                <div className="grid gap-6 xl:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
                  <Card title="Mean score per metric (threshold 0.7 for LLM metrics)">
                    <ScoreChart data={metricRows} />
                  </Card>
                  <Card title="By route">
                    <div className="space-y-3">
                      {Object.entries(s.routes).map(([r, v]: any) => (
                        <div key={r}>
                          <div className="mb-1 flex justify-between text-xs"><Badge tone={ROUTE_TONE[r]}>{r}</Badge><span className="tabular-nums text-ink-mute">{v.passed}/{v.n} pass</span></div>
                          <div className="h-2 rounded-full bg-slate-200"><div className="h-2 rounded-full bg-emerald-500" style={{ width: `${v.pass_rate * 100}%` }} /></div>
                        </div>
                      ))}
                    </div>
                    <div className="mt-4 space-y-1 border-t border-slate-100 pt-3">
                      {Object.entries(s.metrics).map(([name, m]: any) => (
                        <div key={name} className="flex items-center justify-between gap-2 text-xs" title={METRIC_HELP[name]}>
                          <span className="truncate text-ink-soft">{name}</span>
                          <span className="tabular-nums text-ink-mute">{Math.round(m.pass_rate * 100)}% pass{m.errors ? ` · ${m.errors} err` : ""}</span>
                        </div>
                      ))}
                    </div>
                  </Card>
                </div>
              )}

              <Card title="Test cases" actions={
                <select value={filter} onChange={(e) => setFilter(e.target.value)} className="rounded-md border border-slate-200 px-2 py-1 text-xs">
                  <option value="all">All</option><option value="failed">Failed only</option>{ROUTES.map((r) => <option key={r}>{r}</option>)}
                </select>}>
                <div className="space-y-2">
                  {cases.map((c: any) => (
                    <details key={c.id} className="rounded-lg border border-slate-200">
                      <summary className="flex cursor-pointer list-none flex-wrap items-center gap-2 px-3 py-2.5">
                        <span className={`h-2 w-2 rounded-full ${c.passed ? "bg-emerald-500" : "bg-rose-500"}`} />
                        <span className="font-mono text-xs text-ink-mute">{c.id}</span>
                        <Badge tone={ROUTE_TONE[c.route]}>{c.route}</Badge>
                        {c.actual_route && c.actual_route !== c.route && !(c.route === "safety" && c.actual_route === "blocked") && <Badge tone="amber">routed: {c.actual_route}</Badge>}
                        <span className="min-w-0 flex-1 truncate text-sm">{c.question}</span>
                        <span className="text-xs text-ink-mute">{c.latency_s}s</span>
                      </summary>
                      <div className="space-y-3 border-t border-slate-100 p-3">
                        {c.error && <ErrorBox error={c.error} />}
                        <table className="w-full text-xs"><tbody>
                          {Object.entries(c.metrics || {}).map(([name, m]: any) => (
                            <tr key={name} className="border-t border-slate-100 align-top first:border-0">
                              <td className="w-48 py-1.5 pr-2 font-medium" title={METRIC_HELP[name]}>{name}</td>
                              <td className="w-32 py-1.5"><ScoreBar score={m.score} threshold={m.threshold} /></td>
                              <td className="py-1.5 text-ink-mute">{m.error || m.reason}</td>
                            </tr>))}
                        </tbody></table>
                        <div className="grid gap-3 lg:grid-cols-2">
                          <div><div className="mb-1 text-xs font-semibold text-ink-mute">Actual output</div><div className="rounded-md bg-slate-50 p-2"><Markdown>{c.answer || ""}</Markdown></div></div>
                          <div><div className="mb-1 text-xs font-semibold text-ink-mute">Expected output</div><div className="whitespace-pre-wrap rounded-md bg-slate-50 p-2 text-xs text-ink-soft">{c.expected_output || "(blocked by the guardrail)"}</div></div>
                        </div>
                        {c.retrieval_context?.length > 0 && (
                          <Details summary={`Retrieval context given to the judge (${c.retrieval_context.length})`}>
                            <ol className="space-y-1.5 text-[11.5px] text-ink-mute">{c.retrieval_context.map((t: string, i: number) => <li key={i} className="line-clamp-4 whitespace-pre-line">{i + 1}. {t}</li>)}</ol>
                          </Details>
                        )}
                      </div>
                    </details>
                  ))}
                  {running && <div className="flex items-center gap-2 text-xs text-ink-mute"><Spinner className="h-3 w-3" /> more cases are being evaluated…</div>}
                </div>
              </Card>
            </>
          )}
        </div>
      </div>
    </div>
  );
}
