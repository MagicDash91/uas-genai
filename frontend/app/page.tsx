"use client";
import { useEffect, useRef, useState } from "react";
import { SpecChart } from "@/components/Charts";
import GraphView, { nextNode } from "@/components/GraphView";
import Markdown from "@/components/Markdown";
import { Badge, Button, Card, Code, DataTable, Details, ErrorBox, ROUTE_TONE, Spinner } from "@/components/ui";
import { API, streamSSE, usd } from "@/lib/api";

type Step = { node: string; data: any };
type Msg = { id: number; question: string; steps: Step[]; result?: any; error?: string; running: boolean; started: number; ms?: number };

const SUGGESTIONS = [
  "What is the overall churn rate and how many customers churned?",
  "Show the churn rate by contract type.",
  "Plot churn rate by tenure group as a bar chart and describe the trend.",
  "What does retention play R2 offer and who is it for?",
  "Berapa churn rate pelanggan fiber optic dengan kontrak month-to-month?",
  "Which churn risk tiers exist and what is the contact SLA?",
];

const NODE_LABEL: Record<string, string> = {
  InputGuard: "Input guardrail", Router: "Router", Retrieve: "Hybrid retrieval", Grade: "Context grader",
  Rewrite: "Query rewrite", Generate: "Answer generation", ToolSelection: "Tool selection", ContextGuard: "Context guard (documents)", SQLAgent: "SQL agent", PythonAgent: "Python agent",
  OutputGuard: "Output guardrail",
};

function StepView({ s }: { s: Step }) {
  const d = s.data || {};
  let body: React.ReactNode = null;
  if (s.node === "InputGuard") body = (d.input_checks || []).map((c: any, i: number) => (
    <div key={i}>{c.passed ? "✓" : "✗"} {c.check}: <span className="text-ink-mute">{c.detail}</span></div>));
  if (s.node === "Router") body = <div><Badge tone={ROUTE_TONE[d.route]}>{d.route}</Badge> <span className="text-ink-mute">{d.route_reason}</span></div>;
  if (s.node === "Retrieve") body = (d.chunks || []).map((c: any, i: number) => (
    <div key={i} className="truncate">[KB{i + 1}] {c.source} · {c.kind === "pptx" ? "slide" : "p."} {c.page}
      <span className="text-ink-mute">{c.rerank_score != null ? <> · rerank {c.rerank_score} (fusion #{c.fusion_rank})</> : <> · score {c.score}</>} · dense #{c.dense_rank ?? "-"} · bm25 #{c.bm25_rank ?? "-"}</span></div>));
  if (s.node === "Retrieve" && d.hyde_passage) body = <>{body}<div className="mt-1 text-ink-mute"><Badge tone="violet">HyDE</Badge> {d.hyde_passage}</div></>;
  if (s.node === "ToolSelection") body = <div className="space-y-1"><div className="flex flex-wrap gap-1">{(d.selected_tools || []).map((t: string) => <Badge key={t} tone={t === "KnowledgeBase" ? "violet" : "amber"}>{t}</Badge>)}</div><div className="text-ink-mute">{d.tool_reason}</div></div>;
  if (s.node === "Retrieve" && d.external_docs?.length) body = <>{body}{d.external_docs.map((x: any, i: number) => (
    <div key={`t${i}`} className="truncate">[T{i + 1}] {x.tool}: {x.error ? <span className="text-rose-600">{x.error}</span> : <span className="text-ink-mute">{x.chars} chars for “{x.query}”</span>}</div>))}</>;
  if (s.node === "ContextGuard" || ((s.node === "SQLAgent" || s.node === "PythonAgent") && d.flagged_context?.length)) {
    const guard = <>{(d.context_checks || []).map((c: any, i: number) => (
      <div key={`g${i}`}>{c.passed ? "✓" : "✗"} {c.check}: <span className="text-ink-mute">{c.detail}</span></div>))}
      {(d.flagged_context || []).map((f: any, i: number) => (
        <div key={`f${i}`} className="text-rose-600">⚠ removed {f.source}: {f.reason}</div>))}</>;
    body = s.node === "ContextGuard" ? guard : <>{body}{guard}</>;
  }
  if (s.node === "Grade") body = <div>{d.sufficient ? "✓ sufficient" : "✗ insufficient"} <span className="text-ink-mute">{d.grade_reason}</span></div>;
  if (s.node === "Rewrite") body = <div>New query: <span className="text-ink-mute">{d.query}</span></div>;
  if (s.node === "SQLAgent") body = (d.sql_attempts || []).map((a: any, i: number) => (
    <div key={i}>Attempt {i + 1}: {a.error ? <span className="text-rose-600">{a.error.slice(0, 120)}</span> : `${a.row_count} rows`}{a.via && <span className="text-ink-mute"> · via {a.via}</span>}</div>));
  if (s.node === "PythonAgent") body = (d.python_attempts || []).map((a: any, i: number) => (
    <div key={i}>Attempt {i + 1}: {a.error ? <span className="text-rose-600">{a.error.slice(0, 120)}</span> : "ran OK"}</div>));
  if (s.node === "OutputGuard") body = (d.output_checks || []).map((c: any, i: number) => (
    <div key={i}>{c.passed ? "✓" : "✗"} {c.check}: <span className="text-ink-mute">{c.detail}</span></div>));
  return (
    <li className="relative border-l border-slate-200 pb-3 pl-4 last:pb-0">
      <span className="absolute -left-[5px] top-1 h-2.5 w-2.5 rounded-full bg-brand" />
      <div className="text-xs font-semibold text-ink">{NODE_LABEL[s.node] || s.node}</div>
      <div className="mt-0.5 space-y-0.5 text-[11.5px] text-ink-soft">{body}</div>
    </li>
  );
}

function Answer({ m }: { m: Msg }) {
  const r = m.result;
  if (m.error) return <ErrorBox error={m.error} />;
  if (!r) return (
    <div className="flex items-center gap-2 text-sm text-ink-mute"><Spinner /> {NODE_LABEL[m.steps.at(-1)?.node || ""] || "Starting"}…</div>
  );
  const blocked = r.route === "blocked";
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge tone={ROUTE_TONE[r.route] || "slate"}>{blocked ? `blocked · ${r.input_category}` : `${r.route} agent`}</Badge>
        {r.grounded === true && <Badge tone="green">numbers grounded</Badge>}
        {r.grounded === false && <Badge tone="amber">grounding warning</Badge>}
        {m.ms && <Badge>{(m.ms / 1000).toFixed(1)}s</Badge>}
        {r.usage && <Badge>{usd(r.usage.total_cost_usd)}</Badge>}
        {r.trace_url && <a href={r.trace_url} target="_blank" rel="noopener noreferrer" className="text-xs font-medium text-brand hover:underline">LangSmith trace ↗</a>}
      </div>
      <Markdown>{r.answer}</Markdown>
      {r.chart && <div className="rounded-lg border border-slate-200 p-2"><SpecChart spec={r.chart} /></div>}
      {r.chart_png && (
        // eslint-disable-next-line @next/next/no-img-element
        <img alt="Chart produced by the Python agent" src={`data:image/png;base64,${r.chart_png}`} className="max-h-96 rounded-lg border border-slate-200" />
      )}
      <div className="space-y-2">
        {r.sql && <Details summary="SQL query"><Code>{r.sql}</Code></Details>}
        {r.sql_columns?.length > 0 && <Details summary={`Result table (${r.sql_rows.length} rows)`}><DataTable columns={r.sql_columns} rows={r.sql_rows} /></Details>}
        {r.python_code && <Details summary="Python code"><Code>{r.python_code}</Code></Details>}
        {r.python_stdout && <Details summary="Program output"><Code>{r.python_stdout}</Code></Details>}
        {r.external_docs?.filter((x: any) => !x.error).length > 0 && (
          <Details summary={`External sources: ${r.external_docs.filter((x: any) => !x.error).map((x: any) => x.tool).join(", ")}`}>
            <div className="space-y-2">
              {r.external_docs.filter((x: any) => !x.error).map((x: any, i: number) => (
                <div key={i} className="rounded-md border border-slate-200 bg-white p-2 text-xs">
                  <div className="mb-1 flex flex-wrap items-center gap-1.5"><Badge tone="amber">T{i + 1}</Badge><span className="font-medium text-ink">{x.tool}</span><span className="text-ink-mute">query “{x.query}”</span></div>
                  <div className="line-clamp-6 whitespace-pre-line text-ink-mute">{x.content}</div>
                </div>
              ))}
            </div>
          </Details>
        )}
        {r.chunks?.length > 0 && (
          <Details summary={`Sources from the knowledge base (${r.chunks.length})`}>
            <div className="space-y-2">
              {r.chunks.map((c: any, i: number) => (
                <div key={i} className="rounded-md border border-slate-200 bg-white p-2 text-xs">
                  <div className="mb-1 flex flex-wrap items-center gap-1.5">
                    <Badge tone="violet">KB{i + 1}</Badge>
                    <a className="font-medium text-brand hover:underline" href={`${API}/api/knowledge/file/${encodeURIComponent(c.source)}`} target="_blank" rel="noreferrer">{c.source}</a>
                    <span className="text-ink-mute">{c.kind === "pptx" ? "slide" : "page"} {c.page} · score {c.score}</span>
                  </div>
                  <div className="line-clamp-4 whitespace-pre-line text-ink-mute">{c.content}</div>
                </div>
              ))}
            </div>
          </Details>
        )}
      </div>
    </div>
  );
}

export default function Copilot() {
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [bigGraph, setBigGraph] = useState(false);
  const [settings, setSettings] = useState({ guardrails: true, top_k: 5, retrieval_mode: "hybrid", alpha: 0.7, rerank: true, hyde: false });
  const bottom = useRef<HTMLDivElement>(null);
  const busy = msgs.some((m) => m.running);

  useEffect(() => { bottom.current?.scrollIntoView({ behavior: "smooth" }); }, [msgs.length]);

  const update = (id: number, f: (m: Msg) => Msg) => setMsgs((ms) => ms.map((m) => (m.id === id ? f(m) : m)));

  async function ask(q: string) {
    if (!q.trim() || busy) return;
    const id = Date.now();
    setMsgs((ms) => [...ms, { id, question: q, steps: [], running: true, started: performance.now() }]);
    setSelected(id);
    setInput("");
    try {
      await streamSSE("/api/chat", { question: q, settings }, (e) => {
        if (e.type === "step") update(id, (m) => ({ ...m, steps: [...m.steps, { node: e.node, data: e.data }] }));
        if (e.type === "result") update(id, (m) => ({ ...m, result: e.data, running: false, ms: performance.now() - m.started }));
        if (e.type === "error") update(id, (m) => ({ ...m, error: e.message, running: false }));
      });
    } catch (err: any) {
      update(id, (m) => ({ ...m, error: `Backend not reachable: ${err.message}`, running: false }));
    }
    update(id, (m) => ({ ...m, running: false }));
  }

  const current = msgs.find((m) => m.id === selected) || msgs.at(-1);
  const workflowStatus = current ? (
    current.running
      ? <span className="flex items-center gap-1.5 text-xs font-medium text-brand"><Spinner className="h-3 w-3" /> {NODE_LABEL[nextNode(current.steps)] || "Finishing"}</span>
      : <Badge tone={current.error ? "red" : "green"}>{current.error ? "error" : `done · ${current.steps.length} nodes`}</Badge>
  ) : null;
  const legend = (
    <div className="mt-3 flex flex-wrap gap-4 text-xs text-ink-mute">
      <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm bg-brand" /> running now</span>
      <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm border border-emerald-600 bg-emerald-50" /> completed</span>
      <span className="flex items-center gap-1.5"><span className="h-3 w-3 rounded-sm border border-slate-300 bg-white" /> not used</span>
    </div>
  );

  return (
    <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_460px]">
      <div className="flex min-h-[calc(100vh-3rem)] flex-col">
        <div className="mb-4">
          <h1 className="text-xl font-semibold tracking-tight">Churn Analysis Copilot</h1>
          <p className="mt-1 text-sm text-ink-mute">
            Ask in English or Indonesian. A router sends each question to the RAG agent (PDF/PPTX knowledge base),
            the SQL agent or the Python agent, with guardrails before and after.
          </p>
        </div>

        <div className="flex-1 space-y-5">
          {msgs.length === 0 && (
            <Card title="Try a question">
              <div className="grid gap-2 sm:grid-cols-2">
                {SUGGESTIONS.map((s) => (
                  <button key={s} onClick={() => ask(s)}
                    className="rounded-lg border border-slate-200 px-3 py-2 text-left text-sm text-ink-soft transition hover:border-brand hover:bg-brand-soft">
                    {s}
                  </button>
                ))}
              </div>
            </Card>
          )}
          {msgs.map((m) => (
            <div key={m.id} onClick={() => setSelected(m.id)} className="space-y-2">
              <div className="flex justify-end">
                <div className="max-w-[85%] rounded-2xl rounded-br-sm bg-ink px-4 py-2 text-sm text-white">{m.question}</div>
              </div>
              <div className={`rounded-2xl rounded-bl-sm border bg-white p-4 ${selected === m.id ? "border-brand/40" : "border-slate-200"}`}>
                <Answer m={m} />
              </div>
            </div>
          ))}
          <div ref={bottom} />
        </div>

        <form onSubmit={(e) => { e.preventDefault(); ask(input); }}
          className="sticky bottom-0 mt-4 flex gap-2 border-t border-slate-200 bg-[#f6f7f9] py-3">
          <input value={input} onChange={(e) => setInput(e.target.value)} disabled={busy}
            placeholder="e.g. Which segments have a churn lift above 1.5?"
            className="flex-1 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-brand focus:ring-2 focus:ring-brand/20" />
          <Button type="submit" disabled={busy || !input.trim()}>{busy ? <Spinner /> : "Ask"}</Button>
        </form>
      </div>

      <div className="space-y-4 xl:sticky xl:top-6 xl:self-start">
        <Card title="LangGraph workflow"
          actions={<div className="flex items-center gap-2">
            {workflowStatus}
            <button onClick={() => setBigGraph(true)} className="rounded-md border border-slate-200 px-2 py-0.5 text-xs font-medium text-ink-soft hover:bg-slate-50">Expand ⤢</button>
          </div>}>
          <GraphView steps={current?.steps || []} running={!!current?.running} done={!!current && !current.running} />
          {legend}
        </Card>
        {bigGraph && (
          <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 p-4" onClick={() => setBigGraph(false)}>
            <div className="max-h-[95vh] w-full max-w-4xl overflow-auto rounded-2xl bg-white p-6 shadow-2xl" onClick={(e) => e.stopPropagation()}>
              <div className="mb-3 flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-lg font-semibold text-ink">LangGraph workflow</h2>
                  {current && <p className="max-w-2xl truncate text-sm text-ink-mute">{current.question}</p>}
                </div>
                <div className="flex items-center gap-3">
                  {workflowStatus}
                  <button onClick={() => setBigGraph(false)} className="rounded-md border border-slate-200 px-2.5 py-1 text-sm hover:bg-slate-50">Close ✕</button>
                </div>
              </div>
              <div className="mx-auto max-w-3xl">
                <GraphView steps={current?.steps || []} running={!!current?.running} done={!!current && !current.running} />
              </div>
              {legend}
            </div>
          </div>
        )}
        <Card title="Agent trace">
          {current ? (
            <ol>{current.steps.map((s, i) => <StepView key={i} s={s} />)}{current.running && <li className="pl-4 text-xs text-ink-mute"><Spinner className="h-3 w-3" /> running…</li>}</ol>
          ) : <p className="text-xs text-ink-mute">Each LangGraph node appears here as it runs.</p>}
        </Card>
        <Card title="Settings">
          <div className="space-y-3 text-sm">
            <label className="flex items-center justify-between gap-2">
              <span>Guardrails</span>
              <input type="checkbox" checked={settings.guardrails} onChange={(e) => setSettings({ ...settings, guardrails: e.target.checked })} className="h-4 w-4 accent-brand" />
            </label>
            <label className="flex items-center justify-between gap-2" title="A cross-encoder re-scores the 20 fused candidates and keeps the best top-k">
              <span>Rerank (cross-encoder)</span>
              <input type="checkbox" checked={settings.rerank} onChange={(e) => setSettings({ ...settings, rerank: e.target.checked })} className="h-4 w-4 accent-brand" />
            </label>
            <label className="flex items-center justify-between gap-2" title="The LLM writes a hypothetical answer passage; the vector search embeds it instead of the question (one extra LLM call)">
              <span>HyDE query expansion</span>
              <input type="checkbox" checked={settings.hyde} onChange={(e) => setSettings({ ...settings, hyde: e.target.checked })} className="h-4 w-4 accent-brand" />
            </label>
            <label className="block">
              <span className="text-xs text-ink-mute">Retrieval mode</span>
              <div className="mt-1 flex gap-1">
                {["hybrid", "dense", "bm25"].map((m) => (
                  <button key={m} onClick={() => setSettings({ ...settings, retrieval_mode: m })}
                    className={`flex-1 rounded-md border px-2 py-1 text-xs ${settings.retrieval_mode === m ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-200"}`}>{m}</button>
                ))}
              </div>
            </label>
            <label className="block">
              <span className="text-xs text-ink-mute">Chunks retrieved (top-k): {settings.top_k}</span>
              <input type="range" min={2} max={10} value={settings.top_k} onChange={(e) => setSettings({ ...settings, top_k: +e.target.value })} className="w-full accent-brand" />
            </label>
            {settings.retrieval_mode === "hybrid" && (
              <label className="block">
                <span className="text-xs text-ink-mute">Dense weight α: {settings.alpha.toFixed(1)} (1 = vectors only)</span>
                <input type="range" min={0} max={1} step={0.1} value={settings.alpha} onChange={(e) => setSettings({ ...settings, alpha: +e.target.value })} className="w-full accent-brand" />
              </label>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
