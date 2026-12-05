"""End-to-end check of both CDC pipelines (needs the stack, the connector and both consumers running).

Knowledge base: Postgres document_pages -> Debezium -> Kafka -> kb_indexer -> Qdrant
  1. insert a throwaway page with a unique marker word -> its chunk appears in Qdrant with that text
  2. update it                                         -> the new marker replaces the old one
  3. delete it                                         -> no points left for that document
Customers: Postgres customers -> Debezium -> Kafka -> customer_consumer -> SQLite
  4. flip an active customer to churned  -> SQLite shows churned = 1
  5. flip it back                         -> SQLite shows churned = 0
Each step prints how long the change took to arrive.
"""
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "backend"))
os.environ.setdefault("QDRANT_URL", "http://localhost:6333")

from qdrant_client import models  # noqa: E402

from app import config, pgstore, rag  # noqa: E402

DOC, TIMEOUT_S = "cdc-smoke-test.pdf", 120


def wait(label: str, check) -> None:
    t = time.monotonic()
    while time.monotonic() - t < TIMEOUT_S:
        if check():
            print(f"  OK   {label}: {time.monotonic() - t:.1f}s")
            return
        time.sleep(0.5)
    sys.exit(f"  FAIL {label}: not seen within {TIMEOUT_S}s (are the consumers running?)")


def main() -> None:
    client = rag.server_client()

    def texts() -> list[str]:
        pts, _ = client.scroll(config.CDC_COLLECTION, limit=50, with_payload=["text"], scroll_filter=models.Filter(
            must=[models.FieldCondition(key="source", match=models.MatchValue(value=DOC))]))
        return [p.payload["text"] for p in pts]

    a, b = f"zebrafiber{uuid.uuid4().hex[:6]}", f"okapicable{uuid.uuid4().hex[:6]}"
    print("knowledge-base pipeline")
    try:
        pgstore.upsert_document(DOC, "pdf", [(1, f"CDC smoke test page. Marker: {a}.")])
        wait("insert is indexed", lambda: any(a in t for t in texts()))
        pgstore.upsert_document(DOC, "pdf", [(1, f"CDC smoke test page, version 2. Marker: {b}.")])
        wait("update replaced the old text", lambda: (lambda ts: any(b in t for t in ts) and not any(a in t for t in ts))(texts()))
    finally:
        pgstore.delete_document(DOC)
    wait("delete removed every point", lambda: not texts())

    print("customer pipeline")
    cust = pgstore.fetch_customers("churn = 'No'")[0]["customer_id"]

    def churned() -> int | None:
        con = sqlite3.connect(f"file:{config.DB_PATH.as_posix()}?mode=ro", uri=True)
        try:
            row = con.execute("SELECT churned FROM customers WHERE customer_id = ?", (cust,)).fetchone()
            return row[0] if row else None
        finally:
            con.close()

    pgstore.update_customer(cust, {"churn": "Yes"})
    wait(f"{cust} churned in SQLite", lambda: churned() == 1)
    pgstore.update_customer(cust, {"churn": "No"})
    wait(f"{cust} restored in SQLite", lambda: churned() == 0)
    print("done")


if __name__ == "__main__":
    main()
