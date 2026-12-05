"""Knowledge-base CDC consumer: Kafka topic churn.public.document_pages -> Qdrant server.

For each batch it keeps only the latest event per page, then for every page:
  1. chunks it exactly like the backend (rag.chunk_unit -> deterministic chunk ids + content hashes),
  2. embeds only chunks whose text is new or changed (same hash already in Qdrant = skipped),
  3. upserts them (the payload carries the text, so the backend can rebuild BM25 from Qdrant),
  4. deletes that page's points that are no longer part of it.
Upsert-before-delete means a page never disappears from search while it is being re-indexed.
Offsets are committed only after Qdrant accepted the batch (at-least-once); replays are harmless because
ids are deterministic. Several indexer processes in the same group split the topic's partitions.

Usage:  python cdc/kb_indexer.py              run forever
        python cdc/kb_indexer.py --rebuild    drop the collection and replay the (compacted) topic
"""
import argparse
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
os.environ.setdefault("QDRANT_URL", "http://localhost:6333")

from qdrant_client import models  # noqa: E402

from app import cdc, config, rag  # noqa: E402

GROUP_ID = "churn-kb-indexer"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


class KbIndexer:
    def __init__(self, client=None, embeddings=None):
        if embeddings is None:
            from app.llm import get_embeddings

            embeddings = get_embeddings()
        self.embeddings = embeddings
        self.client = client or rag.server_client()
        self.col = config.CDC_COLLECTION
        self.dim = len(self.embeddings.embed_query("dimension probe"))
        rag.ensure_collection(self.client, self.col, self.dim)
        self.state = cdc.StateFile("kb_indexer", {"events": 0, "pages_changed": 0, "pages_deleted": 0,
                                                  "chunks_embedded": 0, "batches": 0, "recent": []})

    def rebuild(self) -> None:
        if self.client.collection_exists(self.col):
            self.client.delete_collection(self.col)
        rag.ensure_collection(self.client, self.col, self.dim)

    @staticmethod
    def latest_changes(events: list[dict]) -> tuple[dict, int]:
        """(doc_name, page) -> (kind, text) or None for deletes; later events for the same page win."""
        changes, newest = {}, 0
        for e in events:
            row = e["before"] if e["op"] == "d" else e["after"]
            if not row:
                continue
            key = (row["doc_name"], int(row["page"]))
            changes[key] = None if e["op"] == "d" else (row.get("kind") or "pdf", row["content"])
            newest = max(newest, e["ts_ms"])
        return changes, newest

    def apply(self, changes: dict) -> dict:
        pages = {key: (rag.chunk_unit(key[0], key[1], v[0], v[1]) if v else []) for key, v in changes.items()}
        chunks = [c for cs in pages.values() for c in cs]
        existing = {}
        for start in range(0, len(chunks), 256):
            ids = [c["chunk_id"] for c in chunks[start:start + 256]]
            for p in self.client.retrieve(self.col, ids=ids, with_payload=["hash"], with_vectors=False):
                existing[int(p.id)] = (p.payload or {}).get("hash")
        todo = [c for c in chunks if existing.get(c["chunk_id"]) != c["hash"]]
        if todo:
            vectors = self.embeddings.embed_documents([c["text"] for c in todo])
            for start in range(0, len(todo), 128):
                self.client.upsert(self.col, points=[
                    models.PointStruct(id=c["chunk_id"], vector=vectors[start + i], payload=c)
                    for i, c in enumerate(todo[start:start + 128])])
        for (doc, page), cs in pages.items():
            self.client.delete(self.col, points_selector=models.FilterSelector(filter=models.Filter(
                must=[models.FieldCondition(key="source", match=models.MatchValue(value=doc)),
                      models.FieldCondition(key="page", match=models.MatchValue(value=page))],
                must_not=[models.HasIdCondition(has_id=[c["chunk_id"] for c in cs])] if cs else None)))
        return {"pages": len(pages), "deleted_pages": sum(1 for v in changes.values() if v is None),
                "chunks": len(chunks), "embedded": len(todo)}

    def handle(self, events: list[dict]) -> dict | None:
        changes, newest = self.latest_changes(events)
        if not changes:
            return None
        t = time.perf_counter()
        stats = self.apply(changes)
        st = self.state.data
        st["events"] += len(events)
        st["batches"] += 1
        st["pages_changed"] += stats["pages"] - stats["deleted_pages"]
        st["pages_deleted"] += stats["deleted_pages"]
        st["chunks_embedded"] += stats["embedded"]
        st["last_lag_s"] = cdc.lag_seconds(newest)
        st["last_batch_at"] = cdc.now_iso()
        for (doc, page), v in list(changes.items())[:10]:
            self.state.push("recent", {"at": cdc.now_iso(), "doc": doc, "page": page,
                                       "action": "deleted" if v is None else "indexed"})
        self.state.save()
        stats["seconds"] = round(time.perf_counter() - t, 2)
        return stats


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="drop the collection and replay the whole topic")
    ap.add_argument("--idle-exit", type=float, default=0, help="exit after this many idle seconds (tests)")
    args = ap.parse_args()

    indexer = KbIndexer()
    if args.rebuild:
        indexer.rebuild()
        log(f"dropped collection {indexer.col}; replaying {config.CDC_DOC_TOPIC} from the beginning")
    consumer = cdc.make_consumer(GROUP_ID, [config.CDC_DOC_TOPIC], rebuild=args.rebuild, log=log)
    indexer.state.data["status"] = "running"
    indexer.state.save()
    log(f"consuming {config.CDC_DOC_TOPIC} from {config.KAFKA_BOOTSTRAP} -> Qdrant {config.QDRANT_URL}/{indexer.col}")
    last = time.monotonic()
    try:
        while True:
            events, got = cdc.poll_batch(consumer, log=log)
            if events:
                stats = indexer.handle(events)
                if stats:
                    log(f"applied {stats['pages']} page change(s) ({stats['deleted_pages']} deleted), "
                        f"{stats['chunks']} chunk(s), embedded {stats['embedded']} in {stats['seconds']}s; "
                        f"commit-to-indexed lag {indexer.state.data['last_lag_s']}s")
            if got:
                consumer.commit(asynchronous=False)  # only after Qdrant accepted the batch
                last = time.monotonic()
            if args.idle_exit and time.monotonic() - last > args.idle_exit:
                log(f"idle for {args.idle_exit:.0f}s, exiting")
                break
    except KeyboardInterrupt:
        log("stopping")
    finally:
        indexer.state.data["status"] = "stopped"
        indexer.state.save()
        consumer.close()


if __name__ == "__main__":
    main()
