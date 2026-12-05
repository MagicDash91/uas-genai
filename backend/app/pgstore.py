"""Postgres source-of-truth tables for CDC mode (schema in cdc/init.sql).

This module only writes rows. Debezium reads Postgres' write-ahead log and publishes every change to
Kafka; the consumers in cdc/ turn them into Qdrant / SQLite updates. Writes are change-only, so
re-loading unchanged data produces no events and no re-embedding.
"""
import math

import psycopg

from . import config
from .data import RENAME

CUSTOMER_COLUMNS = list(RENAME.values())  # snake_case source columns (derived columns live only in SQLite)


def connect() -> psycopg.Connection:
    return psycopg.connect(config.POSTGRES_DSN, connect_timeout=5)


def _clean(v):
    return None if isinstance(v, float) and math.isnan(v) else v


# ---------------------------------------------------------------- documents
def upsert_document(name: str, kind: str, pages: list[tuple[int, str]]) -> dict:
    """Make document_pages hold exactly these pages for `name`. Returns counts of what changed."""
    stats = {"inserted": 0, "updated": 0, "unchanged": 0, "deleted": 0}
    with connect() as con, con.cursor() as cur:
        for page, text in pages:
            cur.execute(
                """INSERT INTO document_pages (doc_name, page, kind, content) VALUES (%s, %s, %s, %s)
                   ON CONFLICT (doc_name, page) DO UPDATE
                       SET content = EXCLUDED.content, kind = EXCLUDED.kind, updated_at = now()
                       WHERE (document_pages.content, document_pages.kind) IS DISTINCT FROM (EXCLUDED.content, EXCLUDED.kind)
                   RETURNING (xmax = 0)""",
                (name, page, kind, text.replace("\x00", "")))
            row = cur.fetchone()
            stats["unchanged" if row is None else "inserted" if row[0] else "updated"] += 1
        cur.execute("DELETE FROM document_pages WHERE doc_name = %s AND NOT (page = ANY(%s::int[]))",
                    (name, [p for p, _ in pages]))
        stats["deleted"] = cur.rowcount
    return stats


def delete_document(name: str) -> int:
    with connect() as con, con.cursor() as cur:
        cur.execute("DELETE FROM document_pages WHERE doc_name = %s", (name,))
        return cur.rowcount


def list_documents() -> list[tuple[str, str, int]]:
    with connect() as con, con.cursor() as cur:
        cur.execute("SELECT doc_name, MIN(kind), COUNT(*) FROM document_pages GROUP BY doc_name ORDER BY doc_name")
        return cur.fetchall()


# ---------------------------------------------------------------- customers
def upsert_customers(rows: list[dict]) -> dict:
    cols = CUSTOMER_COLUMNS
    other = [c for c in cols if c != "customer_id"]
    sql = (f"INSERT INTO customers ({', '.join(cols)}) VALUES ({', '.join(['%s'] * len(cols))}) "
           f"ON CONFLICT (customer_id) DO UPDATE SET {', '.join(f'{c} = EXCLUDED.{c}' for c in other)}, updated_at = now() "
           f"WHERE ({', '.join(f'customers.{c}' for c in other)}) IS DISTINCT FROM ({', '.join(f'EXCLUDED.{c}' for c in other)}) "
           "RETURNING (xmax = 0)")
    stats = {"inserted": 0, "updated": 0, "unchanged": 0}
    with connect() as con, con.cursor() as cur:
        for r in rows:
            cur.execute(sql, [_clean(r.get(c)) for c in cols])
            res = cur.fetchone()
            stats["unchanged" if res is None else "inserted" if res[0] else "updated"] += 1
    return stats


def replace_customers(rows: list[dict]) -> dict:
    """Make the table hold exactly these customers (upsert changed rows, delete missing ones)."""
    stats = upsert_customers(rows)
    with connect() as con, con.cursor() as cur:
        cur.execute("DELETE FROM customers WHERE NOT (customer_id = ANY(%s::text[]))", ([r["customer_id"] for r in rows],))
        stats["deleted"] = cur.rowcount
    return stats


def update_customer(customer_id: str, fields: dict) -> int:
    bad = set(fields) - set(CUSTOMER_COLUMNS)
    if bad:
        raise ValueError(f"unknown columns: {bad}")
    sets = ", ".join(f"{c} = %s" for c in fields)
    with connect() as con, con.cursor() as cur:
        cur.execute(f"UPDATE customers SET {sets}, updated_at = now() WHERE customer_id = %s",
                    [*fields.values(), customer_id])
        return cur.rowcount


def fetch_customers(where: str = "TRUE", params: tuple = (), limit: int = 1, random: bool = True) -> list[dict]:
    """Read helper for the simulator / smoke test. `where` is a constant SQL fragment written by us, never user input."""
    with connect() as con, con.cursor() as cur:
        cur.execute(f"SELECT {', '.join(CUSTOMER_COLUMNS)} FROM customers WHERE {where} "
                    f"{'ORDER BY random()' if random else ''} LIMIT %s", (*params, limit))
        return [dict(zip(CUSTOMER_COLUMNS, r)) for r in cur.fetchall()]
