"""Shared setup for the report experiments (no DeepEval, no LLM judge).

* Forces DOC_SOURCE=files so the experiments do not need the Docker CDC stack.
* Vectors are kept in an on-disk Qdrant (data/qdrant_experiments), so only the first run embeds the corpus.
* LangSmith tracing is off: experiment runs should not mix with the app's traces.
Import this module BEFORE anything from app.*.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
os.environ["DOC_SOURCE"] = "files"
os.environ["QDRANT_URL"] = ""
os.environ["LANGSMITH_TRACING"] = "false"
os.environ["LANGCHAIN_TRACING_V2"] = "false"
sys.path.insert(0, str(ROOT / "backend"))

from app import config, rag  # noqa: E402

RESULTS_DIR = ROOT / "eval" / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)
LOCAL_QDRANT = ROOT / "data" / "qdrant_experiments"


def build_index():
    """HybridIndex over knowledge/ with an on-disk local Qdrant (incremental: a re-run embeds nothing)."""
    from qdrant_client import QdrantClient

    rag._make_client = lambda: (QdrantClient(path=str(LOCAL_QDRANT)), f"local on-disk Qdrant ({LOCAL_QDRANT.name})")
    t = time.perf_counter()
    idx = rag.HybridIndex()
    rag._index = idx  # graph nodes call rag.get_index()
    print(f"[index] {len(idx.chunks)} chunks, {idx.sync_stats}, {time.perf_counter() - t:.0f} s", flush=True)
    return idx


def golden() -> list[dict]:
    return json.loads(config.GOLDEN_PATH.read_text(encoding="utf-8"))


def labels() -> dict:
    data = json.loads((ROOT / "eval" / "retrieval_labels.json").read_text(encoding="utf-8"))
    return {k: v for k, v in data.items() if not k.startswith("_")}


def matches(item: dict, source: str, text: str) -> bool:
    low = text.lower()
    return source.startswith(item["source"]) and all(p.lower() in low for p in item["all"])


def write_json(name: str, data) -> Path:
    path = RESULTS_DIR / name
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def write_md(name: str, text: str) -> Path:
    path = RESULTS_DIR / name
    path.write_text(text, encoding="utf-8")
    return path


def md_table(headers: list[str], rows: list[list]) -> str:
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join("---" for _ in headers) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)
