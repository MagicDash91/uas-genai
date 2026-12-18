"use client";
import { useEffect, useState } from "react";
import { Badge, Button, Card, ErrorBox, PageHeader, Spinner } from "@/components/ui";
import { API, getJSON, postJSON, upload } from "@/lib/api";

export default function Knowledge() {
  const [kb, setKb] = useState<any>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [scan, setScan] = useState<string | null>(null);
  const [query, setQuery] = useState("What is the budget cap for retention offers?");
  const [mode, setMode] = useState("hybrid");
  const [alpha, setAlpha] = useState(0.7);
  const [rerank, setRerank] = useState(false);
  const [hits, setHits] = useState<any[] | null>(null);
  const [searching, setSearching] = useState(false);

  const load = () => getJSON("/api/knowledge").then(setKb).catch((e) => setError(e.message));
  useEffect(() => { load(); }, []);

  async function onUpload(f?: File) {
    if (!f) return;
    setBusy(true); setError(null);
    try {
      const r = await upload("/api/knowledge/upload", f);
      setKb({ ...r, embedding_model: kb?.embedding_model, vector_store: kb?.vector_store });
      const fl = r.security?.flagged_pages || [];
      setScan(fl.length ? `${f.name}: ${fl.length} page(s) look like prompt-injection attempts and will be removed by the context guard before reaching the LLM: ` + fl.map((x: any) => `p.${x.page} (${x.reason})`).join(", ")
                        : `${f.name}: security scan passed (no prompt-injection patterns found).`);
    } catch (e: any) { setError(e.message); }
    setBusy(false);
  }
  async function remove(name: string) {
    if (!confirm(`Remove ${name} from the knowledge base?`)) return;
    const r = await fetch(`${API}/api/knowledge/${encodeURIComponent(name)}`, { method: "DELETE" });
    if (r.ok) load();
  }
  async function search() {
    setSearching(true);
    try { setHits(await postJSON("/api/knowledge/search", { query, mode, alpha, k: 5, rerank })); } catch (e: any) { setError(e.message); }
    setSearching(false);
  }

  return (
    <div>
      <PageHeader title="Knowledge Base"
        subtitle="PDF and PowerPoint documents used by the RAG agent. They are split into chunks, embedded with a local multilingual model into Qdrant, and also indexed with BM25 for hybrid search."
        actions={<label className="cursor-pointer rounded-lg bg-brand px-3.5 py-2 text-sm font-medium text-white hover:bg-brand-dark">
          {busy ? <Spinner /> : "Upload PDF / PPTX"}
          <input type="file" accept=".pdf,.pptx" className="hidden" onChange={(e) => onUpload(e.target.files?.[0])} />
        </label>} />
      <ErrorBox error={error} />
      {scan && <div className={`mb-4 rounded-lg border px-3 py-2 text-sm ${scan.includes("passed") ? "border-emerald-200 bg-emerald-50 text-emerald-800" : "border-amber-200 bg-amber-50 text-amber-900"}`}>{scan}</div>}
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.2fr)]">
        <Card title={kb ? `${kb.documents.length} documents · ${kb.chunks} chunks` : "Documents"}>
          {!kb ? <div className="flex items-center gap-2 text-sm text-ink-mute"><Spinner /> Building index (first start loads the embedding model)…</div> : (
            <ul className="divide-y divide-slate-100">
              {kb.documents.map((d: any) => (
                <li key={d.name} className="flex items-center justify-between gap-3 py-2.5">
                  <div className="min-w-0">
                    <a href={`${API}/api/knowledge/file/${encodeURIComponent(d.name)}`} target="_blank" rel="noreferrer" className="block truncate text-sm font-medium text-brand hover:underline">{d.name}</a>
                    <div className="mt-0.5 flex gap-1.5 text-xs text-ink-mute">
                      <Badge tone={d.kind === "pdf" ? "red" : "amber"}>{d.kind.toUpperCase()}</Badge>
                      <span>{d.pages} {d.kind === "pptx" ? "slides" : "pages"} · {d.chunks} chunks · {(d.size / 1024).toFixed(0)} KB</span>
                    </div>
                  </div>
                  <button onClick={() => remove(d.name)} className="text-xs text-ink-mute hover:text-rose-600">remove</button>
                </li>
              ))}
            </ul>
          )}
          {kb && <div className="mt-3 space-y-0.5 text-xs text-ink-mute">
            <p>Embeddings: <span className="font-mono">{kb.embedding_model}</span></p>
            {kb.vector_store && <p>Vector DB: <span className="font-medium text-ink-soft">{kb.vector_store}</span></p>}
            {kb.sync && <p>Last sync: {kb.sync.embedded} embedded · {kb.sync.reused} reused · {kb.sync.deleted} deleted</p>}
          </div>}
        </Card>

        <Card title="Retrieval playground">
          <div className="space-y-3">
            <div className="flex gap-2">
              <input value={query} onChange={(e) => setQuery(e.target.value)} onKeyDown={(e) => e.key === "Enter" && search()}
                className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-brand" />
              <Button onClick={search} disabled={searching || !query.trim()}>{searching ? <Spinner /> : "Search"}</Button>
            </div>
            <div className="flex flex-wrap items-center gap-3 text-xs">
              {["hybrid", "dense", "bm25"].map((m) => (
                <button key={m} onClick={() => setMode(m)} className={`rounded-md border px-2 py-1 ${mode === m ? "border-brand bg-brand-soft text-brand-dark" : "border-slate-200"}`}>{m}</button>
              ))}
              {mode === "hybrid" && <label className="flex items-center gap-2">α {alpha.toFixed(1)}<input type="range" min={0} max={1} step={0.1} value={alpha} onChange={(e) => setAlpha(+e.target.value)} className="accent-brand" /></label>}
              <label className="flex items-center gap-1.5" title="Cross-encoder re-scores the 20 fused candidates"><input type="checkbox" checked={rerank} onChange={(e) => setRerank(e.target.checked)} className="accent-brand" /> rerank</label>
            </div>
            {hits && (
              <ol className="space-y-2">
                {hits.map((h, i) => (
                  <li key={h.chunk_id} className="rounded-lg border border-slate-200 p-3 text-xs">
                    <div className="mb-1 flex flex-wrap items-center gap-1.5">
                      <span className="font-semibold">#{i + 1}</span>
                      <span className="font-medium text-ink">{h.source}</span>
                      <span className="text-ink-mute">{h.kind === "pptx" ? "slide" : "page"} {h.page}</span>
                      {h.rerank_score != null ? <><Badge tone="violet">rerank {h.rerank_score}</Badge><Badge>fusion #{h.fusion_rank}</Badge></> : <Badge tone="teal">score {h.score}</Badge>}
                      <Badge>dense #{h.dense_rank ?? "-"}</Badge>
                      <Badge>bm25 #{h.bm25_rank ?? "-"}</Badge>
                    </div>
                    <div className="line-clamp-5 whitespace-pre-line text-ink-mute">{h.content}</div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </Card>
      </div>
    </div>
  );
}
