"""FastMCP server: read-only access to the telecom customer churn database (SQLite table `customers`).

The copilot's SQL agent reads the database through this server (in-process by default, or over HTTP when
MCP_URL is set), and any MCP client can use it too: Claude Desktop / Claude Code, the MCP Inspector, other agents.

Security: every query runs on a read-only SQLite connection, must be a single SELECT / WITH statement
(guardrails.check_sql), and results are capped. No tool can write.

Run:
    cd backend
    python -m app.mcp_server                         # stdio (for Claude Desktop / Claude Code)
    python -m app.mcp_server --http --port 8040      # streamable HTTP at http://127.0.0.1:8040/mcp
"""
import argparse
import json
from typing import Literal

from fastmcp import FastMCP

from . import config, data
from .guardrails import check_sql

mcp = FastMCP(
    "churn-data",
    instructions="Read-only access to a telecom customer churn database (IBM Telco, one row per customer). "
                 "Start with get_schema; use run_sql for anything the specialised tools do not cover.",
)

Dimension = Literal["contract", "tenure_group", "internet_service", "payment_method", "tech_support",
                    "online_security", "online_backup", "device_protection", "senior_citizen", "paperless_billing",
                    "partner", "dependents", "streaming_tv", "streaming_movies", "multiple_lines", "phone_service",
                    "gender"]


def _query(sql: str, params: tuple = (), max_rows: int = config.SQL_MAX_ROWS) -> dict:
    con = data.connect_readonly()
    try:
        cur = con.execute(sql, params)  # sqlite3 refuses multiple statements in one execute()
        columns = [c[0] for c in cur.description or []]
        rows = cur.fetchmany(max_rows + 1)
    finally:
        con.close()
    truncated = len(rows) > max_rows
    rows = [[round(v, 4) if isinstance(v, float) else v for v in r] for r in rows[:max_rows]]
    return {"columns": columns, "rows": rows, "row_count": len(rows), "truncated": truncated}


@mcp.tool
def get_schema() -> str:
    """Describe the `customers` table: columns, types, allowed values and how to compute churn rates."""
    return data.schema_doc()


@mcp.tool
def run_sql(sql: str, max_rows: int = 200) -> dict:
    """Run ONE read-only SQLite query (SELECT or WITH ... SELECT) on the customers table.
    Returns columns, rows (at most max_rows, capped at 200) and whether the result was truncated."""
    problems = check_sql(sql)
    if problems:
        raise ValueError("Blocked by guardrail: " + "; ".join(problems))
    return _query(sql, max_rows=max(1, min(max_rows, config.SQL_MAX_ROWS)))


@mcp.tool
def churn_kpis() -> dict:
    """Headline KPIs: customers, churned customers, churn rate (%) and monthly recurring revenue lost to churn."""
    return data.kpis()


@mcp.tool
def segment_churn(dimension: Dimension) -> dict:
    """Churn rate, size and lift (segment rate / overall rate) for every value of one customer dimension."""
    rows = [s for s in data.segment_table() if s["dimension"] == dimension]
    return {"dimension": dimension, "segments": sorted(rows, key=lambda s: -s["churn_rate_pct"])}


@mcp.tool
def customer_lookup(customer_id: str) -> dict:
    """All columns for one customer, e.g. customer_id '7590-VHVEG'."""
    res = _query("SELECT * FROM customers WHERE customer_id = ?", (customer_id.strip(),), max_rows=1)
    if not res["rows"]:
        return {"found": False, "customer_id": customer_id}
    return {"found": True, **dict(zip(res["columns"], res["rows"][0]))}


@mcp.tool
def data_quality() -> list[dict]:
    """Results of the data-quality rules DQ-1..DQ-5 from the Data Dictionary."""
    return data.profile()["quality"]


@mcp.resource("churn://schema")
def schema_resource() -> str:
    """Schema of the customers table."""
    return data.schema_doc()


@mcp.resource("churn://kpis")
def kpi_resource() -> str:
    """Current headline churn KPIs as JSON."""
    return json.dumps(data.kpis())


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--http", action="store_true", help="serve streamable HTTP instead of stdio")
    ap.add_argument("--port", type=int, default=config.MCP_PORT)
    args = ap.parse_args()
    if args.http:
        mcp.run(transport="http", host="127.0.0.1", port=args.port)
    else:
        mcp.run()
