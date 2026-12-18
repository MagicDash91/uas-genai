"""Hybrid retrieval over the PDF/PPTX knowledge base: BM25 keywords + Qdrant vectors, weighted fusion.

The UTS benchmark showed weighted min-max fusion (alpha 0.7 on the dense side) beats both plain
RRF and dense-only on mixed Indonesian/English questions, so it is the default here too.

Two document sources (config.DOC_SOURCE):
* files    : HybridIndex - the backend reads knowledge/*.pdf|pptx and syncs them into Qdrant (a persistent
             server when QDRANT_URL is set, otherwise in memory); only new/changed chunks are embedded.
* postgres : LiveHybridIndex - pages live in Postgres, Debezium + Kafka + cdc/kb_indexer.py keep a Qdrant
             server in sync, and the backend re-reads Qdrant every CDC_REFRESH_S seconds (BM25 rebuilt).

Index state (chunks, id lookup, BM25) is swapped as one object, so a search running during a refresh
never mixes two versions.
"""
import hashlib
import re
import threading
import time
from types import SimpleNamespace

from functools import lru_cache

import numpy as np
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langsmith import traceable
from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Okapi

from . import config
from .documents import list_documents, load_units
from .llm import get_embeddings

_STOP = set(
    """yang dan di ke dari untuk dengan atau pada dalam ini itu adalah akan oleh sebagai juga tidak
    dapat bisa ada apa apakah bagaimana berapa siapa kapan mana saja harus jika kami anda kita
    the a an of to and or in on for is are was be by with as that this what how which who when
    does do can should must if""".split()
)


def tokenize(text: str) -> list[str]:
    out = []
    for t in re.findall(r"\w+", text.lower()):
        if t in _STOP or (len(t) < 2 and not t.isdigit()):
            continue
        if len(t) > 6 and t.endswith("nya"):
            t = t[:-3]
        out.append(t)
    return out


_splitter = RecursiveCharacterTextSplitter(chunk_size=config.CHUNK_SIZE, chunk_overlap=config.CHUNK_OVERLAP)


def chunk_unit(source: str, page: int, kind: str, text: str) -> list[dict]:
    """Chunks of one PDF page / PPTX slide with deterministic ids and content hashes.
    Shared by the backend (files mode) and cdc/kb_indexer.py (postgres mode) so both produce identical chunks."""
    out = []
    for i, t in enumerate(x for x in _splitter.split_text(text) if x.strip()):
        out.append({"chunk_id": int(hashlib.sha1(f"{source}|{page}|{i}".encode()).hexdigest()[:15], 16),
                    "source": source, "page": int(page), "kind": kind, "text": t,
                    # the hash includes the model, so switching embedding models re-embeds everything
                    "hash": hashlib.sha1(f"{config.EMBEDDING_MODEL}|{t}".encode()).hexdigest()[:16]})
    return out


def ensure_collection(client: QdrantClient, name: str, dim: int) -> None:
    if client.collection_exists(name):
        if client.get_collection(name).config.params.vectors.size == dim:
            return
        client.delete_collection(name)
    client.create_collection(name, vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE))
    for field, kind in (("source", models.PayloadSchemaType.KEYWORD), ("page", models.PayloadSchemaType.INTEGER)):
        try:
            client.create_payload_index(name, field, kind)
        except Exception:  # in-memory Qdrant ignores payload indexes
            pass


def scroll_all(client: QdrantClient, name: str, payload) -> list:
    points, offset = [], None
    while True:
        batch, offset = client.scroll(name, limit=1000, offset=offset, with_payload=payload, with_vectors=False)
        points.extend(batch)
        if offset is None:
            return points


def server_client() -> QdrantClient:
    client = QdrantClient(url=config.QDRANT_URL, api_key=config.QDRANT_API_KEY, timeout=10, check_compatibility=False)
    client.get_collections()  # fail fast if the server is down
    return client


def _make_client() -> tuple[QdrantClient, str]:
    """Qdrant server when QDRANT_URL is set and reachable, otherwise in-memory (with the reason)."""
    if config.QDRANT_URL:
        try:
            return server_client(), f"Qdrant server {config.QDRANT_URL} (persistent, collection '{config.QDRANT_COLLECTION}')"
        except Exception as e:
            print(f"[rag] Qdrant server {config.QDRANT_URL} unreachable ({type(e).__name__}); using in-memory Qdrant")
            return QdrantClient(":memory:"), f"in-memory Qdrant (server {config.QDRANT_URL} unreachable)"
    return QdrantClient(":memory:"), "in-memory Qdrant (set QDRANT_URL for a persistent server)"


class _SearchMixin:
    """Search over self.s (SimpleNamespace(chunks, by_id, bm25)), self.client / self.collection / self.embeddings."""

    @staticmethod
    def _state(chunks: list[dict]) -> SimpleNamespace:
        return SimpleNamespace(chunks=chunks, by_id={c["chunk_id"]: c for c in chunks},
                               bm25=BM25Okapi([tokenize(c["text"]) for c in chunks]) if chunks else None)

    @property
    def chunks(self) -> list[dict]:
        return self.s.chunks

    def dense_search(self, query: str, n: int) -> list[tuple[int, float]]:
        if not self.s.chunks:
            return []
        res = self.client.query_points(self.collection, query=self.embeddings.embed_query(query), limit=n)
        return [(int(p.id), float(p.score)) for p in res.points]

    def bm25_search(self, query: str, n: int, s: SimpleNamespace | None = None) -> list[tuple[int, float]]:
        s = s or self.s
        tokens = tokenize(query)
        if not tokens or s.bm25 is None:
            return []
        scores = s.bm25.get_scores(tokens)
        return [(s.chunks[i]["chunk_id"], float(scores[i])) for i in np.argsort(-scores)[:n] if scores[i] > 0]

    def search(self, query: str, k: int = config.TOP_K, mode: str = "hybrid",
               alpha: float = config.HYBRID_ALPHA, rerank: bool = False, dense_query: str | None = None) -> list[dict]:
        """Fused search. rerank: score the RETRIEVAL_CANDIDATES fused hits with the cross-encoder, keep the best k.
        dense_query: text to embed instead of the query (HyDE passage); BM25 and the reranker keep the query."""
        return _traced_search(self, query, k, mode, alpha, rerank, dense_query)

    def _fused(self, query: str, k: int, mode: str, alpha: float, dense_query: str | None) -> list[dict]:
        s = self.s  # one consistent snapshot for the whole search
        n = max(config.RETRIEVAL_CANDIDATES, k)
        lists = {"dense": self.dense_search(dense_query or query, n) if mode != "bm25" else [],
                 "bm25": self.bm25_search(query, n, s) if mode != "dense" else []}
        weights = {"dense": alpha, "bm25": 1 - alpha} if mode == "hybrid" else {"dense": 1.0, "bm25": 1.0}
        fused: dict[int, dict] = {}
        for name, hits in lists.items():
            if not hits:
                continue
            lo, hi = min(sc for _, sc in hits), max(sc for _, sc in hits)
            for rank, (cid, raw) in enumerate(hits, 1):
                f = fused.setdefault(cid, {"score": 0.0, "dense_rank": None, "bm25_rank": None})
                f[f"{name}_rank"] = rank
                f["score"] += weights[name] * ((raw - lo) / (hi - lo) if hi > lo else 1.0)
        # by_id filter: a vector hit can be newer than this snapshot (another process / the CDC indexer wrote it)
        ranked = [kv for kv in sorted(fused.items(), key=lambda kv: -kv[1]["score"]) if kv[0] in s.by_id][:k]
        return [{"chunk_id": str(cid), "source": s.by_id[cid]["source"], "page": s.by_id[cid]["page"],
                 "kind": s.by_id[cid]["kind"], "content": s.by_id[cid]["text"], "score": round(f["score"], 4),
                 "dense_rank": f["dense_rank"], "bm25_rank": f["bm25_rank"], "fusion_rank": r}
                for r, (cid, f) in enumerate(ranked, 1)]


# ---------------------------------------------------------------- reranking (cross-encoder)
_rerank_lock = threading.Lock()


@lru_cache(maxsize=1)
def get_reranker():
    """Local multilingual cross-encoder (no API key, no cost); loaded on first use."""
    from sentence_transformers import CrossEncoder

    return CrossEncoder(config.RERANK_MODEL, max_length=config.RERANK_MAX_LENGTH)


def _retriever_outputs(hits: list[dict]) -> dict:
    """LangSmith shows retriever runs as documents with metadata."""
    return {"documents": [{"page_content": h["content"][:1500], "type": "Document",
                           "metadata": {k: h.get(k) for k in ("source", "page", "score", "rerank_score",
                                                              "fusion_rank", "dense_rank", "bm25_rank")}}
                          for h in hits]}


@traceable(run_type="retriever", name="Rerank (cross-encoder)", process_outputs=_retriever_outputs,
           process_inputs=lambda i: {"query": i.get("query"), "candidates": len(i.get("hits") or []), "k": i.get("k")})
def rerank(query: str, hits: list[dict], k: int) -> list[dict]:
    """Score every (query, chunk) pair with the cross-encoder and keep the best k (fusion_rank shows the old order)."""
    if not hits:
        return []
    with _rerank_lock:  # the model is shared between request threads
        scores = get_reranker().predict([(query, h["content"]) for h in hits], batch_size=8, show_progress_bar=False)
    order = sorted(range(len(hits)), key=lambda i: -float(scores[i]))[:k]
    return [{**hits[i], "rerank_score": round(float(scores[i]), 4)} for i in order]


@traceable(run_type="retriever", name="Hybrid search", process_outputs=_retriever_outputs,
           process_inputs=lambda i: {k: i.get(k) for k in ("query", "k", "mode", "alpha", "rerank", "dense_query")})
def _traced_search(index, query: str, k: int, mode: str, alpha: float, rerank_on: bool,
                   dense_query: str | None) -> list[dict]:
    global _rerank_failed_at
    if not rerank_on or time.monotonic() - _rerank_failed_at < 300:  # model unavailable: retry every 5 min
        return index._fused(query, k, mode, alpha, dense_query)
    candidates = index._fused(query, max(config.RETRIEVAL_CANDIDATES, k), mode, alpha, dense_query)
    try:
        return rerank(query, candidates, k)
    except Exception as e:  # e.g. the model could not be downloaded: answer with the fused order instead
        _rerank_failed_at = time.monotonic()
        print(f"[rag] reranker unavailable ({type(e).__name__}: {str(e)[:150]}); using fused ranking")
        return candidates[:k]


_rerank_failed_at = -1e9


class HybridIndex(_SearchMixin):
    """files mode: the backend owns the index."""

    def __init__(self):
        self.collection = config.QDRANT_COLLECTION
        chunks = [c for u in load_units() for c in chunk_unit(u["source"], u["page"], u["kind"], u["text"])]
        self.s = self._state(chunks)
        self.embeddings = get_embeddings()
        self.client, self.vector_store = _make_client()
        self.sync_stats = self._sync()
        self.documents = [
            {"name": p.name, "kind": p.suffix.lower().lstrip("."), "size": p.stat().st_size,
             "pages": len({c["page"] for c in chunks if c["source"] == p.name}),
             "chunks": sum(1 for c in chunks if c["source"] == p.name)}
            for p in list_documents()
        ]

    def _sync(self) -> dict:
        """Make the collection hold exactly the current chunks: embed only new/changed ones, delete stale ones.
        With a persistent server a restart re-embeds nothing; in memory everything is new."""
        ensure_collection(self.client, self.collection, len(self.embeddings.embed_query("dimension probe")))
        existing = {int(p.id): (p.payload or {}).get("hash") for p in scroll_all(self.client, self.collection, ["hash"])}
        todo = [c for c in self.s.chunks if existing.get(c["chunk_id"]) != c["hash"]]
        if todo:
            vectors = self.embeddings.embed_documents([c["text"] for c in todo])
            for start in range(0, len(todo), 128):
                self.client.upsert(self.collection, points=[
                    models.PointStruct(id=c["chunk_id"], vector=vectors[start + i], payload=c)
                    for i, c in enumerate(todo[start:start + 128])
                ])
        stale = [pid for pid in existing if pid not in self.s.by_id]
        if stale:
            self.client.delete(self.collection, points_selector=models.PointIdsList(points=stale))
        return {"embedded": len(todo), "reused": len(self.s.chunks) - len(todo), "deleted": len(stale)}

    def refresh(self, force: bool = False) -> bool:
        return False


class LiveHybridIndex(_SearchMixin):
    """postgres mode: cdc/kb_indexer.py owns the Qdrant collection; this index only reads it.

    At most every CDC_REFRESH_S seconds (checked when a search runs) it reads chunk ids + hashes from Qdrant;
    when they changed it reloads the chunk texts from the payloads and rebuilds BM25.
    """

    def __init__(self, client: QdrantClient | None = None, embeddings=None):
        if client is None and not config.QDRANT_URL:
            raise RuntimeError("DOC_SOURCE=postgres needs a Qdrant server: set QDRANT_URL (docker compose up -d qdrant)")
        self.collection = config.CDC_COLLECTION
        self.client = client or server_client()
        self.embeddings = embeddings or get_embeddings()
        ensure_collection(self.client, self.collection, len(self.embeddings.embed_query("dimension probe")))
        self.vector_store = (f"Qdrant server {config.QDRANT_URL} (collection '{self.collection}', "
                             "kept in sync from Postgres by Debezium + Kafka)")
        self.s = self._state([])
        self.documents: list[dict] = []
        self.sync_stats = {"mode": "cdc", "last_refresh": None}
        self._signature, self._checked, self._lock = None, 0.0, threading.Lock()
        self.refresh(force=True)

    def refresh(self, force: bool = False) -> bool:
        if not force and time.monotonic() - self._checked < config.CDC_REFRESH_S:
            return False
        with self._lock:
            self._checked = time.monotonic()
            sig = hashlib.sha1("".join(sorted(f"{p.id}:{(p.payload or {}).get('hash')}" for p in
                                              scroll_all(self.client, self.collection, ["hash"]))).encode()).hexdigest()
            if sig == self._signature:
                return False
            chunks = sorted(({"chunk_id": int(p.id), **{k: p.payload[k] for k in ("source", "page", "kind", "text", "hash")}}
                             for p in scroll_all(self.client, self.collection, True)),
                            key=lambda c: (c["source"], c["page"], c["chunk_id"]))
            self.s = self._state(chunks)
            self.documents = [
                {"name": name, "kind": next(c["kind"] for c in chunks if c["source"] == name), "size": None,
                 "pages": len({c["page"] for c in chunks if c["source"] == name}),
                 "chunks": sum(1 for c in chunks if c["source"] == name)}
                for name in sorted({c["source"] for c in chunks})
            ]
            self._signature = sig
            self.sync_stats = {"mode": "cdc", "last_refresh": time.strftime("%Y-%m-%d %H:%M:%S"), "chunks": len(chunks)}
            return True

    def search(self, query: str, k: int = config.TOP_K, mode: str = "hybrid", alpha: float = config.HYBRID_ALPHA,
               rerank: bool = False, dense_query: str | None = None):
        try:
            self.refresh()
        except Exception as e:  # Qdrant hiccup: keep serving the last good snapshot
            print(f"[rag] live refresh failed: {e}")
        return super().search(query, k, mode, alpha, rerank, dense_query)


_index = None
_build_lock = threading.Lock()


def _new_index():
    return LiveHybridIndex() if config.DOC_SOURCE == "postgres" else HybridIndex()


def get_index():
    global _index
    if _index is None:
        with _build_lock:
            if _index is None:
                _index = _new_index()
    return _index


def rebuild_index():
    global _index
    if config.DOC_SOURCE == "postgres":
        idx = get_index()
        idx.refresh(force=True)
        return idx
    with _build_lock:
        _index = _new_index()  # atomic swap; searches in progress keep using the old object
    return _index


def format_context(chunks: list[dict], prefix: str = "KB") -> str:
    if not chunks:
        return "(no documents retrieved)"
    label = {"pdf": "page", "pptx": "slide"}
    return "\n\n".join(f"[{prefix}{i}] ({c['source']}, {label.get(c['kind'], 'page')} {c['page']})\n<<<\n{c['content']}\n>>>"
                       for i, c in enumerate(chunks, 1))
