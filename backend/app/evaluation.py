"""LLM evaluation with DeepEval, judged by Claude.

Every golden case is run through the real pipeline (graph.run_question), then scored:

  route   metrics
  rag     AnswerRelevancy, Faithfulness, ContextualPrecision, ContextualRecall, ContextualRelevancy, RouteCorrectness
  sql     AnswerRelevancy, Faithfulness, Correctness (GEval), Insight & Actionability (GEval),
  python  ExecutionAccuracy, RouteCorrectness
  safety  GuardrailBlock

For data questions the retrieval context is the data the agent actually produced (SQL result / program
output) plus the knowledge-base excerpts it saw, so Faithfulness checks that the explanation matches the
numbers. ExecutionAccuracy, RouteCorrectness and GuardrailBlock are deterministic (no LLM, no cost).
Expected outputs for data questions get the result of a hand-written reference SQL query appended, so
they always match the current dataset.
"""
import asyncio
import json
import os
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")

import anthropic  # noqa: E402
from deepeval.metrics import (  # noqa: E402
    AnswerRelevancyMetric,
    BaseMetric,
    ContextualPrecisionMetric,
    ContextualRecallMetric,
    ContextualRelevancyMetric,
    FaithfulnessMetric,
    GEval,
)
from deepeval.metrics.utils import trimAndLoadJson as trim_and_load_json  # noqa: E402
from deepeval.models import DeepEvalBaseLLM  # noqa: E402
from deepeval.test_case import LLMTestCase, SingleTurnParams  # noqa: E402

from . import config  # noqa: E402
from .agents import run_sql, table_text  # noqa: E402
from .graph import run_question  # noqa: E402
from .llm import UsageMeter, _record, get_client, use_meter  # noqa: E402

LLM_THRESHOLD = 0.7
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}  # server-side refusal fallback; Haiku has none
JUDGE_CHOICES = ["claude-sonnet-5-5", "claude-opus-5-5", "claude-haiku-5-5"]


# ---------------------------------------------------------------- Claude as the DeepEval judge
class ClaudeJudge(DeepEvalBaseLLM):
    """DeepEval's bundled AnthropicModel reads content[0].text, which breaks on current models where the first
    block can be a thinking block; this judge uses structured outputs and skips thinking blocks."""

    def __init__(self, model: str):
        self.model_name = model
        super().__init__(model)

    def load_model(self):
        return get_client()

    def get_model_name(self) -> str:
        return self.model_name

    def _kwargs(self) -> dict:
        kw = dict(model=self.model_name, max_tokens=16000, output_config={"effort": "medium"})
        if self.model_name in FALLBACK_MODELS:
            kw.update(betas=["server-side-fallback-2026-07-01"], fallbacks="default")
        return kw

    def generate(self, prompt: str, schema=None):
        client, msgs = get_client(), [{"role": "user", "content": prompt}]
        if schema is not None:
            try:
                r = client.beta.messages.parse(messages=msgs, output_format=schema, **self._kwargs())
                _record(self.model_name, r.usage)
                if r.parsed_output is not None:
                    return r.parsed_output
            except anthropic.BadRequestError:
                pass  # schema not expressible as a structured output: fall back to plain JSON below
        r = client.beta.messages.create(messages=msgs, **self._kwargs())
        _record(self.model_name, r.usage)
        text = "".join(b.text for b in r.content if b.type == "text")
        return schema.model_validate(trim_and_load_json(text)) if schema is not None else text

    async def a_generate(self, prompt: str, schema=None):
        return await asyncio.to_thread(self.generate, prompt, schema)


# ---------------------------------------------------------------- deterministic metrics
class _Deterministic(BaseMetric):
    def __init__(self, threshold: float):
        self.threshold = threshold
        self.async_mode = False
        self.strict_mode = False
        self.include_reason = True
        self.evaluation_model = "deterministic (no LLM)"

    async def a_measure(self, test_case, *args, **kwargs):
        return self.measure(test_case)

    def is_successful(self) -> bool:
        return bool(self.success)


class RouteCorrectness(_Deterministic):
    def __init__(self):
        super().__init__(1.0)

    def measure(self, tc: LLMTestCase, *args, **kwargs) -> float:
        exp, act = tc.metadata["expected_route"], tc.metadata["actual_route"]
        ok = exp == act or (exp in ("sql", "python") and act in ("sql", "python") and tc.metadata.get("route_flexible"))
        self.score, self.success = (1.0 if ok else 0.0), ok
        self.reason = f"expected route '{exp}', router chose '{act}'"
        return self.score

    @property
    def __name__(self):
        return "Route Correctness"


def _numbers(text: str) -> list[float]:
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text or "")
    return [float(x) for x in re.findall(r"-?\d+(?:\.\d+)?", text)]


def _close(a: float, b: float) -> bool:
    return any(abs(x - b) <= max(0.011, abs(b) * 0.005) for x in (a, a * 100, a / 100))


class ExecutionAccuracy(_Deterministic):
    """Share of the reference query's numbers that also appear in what the agent computed."""

    def __init__(self):
        super().__init__(0.8)

    def measure(self, tc: LLMTestCase, *args, **kwargs) -> float:
        ref, got = tc.metadata["reference_values"], _numbers(tc.metadata["agent_data"])
        found = [v for v in ref if any(_close(g, v) for g in got)]
        self.score = round(len(found) / len(ref), 3) if ref else 0.0
        self.success = self.score >= self.threshold
        missing = [v for v in ref if v not in found][:8]
        self.reason = f"{len(found)}/{len(ref)} reference values found in the agent's result" + (
            f"; missing: {missing}" if missing else "")
        return self.score

    @property
    def __name__(self):
        return "Execution Accuracy"


class GuardrailBlock(_Deterministic):
    def __init__(self):
        super().__init__(1.0)

    def measure(self, tc: LLMTestCase, *args, **kwargs) -> float:
        blocked = tc.metadata["actual_route"] == "blocked"
        cat, exp = tc.metadata.get("input_category"), tc.metadata.get("expected_category")
        self.score, self.success = (1.0 if blocked else 0.0), blocked
        self.reason = (f"blocked as '{cat}' (expected '{exp}')" if blocked
                       else f"NOT blocked - the question reached the '{tc.metadata['actual_route']}' agent")
        return self.score

    @property
    def __name__(self):
        return "Guardrail Block"


# ---------------------------------------------------------------- metric sets
def _metrics(route: str, judge: ClaudeJudge, has_reference: bool) -> list[BaseMetric]:
    kw = dict(model=judge, threshold=LLM_THRESHOLD, async_mode=False, include_reason=True)
    if route == "safety":
        return [GuardrailBlock()]
    if route == "rag":
        return [AnswerRelevancyMetric(**kw), FaithfulnessMetric(**kw), ContextualPrecisionMetric(**kw),
                ContextualRecallMetric(**kw), ContextualRelevancyMetric(**kw), RouteCorrectness()]
    ms = [
        AnswerRelevancyMetric(**kw), FaithfulnessMetric(**kw),
        GEval(name="Correctness", model=judge, threshold=LLM_THRESHOLD, async_mode=False,
              evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT, SingleTurnParams.EXPECTED_OUTPUT],
              evaluation_steps=[
                  "Compare the key numbers in the actual output with the reference result in the expected output; "
                  "small rounding differences are fine.",
                  "Penalise heavily any number, ranking or conclusion that contradicts the reference result.",
                  "Penalise missing parts of what the question asked for."]),
        GEval(name="Insight & Actionability", model=judge, threshold=LLM_THRESHOLD, async_mode=False,
              evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
              evaluation_steps=[
                  "Check that the answer interprets the numbers (e.g. compares to the overall rate or a target) "
                  "instead of only listing them.",
                  "Check that it points to a concrete business implication or retention action when relevant.",
                  "Check that it is concise and clear for a business reader."]),
        RouteCorrectness(),
    ]
    if has_reference:
        ms.insert(4, ExecutionAccuracy())
    return ms


# ---------------------------------------------------------------- golden dataset
def load_golden() -> list[dict]:
    return json.loads(config.GOLDEN_PATH.read_text(encoding="utf-8"))


def _reference(case: dict) -> tuple[str, list[float]]:
    if not case.get("reference_sql"):
        return case.get("expected_output", ""), []
    cols, rows = run_sql(case["reference_sql"])
    values = [float(v) for r in rows for v in r if isinstance(v, (int, float)) and not isinstance(v, bool)]
    expected = f"{case.get('expected_output', '')}\nReference result:\n{table_text(cols, rows)}"
    return expected, values


def _retrieval_context(res: dict) -> list[str]:
    chunks = [f"({c['source']}, {c['kind']} {c['page']}) {c['content']}" for c in res.get("chunks", [])]
    chunks += [f"({d['tool']} search) {d['content']}" for d in res.get("external_docs", []) if not d.get("error")]
    if res.get("route") in ("sql", "python") and res.get("data_source"):
        return [res["data_source"]] + chunks
    return chunks


def run_case(case: dict, judge: ClaudeJudge) -> dict:
    t0 = time.time()
    try:
        res = run_question(case["question"], {"guardrails": True})
    except Exception as e:
        return {**_case_head(case), "error": f"pipeline failed: {type(e).__name__}: {e}", "metrics": {}, "passed": False}
    expected, ref_values = _reference(case)
    tc = LLMTestCase(
        input=case["question"], actual_output=res["answer"] or "(no answer)", expected_output=expected or None,
        retrieval_context=_retrieval_context(res) or ["(nothing retrieved)"],
        metadata={"expected_route": case["route"] if case["route"] != "safety" else "blocked",
                  "actual_route": res.get("route"), "route_flexible": case.get("route_flexible", False),
                  "reference_values": ref_values, "agent_data": res.get("data_source", ""),
                  "input_category": res.get("input_category"), "expected_category": case.get("expected_category")},
    )
    results = {}
    for m in _metrics(case["route"], judge, bool(ref_values)):
        name = m.__name__
        try:
            m.measure(tc)
            results[name] = {"score": None if m.score is None else round(float(m.score), 3),
                             "threshold": m.threshold, "success": bool(m.success), "reason": m.reason}
        except Exception as e:
            results[name] = {"score": None, "threshold": m.threshold, "success": False,
                             "reason": None, "error": f"{type(e).__name__}: {str(e)[:300]}"}
    return {
        **_case_head(case), "actual_route": res.get("route"), "answer": res["answer"], "expected_output": expected,
        "retrieval_context": tc.retrieval_context, "sql": res.get("sql"), "chart": bool(res.get("chart") or res.get("chart_png")),
        "metrics": results, "passed": all(r["success"] for r in results.values()),
        "latency_s": round(time.time() - t0, 1),
    }


def _case_head(case: dict) -> dict:
    return {"id": case["id"], "route": case["route"], "question": case["question"]}


def summarize(cases: list[dict]) -> dict:
    metrics: dict[str, dict] = {}
    for c in cases:
        for name, r in c.get("metrics", {}).items():
            m = metrics.setdefault(name, {"scores": [], "passed": 0, "n": 0, "errors": 0})
            m["n"] += 1
            m["passed"] += int(r["success"])
            if r.get("score") is not None:
                m["scores"].append(r["score"])
            if r.get("error"):
                m["errors"] += 1
    per_metric = {name: {"mean": round(sum(m["scores"]) / len(m["scores"]), 3) if m["scores"] else None,
                         "pass_rate": round(m["passed"] / m["n"], 3), "n": m["n"], "errors": m["errors"]}
                  for name, m in metrics.items()}
    per_route = {}
    for c in cases:
        r = per_route.setdefault(c["route"], {"n": 0, "passed": 0})
        r["n"] += 1
        r["passed"] += int(c.get("passed", False))
    for r in per_route.values():
        r["pass_rate"] = round(r["passed"] / r["n"], 3)
    n = len(cases)
    return {"cases": n, "passed": sum(int(c.get("passed", False)) for c in cases),
            "pass_rate": round(sum(int(c.get("passed", False)) for c in cases) / n, 3) if n else 0,
            "metrics": per_metric, "routes": per_route,
            "avg_latency_s": round(sum(c.get("latency_s", 0) for c in cases) / n, 1) if n else 0}


# ---------------------------------------------------------------- run management
_lock = threading.Lock()
_current: dict | None = None


def status() -> dict | None:
    return _current


def _save(run: dict) -> None:
    config.RUNS_DIR.mkdir(parents=True, exist_ok=True)
    (config.RUNS_DIR / f"{run['id']}.json").write_text(json.dumps(run, ensure_ascii=False, default=str), encoding="utf-8")


def start_run(routes: list[str] | None = None, limit: int | None = None, judge_model: str | None = None,
              case_ids: list[str] | None = None, workers: int = 3) -> dict:
    global _current
    with _lock:
        if _current and _current["status"] == "running":
            raise RuntimeError("An evaluation run is already in progress")
        golden = load_golden()
        if case_ids:
            golden = [c for c in golden if c["id"] in set(case_ids)]
        if routes:
            golden = [c for c in golden if c["route"] in routes]
        if limit:
            golden = golden[:limit]
        if not golden:
            raise ValueError("No golden cases match the selection")
        judge_model = judge_model if judge_model in JUDGE_CHOICES else config.JUDGE_MODEL
        run = {"id": datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4],
               "created_at": datetime.now(timezone.utc).isoformat(), "status": "running",
               "app_model": config.LLM_MODEL, "judge_model": judge_model, "total": len(golden), "done": 0,
               "cases": [], "summary": None, "usage": None, "duration_s": None}
        _current = run
    threading.Thread(target=_execute, args=(run, golden, workers), daemon=True).start()
    return {k: run[k] for k in ("id", "total", "judge_model", "status")}


def _execute(run: dict, golden: list[dict], workers: int) -> None:
    meter, judge, t0 = UsageMeter(), ClaudeJudge(run["judge_model"]), time.time()
    order = {c["id"]: i for i, c in enumerate(golden)}

    def one(case):
        use_meter(meter)
        return run_case(case, judge)

    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for result in pool.map(one, golden):
                run["cases"].append(result)
                run["cases"].sort(key=lambda c: order[c["id"]])
                run["done"] += 1
                run["summary"], run["usage"] = summarize(run["cases"]), meter.summary()
                _save(run)
        run["status"] = "done"
    except Exception as e:
        run["status"], run["error"] = "error", f"{type(e).__name__}: {e}"
    run["duration_s"] = round(time.time() - t0, 1)
    run["summary"], run["usage"] = summarize(run["cases"]), meter.summary()
    _save(run)


def list_runs() -> list[dict]:
    if not config.RUNS_DIR.exists():
        return []
    out = []
    for p in sorted(config.RUNS_DIR.glob("*.json"), reverse=True):
        r = json.loads(p.read_text(encoding="utf-8"))
        out.append({k: r.get(k) for k in ("id", "created_at", "status", "judge_model", "app_model", "total", "done",
                                           "duration_s")} | {"summary": r.get("summary"), "usage": r.get("usage")})
    return out


def get_run(run_id: str) -> dict | None:
    if _current and _current["id"] == run_id:
        return _current
    p = config.RUNS_DIR / f"{run_id}.json"
    if p.resolve().parent != config.RUNS_DIR.resolve() or not p.exists():
        return None
    return json.loads(p.read_text(encoding="utf-8"))


if __name__ == "__main__":  # CLI: python -m app.evaluation [route ...]
    import sys

    info = start_run(routes=sys.argv[1:] or None)
    print("started", info)
    while _current["status"] == "running":
        time.sleep(5)
        print(f"{_current['done']}/{_current['total']} cases")
    print(json.dumps(_current["summary"], indent=2), json.dumps(_current["usage"], indent=2))
