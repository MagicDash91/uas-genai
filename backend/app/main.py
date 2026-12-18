"""FastAPI backend for the Telco Customer Churn Analysis Copilot.

Run:  cd backend && uvicorn app.main:app --port 8030
"""
import json
import tempfile
import threading
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from pydantic import BaseModel

from . import automation, config, data, documents, evaluation, rag
from .graph import stream_question

app = FastAPI(title="Telco Churn Analysis Copilot", version="1.0")
app.add_middleware(CORSMiddleware, allow_origins=config.CORS_ORIGINS, allow_methods=["*"], allow_headers=["*"])


@app.on_event("startup")
def _warm_up() -> None:
    data.ensure_db()
    threading.Thread(target=rag.get_index, daemon=True).start()  # load the embedding model in the background


def _sse(events):
    for e in events:
        yield f"data: {json.dumps(e, ensure_ascii=False, default=str)}\n\n"


SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}


# ---------------------------------------------------------------- health
@app.get("/api/health")
def health():
    return {"status": "ok", "model": config.LLM_MODEL, "judge_model": config.JUDGE_MODEL,
            "mcp": __import__("app.mcp_client", fromlist=["label"]).label(),
            "api_key": bool(config.ANTHROPIC_API_KEY), "rows": len(data.load_df()),
            "documents": len(documents.list_documents()),
            "reranker": config.RERANK_MODEL,
            "langsmith": {"enabled": config.LANGSMITH_TRACING, "project": config.LANGSMITH_PROJECT}}


# ---------------------------------------------------------------- copilot
class Ask(BaseModel):
    question: str
    settings: dict | None = None


@app.post("/api/chat")
def chat(body: Ask):
    if not body.question.strip():
        raise HTTPException(400, "Empty question")
    return StreamingResponse(_sse(stream_question(body.question.strip()[:2000], body.settings)),
                             media_type="text/event-stream", headers=SSE_HEADERS)


# ---------------------------------------------------------------- dataset
@app.get("/api/dataset/profile")
def dataset_profile():
    return data.profile()


@app.get("/api/dataset/sample")
def dataset_sample(limit: int = 20):
    return json.loads(data.load_df().head(max(1, min(limit, 100))).to_json(orient="records"))


@app.post("/api/dataset/upload")
async def dataset_upload(file: UploadFile = File(...)):
    if not file.filename.lower().endswith(".csv"):
        raise HTTPException(400, "Upload a .csv file with the IBM Telco churn columns")
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "upload.csv"
        p.write_bytes(await file.read())
        if config.CUSTOMER_SOURCE == "postgres":
            # CDC mode: Postgres is the source of truth; the customer consumer updates SQLite from the events.
            import pandas as pd

            from . import pgstore

            try:
                df = data.clean(pd.read_csv(p))[pgstore.CUSTOMER_COLUMNS]
            except ValueError as e:
                raise HTTPException(400, str(e)) from e
            stats = pgstore.replace_customers(df.astype(object).where(df.notna(), None).to_dict("records"))
            return {"rows": len(df), "cdc": stats}
        try:
            prof = data.replace_dataset(p)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
    return {"rows": prof["rows"], "churn_rate_pct": prof["churn_rate_pct"]}


# ---------------------------------------------------------------- knowledge base
@app.get("/api/knowledge")
def knowledge():
    idx = rag.get_index()
    return {"documents": idx.documents, "chunks": len(idx.chunks), "embedding_model": config.EMBEDDING_MODEL,
            "vector_store": idx.vector_store, "sync": idx.sync_stats}


@app.post("/api/knowledge/upload")
async def knowledge_upload(file: UploadFile = File(...)):
    try:
        path = documents.save_upload(file.filename, await file.read())
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    # Document-side guardrail at ingestion: pages that look like prompt-injection attempts are reported.
    # They stay searchable for auditing, but the ContextGuard node drops them before they reach the LLM.
    from .guardrails import scan_units

    security = {"flagged_pages": scan_units(documents.load_units([path]))}
    if config.DOC_SOURCE == "postgres":
        # CDC mode: write the pages to Postgres; Debezium -> Kafka -> kb_indexer embeds them within seconds.
        from . import pgstore

        units = documents.load_units([path])
        stats = pgstore.upsert_document(path.name, documents.SUPPORTED[path.suffix.lower()],
                                        [(u["page"], u["text"]) for u in units])
        idx = rag.get_index()
        return {"documents": idx.documents, "chunks": len(idx.chunks), "cdc": stats, "security": security}
    idx = rag.rebuild_index()
    return {"documents": idx.documents, "chunks": len(idx.chunks), "security": security}


@app.delete("/api/knowledge/{name}")
def knowledge_delete(name: str):
    p = config.KNOWLEDGE_DIR / Path(name).name
    if config.DOC_SOURCE == "postgres":
        from . import pgstore

        pgstore.delete_document(p.name)
        p.unlink(missing_ok=True)
        idx = rag.get_index()
        return {"documents": idx.documents, "chunks": len(idx.chunks)}
    if not p.exists():
        raise HTTPException(404, "Not found")
    p.unlink()
    idx = rag.rebuild_index()
    return {"documents": idx.documents, "chunks": len(idx.chunks)}


@app.get("/api/knowledge/file/{name}")
def knowledge_file(name: str):
    p = config.KNOWLEDGE_DIR / Path(name).name
    if not p.exists() or p.suffix.lower() not in documents.SUPPORTED:
        raise HTTPException(404, "Not found")
    return FileResponse(p, filename=p.name)


class Search(BaseModel):
    query: str
    mode: str = "hybrid"
    k: int = 5
    alpha: float = config.HYBRID_ALPHA
    rerank: bool = False


@app.post("/api/knowledge/search")
def knowledge_search(body: Search):
    s = config.merge_settings({"retrieval_mode": body.mode, "top_k": body.k, "alpha": body.alpha, "rerank": body.rerank})
    return rag.get_index().search(body.query, k=s["top_k"], mode=s["retrieval_mode"], alpha=s["alpha"],
                                  rerank=s["rerank"])


# ---------------------------------------------------------------- automation
@app.post("/api/auto-analysis")
def auto_analysis():
    return StreamingResponse(_sse(automation.stream_auto_analysis()), media_type="text/event-stream",
                             headers=SSE_HEADERS)


class Trigger(BaseModel):
    reason: str = "manual trigger"


@app.post("/api/auto-analysis/trigger")
def auto_analysis_trigger(body: Trigger):
    """Start the automated analysis in the background (called by cdc/customer_consumer.py on a KPI alert)."""
    return automation.start_background(body.reason[:500])


# ---------------------------------------------------------------- change data capture
@app.get("/api/cdc/status")
def cdc_status():
    from . import cdc

    connector = None
    if config.DOC_SOURCE == "postgres" or config.CUSTOMER_SOURCE == "postgres":
        try:
            import requests

            connector = requests.get("http://localhost:8083/connectors/churn-cdc/status", timeout=2).json()
        except Exception as e:
            connector = {"error": f"Kafka Connect not reachable ({type(e).__name__})"}
    return {
        "doc_source": config.DOC_SOURCE, "customer_source": config.CUSTOMER_SOURCE,
        "topics": {"documents": config.CDC_DOC_TOPIC, "customers": config.CDC_CUSTOMER_TOPIC},
        "kafka": config.KAFKA_BOOTSTRAP, "connector": connector,
        "kb_indexer": cdc.read_state("kb_indexer"), "customer_consumer": cdc.read_state("customer_consumer"),
        "kpis": data.kpis(), "target_pct": config.CHURN_TARGET_PCT, "alert_delta_pts": config.ALERT_DELTA_PTS,
        "background_analysis": automation._bg_running,
    }


@app.get("/api/reports")
def reports():
    return automation.list_reports()


@app.get("/api/reports/{report_id}")
def report(report_id: str):
    r = automation.get_report(report_id)
    if not r:
        raise HTTPException(404, "Report not found")
    return r


@app.get("/api/reports/{report_id}/markdown", response_class=PlainTextResponse)
def report_md(report_id: str):
    r = automation.get_report(report_id)
    if not r:
        raise HTTPException(404, "Report not found")
    return PlainTextResponse(r["markdown"], headers={"Content-Disposition": f'attachment; filename="churn-review-{report_id}.md"'})


# ---------------------------------------------------------------- evaluation
@app.get("/api/eval/golden")
def eval_golden():
    return evaluation.load_golden()


class EvalRun(BaseModel):
    routes: list[str] | None = None
    limit: int | None = None
    judge_model: str | None = None
    case_ids: list[str] | None = None


@app.post("/api/eval/run")
def eval_run(body: EvalRun):
    try:
        return evaluation.start_run(body.routes, body.limit, body.judge_model, body.case_ids)
    except (RuntimeError, ValueError) as e:
        raise HTTPException(409, str(e)) from e


@app.get("/api/eval/status")
def eval_status():
    s = evaluation.status()
    if not s:
        return {"status": "idle"}
    return {k: s.get(k) for k in ("id", "status", "done", "total", "judge_model", "error")}


@app.get("/api/eval/runs")
def eval_runs():
    return {"runs": evaluation.list_runs(), "judge_choices": evaluation.JUDGE_CHOICES,
            "default_judge": config.JUDGE_MODEL}


@app.get("/api/eval/runs/{run_id}")
def eval_run_detail(run_id: str):
    r = evaluation.get_run(run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    return r
