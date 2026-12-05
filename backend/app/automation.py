"""Automated churn analysis: one click -> profile, data-quality checks, segment drivers, churn risk model,
LLM-planned deep-dive analyses, retention plays from the knowledge base, and an executive report.

Stages follow the Monthly Churn Review SOP (CR-SOP-03.4) in the knowledge base.
"""
import json
import queue
import threading
import time
import uuid
from datetime import datetime, timezone
from typing import Literal

import numpy as np
from pydantic import BaseModel, Field
from sklearn.compose import ColumnTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import cross_val_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from . import config
from .agents import python_agent, sql_agent
from .data import load_df, profile
from .guardrails import check_grounding
from .llm import ask, ask_json, start_meter
from .rag import format_context, get_index

CATEGORICAL = ["gender", "partner", "dependents", "phone_service", "multiple_lines", "internet_service",
               "online_security", "online_backup", "device_protection", "tech_support", "streaming_tv",
               "streaming_movies", "contract", "paperless_billing", "payment_method"]
NUMERIC = ["senior_citizen", "tenure_months", "monthly_charges"]


class PlanItem(BaseModel):
    question: str = Field(description="A specific analysis question about the customer table")
    route: Literal["sql", "python"]
    why: str


class Plan(BaseModel):
    items: list[PlanItem]


def churn_model() -> dict:
    """Logistic regression churn risk model (KPI Handbook section 4) + scoring of active customers."""
    df = load_df()
    X, y = df[CATEGORICAL + NUMERIC], df["churned"]
    pipe = Pipeline([
        ("prep", ColumnTransformer([("cat", OneHotEncoder(handle_unknown="ignore"), CATEGORICAL),
                                    ("num", StandardScaler(), NUMERIC)])),
        ("clf", LogisticRegression(max_iter=2000)),
    ])
    auc = cross_val_score(pipe, X, y, cv=5, scoring="roc_auc")
    pipe.fit(X, y)
    names = pipe.named_steps["prep"].get_feature_names_out()
    coefs = pipe.named_steps["clf"].coef_[0]
    order = np.argsort(-coefs)
    clean = lambda n: n.replace("cat__", "").replace("num__", "")  # noqa: E731
    active = df[df["churned"] == 0].copy()
    active["churn_probability"] = pipe.predict_proba(active[CATEGORICAL + NUMERIC])[:, 1]
    active["expected_revenue_saved"] = active["churn_probability"] * active["monthly_charges"] * 12
    tiers = {"high": int((active["churn_probability"] >= 0.6).sum()),
             "medium": int(active["churn_probability"].between(0.3, 0.6, inclusive="left").sum()),
             "low": int((active["churn_probability"] < 0.3).sum())}
    top = active.sort_values("expected_revenue_saved", ascending=False).head(15)
    return {
        "model": "Logistic regression (one-hot + scaled numerics), 5-fold CV",
        "auc_mean": round(float(auc.mean()), 4), "auc_std": round(float(auc.std()), 4),
        "acceptable": bool(auc.mean() >= 0.80),
        "risk_increasing": [{"feature": clean(names[i]), "coef": round(float(coefs[i]), 3)} for i in order[:8]],
        "risk_decreasing": [{"feature": clean(names[i]), "coef": round(float(coefs[i]), 3)} for i in order[::-1][:6]],
        "active_customers": len(active), "tiers": tiers,
        "revenue_at_risk_monthly": round(float((active["churn_probability"] * active["monthly_charges"]).sum()), 2),
        "top_at_risk": [{"customer_id": r.customer_id, "churn_probability": round(float(r.churn_probability), 3),
                         "monthly_charges": float(r.monthly_charges), "contract": r.contract,
                         "tenure_months": int(r.tenure_months),
                         "expected_revenue_saved": round(float(r.expected_revenue_saved), 2)} for r in top.itertuples()],
    }


def _facts(prof: dict, model: dict, analyses: list[dict]) -> str:
    seg = [s for s in prof["segments"] if s["status"] in ("high-risk", "loyal")]
    lines = [
        f"Customers: {prof['rows']}; churned: {prof['churned']}; overall churn rate: {prof['churn_rate_pct']}%.",
        f"ARPU: {prof['arpu']} USD; MRR lost to churn: {prof['mrr_lost']} USD/month "
        f"(annualized {round(prof['mrr_lost'] * 12, 2)} USD); total MRR: {prof['mrr_total']} USD.",
        "Data quality: " + "; ".join(f"{q['rule']}: {q['count']}" for q in prof["quality"]),
        "Segments (dimension=value: churn rate %, customers, lift, status):",
        *[f"- {s['dimension']}={s['value']}: {s['churn_rate_pct']}%, n={s['customers']}, lift {s['lift']}, {s['status']}"
          for s in seg],
        f"Churn model: {model['model']}; ROC-AUC {model['auc_mean']} (std {model['auc_std']}); "
        f"acceptable for targeting: {model['acceptable']}.",
        f"Active customers scored: {model['active_customers']}; risk tiers: {json.dumps(model['tiers'])}; "
        f"revenue at risk: {model['revenue_at_risk_monthly']} USD/month "
        f"(annualized {round(model['revenue_at_risk_monthly'] * 12, 2)} USD).",
        "Strongest risk-increasing features: " + ", ".join(f"{f['feature']} ({f['coef']})" for f in model["risk_increasing"]),
        "Strongest risk-decreasing features: " + ", ".join(f"{f['feature']} ({f['coef']})" for f in model["risk_decreasing"]),
    ]
    for i, a in enumerate(analyses, 1):
        lines.append(f"\nDeep-dive {i}: {a['question']}\n{a['data_source']}")
    return "\n".join(lines)


def run_auto_analysis(emit, trigger: str | None = None) -> dict:
    """emit(event_dict) is called at every stage. trigger = why it ran (None = manual). Returns the saved report."""
    meter = start_meter()
    t0 = time.time()

    def stage(name: str, status: str, data=None):
        emit({"type": "stage", "stage": name, "status": status, "data": data})

    stage("profile", "running")
    prof = profile()
    high = [s for s in prof["segments"] if s["status"] == "high-risk"]
    stage("profile", "done", {"rows": prof["rows"], "churn_rate_pct": prof["churn_rate_pct"], "arpu": prof["arpu"],
                              "mrr_lost": prof["mrr_lost"], "quality": prof["quality"], "high_risk_segments": high})

    stage("model", "running")
    model = churn_model()
    stage("model", "done", model)

    stage("plan", "running")
    plan = ask_json(
        f"""You are a senior churn analyst automating the monthly churn review. Overall churn is
{prof['churn_rate_pct']}% over {prof['rows']} customers. High-risk segments (lift >= 1.5, n >= 100):
{json.dumps(high[:12])}
Top model risk factors: {json.dumps(model['risk_increasing'][:6])}

Plan 4 deep-dive analyses that explain WHY these segments churn and size the opportunity, e.g.
combinations of drivers (contract x internet service), early-life churn by payment method, revenue lost
per segment, charges vs tenure. Use route "sql" for one-query breakdowns and "python" for at most one
analysis that needs a chart or statistics. Questions must be answerable from the customer table only.""",
        Plan, effort="medium")
    items = plan.items[:5]
    stage("plan", "done", [i.model_dump() for i in items])

    analyses = []
    for i, item in enumerate(items, 1):
        stage(f"analysis_{i}", "running", {"question": item.question, "route": item.route})
        agent = sql_agent if item.route == "sql" else python_agent
        out = agent(item.question, kb_chunks=[], guardrails=True)
        res = {"question": item.question, "route": item.route, "why": item.why, "answer": out["answer"],
               "data_source": out["data_source"], "ok": out["answered"],
               "sql": (out.get("sql_attempts") or [{}])[-1].get("sql"),
               "columns": out.get("sql_columns", []), "rows": out.get("sql_rows", [])[:30],
               "chart": out.get("chart"), "chart_png": out.get("chart_png")}
        analyses.append(res)
        stage(f"analysis_{i}", "done", res)

    stage("knowledge", "running")
    index = get_index()
    seen, kb = set(), []
    queries = ["retention play for " + f"{s['dimension'].replace('_', ' ')} {s['value']}" for s in high[:6]]
    queries += ["churn rate target KPI", "risk tier contact SLA churn probability", "budget cap retention cost"]
    for q in queries:
        for c in index.search(q, k=2):
            if c["chunk_id"] not in seen:
                seen.add(c["chunk_id"])
                kb.append(c)
    kb = kb[:10]
    stage("knowledge", "done", [{k: c[k] for k in ("source", "page", "kind")} for c in kb])

    stage("report", "running")
    facts = _facts(prof, model, [a for a in analyses if a["ok"]])
    report_md = ask(
        f"""Write the monthly churn review report (markdown) for management, following SOP CR-SOP-03.4.

FACTS (the only source of numbers):
{facts}

KNOWLEDGE-BASE EXCERPTS (definitions, targets, retention plays; cite as [KB1], [KB2] ...):
{format_context(kb)}

Sections:
# Monthly Churn Review
## 1. Executive summary  (3-5 bullets: churn vs the 20% target, revenue impact, biggest drivers, decision)
## 2. Data quality  (DQ checks and what was done)
## 3. Key churn drivers  (markdown table: segment, churn rate, customers, lift, status)
## 4. Deep-dive findings  (one short paragraph per deep-dive)
## 5. Churn risk model  (AUC vs the 0.80 threshold, risk tiers with their contact SLA, revenue at risk)
## 6. Recommended retention plays  (table: driver, play code + name, target segment size, rationale; cite KB)
## 7. Next steps & owners

Rules: every number must come from FACTS (you may round or compute simple sums/differences); never invent
numbers; cite KB excerpts for definitions, targets and plays; be concise and decision-oriented.""",
        effort="medium")
    g = check_grounding("monthly churn review", report_md, facts + "\n" + format_context(kb))
    stage("report", "done", {"grounded": g["grounded"], "detail": g["detail"]})

    report = {
        "id": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6],
        "created_at": datetime.now(timezone.utc).isoformat(), "duration_s": round(time.time() - t0, 1),
        "trigger": trigger or "manual",
        "markdown": g["answer"], "grounding": {"grounded": g["grounded"], "detail": g["detail"]},
        "profile": {k: prof[k] for k in ("rows", "churned", "churn_rate_pct", "arpu", "mrr_lost", "mrr_total", "quality")},
        "high_risk_segments": high, "model": model, "analyses": analyses,
        "knowledge": [{k: c[k] for k in ("source", "page", "kind", "content")} for c in kb],
        "usage": meter.summary(),
    }
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    (config.REPORTS_DIR / f"{report['id']}.json").write_text(json.dumps(report, ensure_ascii=False, default=str),
                                                             encoding="utf-8")
    return report


def stream_auto_analysis():
    q: queue.Queue = queue.Queue()

    def work():
        try:
            rep = run_auto_analysis(q.put)
            q.put({"type": "done", "data": {k: rep[k] for k in ("id", "markdown", "grounding", "usage", "duration_s")}})
        except Exception as e:
            q.put({"type": "error", "message": f"{type(e).__name__}: {e}"})
        q.put(None)

    threading.Thread(target=work, daemon=True).start()
    while (item := q.get()) is not None:
        yield item


_bg_lock = threading.Lock()
_bg_running = {"active": False, "reason": None, "started_at": None}


def start_background(reason: str) -> dict:
    """Run the automated analysis without a UI attached (used by the customer CDC consumer's alerts)."""
    with _bg_lock:
        if _bg_running["active"]:
            return {"status": "already running", **_bg_running}
        _bg_running.update(active=True, reason=reason, started_at=datetime.now(timezone.utc).isoformat())

    def work():
        try:
            run_auto_analysis(lambda e: None, trigger=reason)
        finally:
            _bg_running.update(active=False)

    threading.Thread(target=work, daemon=True).start()
    return {"status": "started", **_bg_running}


def list_reports() -> list[dict]:
    if not config.REPORTS_DIR.exists():
        return []
    out = []
    for p in sorted(config.REPORTS_DIR.glob("*.json"), reverse=True):
        r = json.loads(p.read_text(encoding="utf-8"))
        out.append({"id": r["id"], "created_at": r["created_at"], "churn_rate_pct": r["profile"]["churn_rate_pct"],
                    "auc": r["model"]["auc_mean"], "cost_usd": r["usage"]["total_cost_usd"],
                    "trigger": r.get("trigger", "manual")})
    return out


def get_report(report_id: str) -> dict | None:
    p = config.REPORTS_DIR / f"{report_id}.json"
    if not p.resolve().parent == config.REPORTS_DIR.resolve() or not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))
