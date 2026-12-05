"""Customer churn data: CSV -> cleaned SQLite table `customers`, schema text for the agents, profiling."""
import shutil
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from . import config

RENAME = {
    "customerID": "customer_id", "gender": "gender", "SeniorCitizen": "senior_citizen", "Partner": "partner",
    "Dependents": "dependents", "tenure": "tenure_months", "PhoneService": "phone_service",
    "MultipleLines": "multiple_lines", "InternetService": "internet_service", "OnlineSecurity": "online_security",
    "OnlineBackup": "online_backup", "DeviceProtection": "device_protection", "TechSupport": "tech_support",
    "StreamingTV": "streaming_tv", "StreamingMovies": "streaming_movies", "Contract": "contract",
    "PaperlessBilling": "paperless_billing", "PaymentMethod": "payment_method", "MonthlyCharges": "monthly_charges",
    "TotalCharges": "total_charges", "Churn": "churn",
}
TENURE_BINS, TENURE_LABELS = [-1, 12, 24, 48, 72], ["0-12", "13-24", "25-48", "49-72"]
SEGMENT_COLUMNS = ["contract", "tenure_group", "internet_service", "payment_method", "tech_support",
                   "online_security", "online_backup", "device_protection", "senior_citizen", "paperless_billing",
                   "partner", "dependents", "streaming_tv", "streaming_movies", "multiple_lines", "phone_service",
                   "gender"]
_lock = threading.Lock()


def clean(raw: pd.DataFrame) -> pd.DataFrame:
    missing = [c for c in RENAME if c not in raw.columns]
    if missing:
        raise ValueError(f"CSV is missing required columns: {', '.join(missing)}")
    df = raw[list(RENAME)].rename(columns=RENAME).copy()
    df["total_charges"] = pd.to_numeric(df["total_charges"].astype(str).str.strip().replace("", np.nan),
                                        errors="coerce")
    df["senior_citizen"] = pd.to_numeric(df["senior_citizen"], errors="coerce").fillna(0).astype(int)
    df["tenure_months"] = pd.to_numeric(df["tenure_months"], errors="coerce").fillna(0).astype(int)
    df["monthly_charges"] = pd.to_numeric(df["monthly_charges"], errors="coerce")
    df["churn"] = df["churn"].astype(str).str.strip().str.title()
    df["churned"] = (df["churn"] == "Yes").astype(int)
    df["tenure_group"] = pd.cut(df["tenure_months"], TENURE_BINS, labels=TENURE_LABELS).astype(str)
    return df


def build_db(csv_path: Path | None = None) -> Path:
    df = clean(pd.read_csv(csv_path or config.CSV_PATH))
    tmp = config.DB_PATH.with_suffix(".tmp")
    tmp.unlink(missing_ok=True)
    con = sqlite3.connect(tmp)
    try:
        df.to_sql("customers", con, index=False)
        con.execute("CREATE UNIQUE INDEX ix_customer ON customers(customer_id)")
        con.commit()
    finally:
        con.close()
    with _lock:
        tmp.replace(config.DB_PATH)
    return config.DB_PATH  # load_df()/schema_doc() caches are keyed by the file's mtime, so no clear needed


def ensure_db() -> Path:
    if not config.DB_PATH.exists():
        build_db()
    return config.DB_PATH


def replace_dataset(upload: Path) -> dict:
    """Validate an uploaded CSV with the same columns, then make it the active dataset."""
    clean(pd.read_csv(upload))  # raises ValueError when columns are missing
    shutil.copyfile(upload, config.CSV_PATH)
    build_db()
    return profile()


def connect_readonly() -> sqlite3.Connection:
    return sqlite3.connect(f"file:{ensure_db().as_posix()}?mode=ro", uri=True, check_same_thread=False)


def db_version() -> int:
    """Changes whenever the database file is written (by build_db or by the CDC customer consumer)."""
    return ensure_db().stat().st_mtime_ns


def load_df() -> pd.DataFrame:
    return _load_df(db_version())


@lru_cache(maxsize=2)
def _load_df(_version: int) -> pd.DataFrame:
    con = connect_readonly()
    try:
        return pd.read_sql_query("SELECT * FROM customers", con)
    finally:
        con.close()


DB_COLUMNS = list(RENAME.values()) + ["churned", "tenure_group"]


def _derive(row: dict) -> dict:
    tenure = int(row.get("tenure_months") or 0)
    label = next((lab for lo, hi, lab in zip(TENURE_BINS[:-1], TENURE_BINS[1:], TENURE_LABELS) if lo < tenure <= hi),
                 TENURE_LABELS[-1])
    out = {c: row.get(c) for c in RENAME.values()}
    out["churn"] = str(out.get("churn") or "No").strip().title()
    out["churned"] = int(out["churn"] == "Yes")
    out["tenure_group"] = label
    return out


def apply_customer_changes(changes: dict[str, dict | None]) -> dict:
    """Apply CDC changes to SQLite: customer_id -> new row (insert/update) or None (delete). One transaction."""
    ensure_db()
    con = sqlite3.connect(config.DB_PATH)
    stats = {"upserted": 0, "deleted": 0}
    try:
        cols = ", ".join(DB_COLUMNS)
        marks = ", ".join("?" for _ in DB_COLUMNS)
        for cid, row in changes.items():
            if row is None:
                stats["deleted"] += con.execute("DELETE FROM customers WHERE customer_id = ?", (cid,)).rowcount
            else:
                r = _derive(row)
                con.execute(f"INSERT OR REPLACE INTO customers ({cols}) VALUES ({marks})", [r[c] for c in DB_COLUMNS])
                stats["upserted"] += 1
        con.commit()
    finally:
        con.close()
    return stats


def kpis() -> dict:
    con = connect_readonly()
    try:
        n, churned, mrr_lost = con.execute(
            "SELECT COUNT(*), SUM(churned), SUM(CASE WHEN churned = 1 THEN monthly_charges ELSE 0 END) FROM customers"
        ).fetchone()
    finally:
        con.close()
    return {"customers": n, "churned": churned or 0, "churn_rate_pct": round((churned or 0) / n * 100, 2) if n else 0,
            "mrr_lost": round(mrr_lost or 0, 2)}


def schema_doc() -> str:
    return _schema_doc(db_version())


@lru_cache(maxsize=2)
def _schema_doc(_version: int) -> str:
    df = load_df()
    lines = [f"SQLite table `customers` ({len(df):,} rows, one row per customer; money in USD):"]
    for col in df.columns:
        if df[col].dtype == object and df[col].nunique() <= 6:
            vals = ", ".join(f"'{v}'" for v in sorted(df[col].dropna().unique()))
            lines.append(f"- {col} TEXT: {vals}")
        elif df[col].dtype == object:
            lines.append(f"- {col} TEXT (e.g. '{df[col].iloc[0]}')")
        else:
            lines.append(f"- {col} {'INTEGER' if df[col].dtype.kind == 'i' else 'REAL'}: "
                         f"min {df[col].min()}, max {df[col].max()}")
    lines += [
        "Notes: churned = 1 when churn = 'Yes' (churn rate % = ROUND(AVG(churned)*100, 2)).",
        "total_charges is NULL for 11 brand-new customers (tenure_months = 0).",
        "'No internet service' / 'No phone service' are separate categories, not 'No'.",
        "senior_citizen is 0/1. tenure_group bands: '0-12', '13-24', '25-48', '49-72'.",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------- profiling (deterministic, no LLM)
def segment_table(df: pd.DataFrame | None = None, min_n: int = 0) -> list[dict]:
    """Churn rate, size and lift for every value of every segment column (KPI Handbook section 3)."""
    df = load_df() if df is None else df
    overall = df["churned"].mean()
    rows = []
    for col in SEGMENT_COLUMNS:
        g = df.groupby(col)["churned"].agg(["mean", "size", "sum"])
        for val, r in g.iterrows():
            if r["size"] < min_n:
                continue
            lift = r["mean"] / overall if overall else 0
            status = ("high-risk" if lift >= 1.5 and r["size"] >= 100 else "watch" if lift >= 1.5
                      else "loyal" if lift <= 0.5 else "normal")
            rows.append({"dimension": col, "value": str(val), "customers": int(r["size"]),
                         "churned": int(r["sum"]), "churn_rate_pct": round(r["mean"] * 100, 2),
                         "lift": round(lift, 2), "status": status})
    return sorted(rows, key=lambda r: -r["lift"])


def _hist(series: pd.Series, churn: pd.Series, bins: int) -> list[dict]:
    edges = np.histogram_bin_edges(series.dropna(), bins=bins)
    out = []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (series >= lo) & ((series < hi) | (hi == edges[-1]))
        out.append({"bin": f"{lo:.0f}-{hi:.0f}", "stayed": int((m & (churn == 0)).sum()),
                    "churned": int((m & (churn == 1)).sum())})
    return out


def profile() -> dict:
    df = load_df()
    n, churned = len(df), int(df["churned"].sum())
    columns = []
    for col in df.columns:
        s = df[col]
        info = {"name": col, "dtype": str(s.dtype), "missing": int(s.isna().sum()), "unique": int(s.nunique())}
        if s.dtype.kind in "if" and col not in ("senior_citizen", "churned"):
            info.update(min=float(s.min()), max=float(s.max()), mean=round(float(s.mean()), 2),
                        median=float(s.median()))
        else:
            info["top"] = [{"value": str(k), "count": int(v)} for k, v in s.value_counts().head(4).items()]
        columns.append(info)
    quality = [
        {"rule": "DQ-1 blank total_charges", "count": int(df["total_charges"].isna().sum()),
         "note": "brand-new customers (tenure 0), excluded from revenue sums"},
        {"rule": "DQ-4 duplicate customer_id", "count": int(df["customer_id"].duplicated().sum()), "note": "must be 0"},
        {"rule": "DQ-5 tenure outside 0-72", "count": int((~df["tenure_months"].between(0, 72)).sum()), "note": ""},
        {"rule": "DQ-5 monthly_charges outside 18-120", "count": int((~df["monthly_charges"].between(18, 120)).sum()),
         "note": ""},
    ]
    churners = df[df["churned"] == 1]
    return {
        "rows": n, "columns_count": len(df.columns), "churned": churned,
        "churn_rate_pct": round(churned / n * 100, 2) if n else 0,
        "arpu": round(float(df["monthly_charges"].mean()), 2),
        "mrr_lost": round(float(churners["monthly_charges"].sum()), 2),
        "mrr_total": round(float(df["monthly_charges"].sum()), 2),
        "columns": columns, "quality": quality,
        "segments": segment_table(df),
        "histograms": {
            "tenure_months": _hist(df["tenure_months"], df["churned"], 12),
            "monthly_charges": _hist(df["monthly_charges"], df["churned"], 10),
        },
    }
