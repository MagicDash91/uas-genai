"""Central configuration, loaded from the project's .env (never hardcode API keys)."""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")  # optional: enables the TavilySearch web tool
LLM_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-haiku-5-5")
JUDGE_MODEL = os.getenv("EVAL_JUDGE_MODEL", "claude-sonnet-5-5")
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2")

DATA_DIR = ROOT / "data"
CSV_PATH = DATA_DIR / "telco_churn.csv"
DB_PATH = DATA_DIR / "telco.db"
REPORTS_DIR = DATA_DIR / "reports"
KNOWLEDGE_DIR = ROOT / "knowledge"  # PDF / PPTX documents for RAG
EVAL_DIR = ROOT / "eval"
GOLDEN_PATH = EVAL_DIR / "golden.json"
RUNS_DIR = EVAL_DIR / "runs"

# Retrieval (hybrid = BM25 keywords + Qdrant vectors, weighted score fusion as measured in the UTS project)
CHUNK_SIZE = 1400  # PDF tables extract one cell per line; small chunks split table rows mid-sentence
CHUNK_OVERLAP = 250
TOP_K = 5
RETRIEVAL_CANDIDATES = 20
HYBRID_ALPHA = 0.7
MAX_ITERATIONS = 1  # how often the RAG path may rewrite its query
# Reranking: hybrid search returns RETRIEVAL_CANDIDATES chunks, a local multilingual cross-encoder scores each
# (question, chunk) pair and the best top_k are kept. Targets the low Contextual Relevancy in the DeepEval runs.
RERANK_MODEL = os.getenv("RERANK_MODEL", "BAAI/bge-reranker-v2-m3")
RERANK_MAX_LENGTH = int(os.getenv("RERANK_MAX_LENGTH", "512"))
# HyDE: the LLM writes a short hypothetical answer passage; the dense search embeds that passage instead of the
# question (BM25 and the reranker still use the question). Off by default: it costs one extra LLM call.

# Observability: LangSmith tracing of the LangGraph run, every Claude call, retrieval, reranking and tools.
# Enabled with LANGSMITH_TRACING=true + LANGSMITH_API_KEY in .env (read by the langsmith SDK itself).
LANGSMITH_TRACING = os.getenv("LANGSMITH_TRACING", os.getenv("LANGCHAIN_TRACING_V2", "")).lower() == "true" \
    and bool(os.getenv("LANGSMITH_API_KEY") or os.getenv("LANGCHAIN_API_KEY"))
LANGSMITH_PROJECT = os.getenv("LANGSMITH_PROJECT", os.getenv("LANGCHAIN_PROJECT", "uas-genai-churn-copilot"))
os.environ.setdefault("LANGSMITH_PROJECT", LANGSMITH_PROJECT)

# Input guard: "confirm" (v2.1, default) = a prompt-injection regex hit is passed to the LLM intent check, which
# decides; "block" (v2) = a regex hit blocks at once. v2 blocked 4 of 6 harmless "tricky" analyst questions
# (eval/results/security_v1_v2.md), so v2.1 trades one LLM call on regex hits for fewer false refusals.
GUARD_REGEX_MODE = os.getenv("GUARD_REGEX_MODE", "confirm").lower()

# Data agents
AGENT_MAX_ATTEMPTS = 3
PYTHON_TIMEOUT_S = 90
SQL_MAX_ROWS = 200

# USD per million tokens (input, output), for the cost shown in the UI.
PRICES = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-sonnet-5-5": (2.00, 10.00),
    "claude-opus-5-5": (4.00, 20.00),
}

# Vector database. Empty QDRANT_URL = in-memory Qdrant inside the backend (rebuilt on every start).
# Set it (e.g. http://localhost:6333, see docker-compose.yml) for a persistent Qdrant server that several
# backend processes share; only new/changed chunks are embedded on start-up.
QDRANT_URL = os.getenv("QDRANT_URL", "").strip()
QDRANT_API_KEY = os.getenv("QDRANT_API_KEY", "") or None
QDRANT_COLLECTION = os.getenv("QDRANT_COLLECTION", "churn_kb")

# ---- Change data capture (optional, see cdc/ and docker-compose.yml profile "cdc") ----
# DOC_SOURCE      files    : PDF/PPTX in knowledge/ are indexed by the backend itself (default)
#                 postgres : pages live in Postgres; Debezium -> Kafka -> cdc/kb_indexer.py -> Qdrant server
# CUSTOMER_SOURCE csv      : data/telco_churn.csv -> SQLite (default)
#                 postgres : customers live in Postgres; Debezium -> Kafka -> cdc/customer_consumer.py -> SQLite
DOC_SOURCE = os.getenv("DOC_SOURCE", "files").lower()
CUSTOMER_SOURCE = os.getenv("CUSTOMER_SOURCE", "csv").lower()
POSTGRES_DSN = os.getenv("POSTGRES_DSN", "postgresql://churn:churn@localhost:5433/churn")
KAFKA_BOOTSTRAP = os.getenv("KAFKA_BOOTSTRAP", "localhost:29092")
CDC_DOC_TOPIC = os.getenv("CDC_DOC_TOPIC", "churn.public.document_pages")  # <topic.prefix>.<schema>.<table>
CDC_CUSTOMER_TOPIC = os.getenv("CDC_CUSTOMER_TOPIC", "churn.public.customers")
CDC_COLLECTION = QDRANT_COLLECTION + "_cdc"  # separate from the files-mode collection
CDC_REFRESH_S = float(os.getenv("CDC_REFRESH_S", "5"))  # how often the live index re-checks Qdrant
CDC_STATE_DIR = DATA_DIR / "cdc"  # consumers write their status here; the UI reads it
CHURN_TARGET_PCT = float(os.getenv("CHURN_TARGET_PCT", "20"))  # KPI Handbook corporate target
ALERT_DELTA_PTS = float(os.getenv("ALERT_DELTA_PTS", "0.5"))  # re-run the analysis when churn rises this much
ALERT_COOLDOWN_S = float(os.getenv("ALERT_COOLDOWN_S", "600"))
BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8030")

# MCP server (app/mcp_server.py). Empty MCP_URL = in-memory transport; set e.g. http://127.0.0.1:8040/mcp to use
# a separately running server (python -m app.mcp_server --http).
MCP_URL = os.getenv("MCP_URL", "").strip()
MCP_PORT = int(os.getenv("MCP_PORT", "8040"))

CORS_ORIGINS = os.getenv("CORS_ORIGINS", "http://localhost:3030,http://127.0.0.1:3030").split(",")


def default_settings() -> dict:
    """Per-request settings (sent by the UI); never stored globally so users don't affect each other."""
    return {"guardrails": True, "top_k": TOP_K, "retrieval_mode": "hybrid", "alpha": HYBRID_ALPHA,
            "rerank": True, "hyde": False}


def merge_settings(raw: dict | None) -> dict:
    s = default_settings()
    for k, v in (raw or {}).items():
        if k in s and v is not None:
            if isinstance(s[k], bool):  # bool("false") would be True
                s[k] = v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
            else:
                s[k] = type(s[k])(v)
    s["top_k"] = max(1, min(10, s["top_k"]))
    s["alpha"] = max(0.0, min(1.0, s["alpha"]))
    if s["retrieval_mode"] not in ("hybrid", "dense", "bm25"):
        s["retrieval_mode"] = "hybrid"
    return s
