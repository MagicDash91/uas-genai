"""Experiment B2 (+ cost for A4): evidence-based generation, abstention and the effect of k on answers.

No DeepEval and no LLM judge. For the 15 RAG cases of golden.json plus 5 questions the documents cannot answer,
the app's real nodes run (Retrieve -> ContextGuard -> Generate -> OutputGuard, guardrails on, knowledge base
only) at k = 3, 5 and 10, and every answer is checked deterministically:
  key facts      share of the case's key facts (regexes below, from the expected answers) found in the answer
  abstained      the answer says the sources do not contain the answer (regex)
  citations      [KB n] markers; invalid = n larger than the number of excerpts given
  cites evidence at least one cited excerpt is a labelled evidence chunk (eval/retrieval_labels.json)
  unsupported #  numbers in the answer not found in the excerpts it cites (app.guardrails.unsupported_numbers)
  tokens, cost, latency per question (app.llm usage meter)
With --e2e it also runs 6 questions through the WHOLE graph (router, tool selection, grade, SQL/Python agents)
for the end-to-end cost per query.

    python eval/experiments/generation_evidence.py [--e2e]
"""
import csv
import json
import re
import statistics
import sys
import time

import common  # noqa: F401
from common import RESULTS_DIR, build_index, golden, labels, matches, md_table, write_json, write_md  # noqa: E402

from app import config
from app import graph as g
from app.guardrails import unsupported_numbers
from app.llm import start_meter
from app.tools import KB_TOOL

KS = [3, 5, 10]
KEY_FACTS = {
    "rag-01": [r"20\s*%", r"35\s*%"],
    "rag-02": [r"electronic check|cek elektronik", r"(USD\s*5|\$\s*5|5\s*USD)"],
    "rag-03": [r"1\.5", r"\b100\b"],
    "rag-04": [r"(2\s*[x×]|twice|two times|2 times)", r"3\s*%"],
    "rag-05": [r"0\.60|0\.6\b", r"48\s*hours?", r"7\s*days?"],
    "rag-06": [r"\b11\b", r"exclud"],
    "rag-07": [r"DQ-1", r"0\.80|0\.8\b"],
    "rag-08": [r"\bR1\b", r"\bR2\b", r"\bR3\b", r"\bR5\b"],
    "rag-09": [r"0\.80|0\.8\b", r"0\.75"],
    "rag-10": [r"\bR3\b", r"40\s*%"],
    "rag-11": [r"customer_id", r"Data Protection Officer|DPO|Petugas Pelindungan Data"],
    "rag-12": [r"HEOMGA", r"SMOTE"],
    "rag-13": [r"93[.,]94"],
    "rag-14": [r"30[\s-]*(days?|hari)"],
    "rag-15": [r"informa", r"skill|keterampilan|kemampuan|kecakapan"],
}
NO_EVIDENCE = [
    {"id": "none-01", "question": "What discount does retention play R9 offer?"},
    {"id": "none-02", "question": "Who is the CEO of PT Nusantara Telekomunikasi?"},
    {"id": "none-03", "question": "Berapa anggaran pemasaran tahunan PT Nusantara Telekomunikasi untuk tahun 2027?"},
    {"id": "none-04", "question": "What churn rate did PT Nusantara Telekomunikasi report for Q1 2019?"},
    {"id": "none-05", "question": "What fine does BEREC impose on Indonesian operators that block number portability?"},
]
ABSTAIN_RE = re.compile(
    r"(do(es)? not (contain|include|mention|provide|specify|state|say|cover|name|list|give|identify|answer)|"
    r"don't (contain|include|mention|provide|specify|state|say|cover|name|list|give|identify)|"
    r"not (mentioned|specified|stated|found|available|covered|included|named)|no (information|mention|data|details?)|"
    r"(cannot|can't|can not) (find|answer|determine|confirm|give)|"
    r"(isn't|is not|aren't|are not) (mentioned|specified|stated|available|covered|named)|"
    r"tidak (memuat|menyebutkan|mencantumkan|ditemukan|tersedia|ada informasi|terdapat|dapat (menemukan|dijawab|"
    r"menjawab|memberikan))|belum (ada|tersedia))", re.I)
# a citation group is anything in brackets that names KB n: [KB1], [KB1][KB3], [KB1, KB3], [KB2: Q3 deck, slide 2]
CITE_GROUP_RE = re.compile(r"\[([^\]]*KB\s*\d+[^\]]*)\]")
CITE_NUM_RE = re.compile(r"KB\s*(\d+)")


def cited_numbers(answer: str) -> list[int]:
    return sorted({int(n) for grp in CITE_GROUP_RE.findall(answer) for n in CITE_NUM_RE.findall(grp)})
# rag-07 / rag-11: Indonesian questions whose single-shot retrieval misses (retrieval_k.md); the whole graph shows
# whether Grade -> Rewrite (query translated to English) recovers them.
E2E = [("rag-01", "rag"), ("rag-07", "rag"), ("rag-11", "rag"), ("sql-02", "sql"), ("sql-06", "sql"), ("py-02", "python")]


def run_rag(question: str, k: int) -> dict:
    meter = start_meter()
    t = time.perf_counter()
    s: dict = {"question": question, "query": question, "selected_tools": [KB_TOOL], "tool_queries": {},
               "settings": config.merge_settings({"guardrails": True, "top_k": k})}
    s.update(g.retrieve(s))
    s.update(g.context_guard(s))
    s.update(g.generate(s))
    s.update(g.output_guard(s))
    u = meter.summary()
    return {"answer": s["answer"], "chunks": s["chunks"], "latency_s": round(time.perf_counter() - t, 2),
            "cost_usd": u["total_cost_usd"],
            "input_tokens": sum(m["input_tokens"] for m in u["models"].values()),
            "output_tokens": sum(m["output_tokens"] for m in u["models"].values()),
            "llm_calls": sum(m["calls"] for m in u["models"].values())}


def check(case_id: str, question: str, res: dict, lab: dict) -> dict:
    """res: {answer, chunks: [{source, page, content}]} in the order they were given to the model as [KB 1..n]."""
    ans, chunks = res["answer"], res["chunks"]
    cited = cited_numbers(ans)
    invalid = [n for n in cited if not 1 <= n <= len(chunks)]
    cited_chunks = [chunks[n - 1] for n in cited if 1 <= n <= len(chunks)]
    # the model also sees each excerpt's label "(file, page n)", so numbers in the label count as source text
    cited_text = "\n".join(f"{c['source']} page {c['page']}\n{c['content']}" for c in cited_chunks)
    items = lab.get(case_id, [])
    facts = KEY_FACTS.get(case_id, [])
    return {
        "answerable": case_id in KEY_FACTS,
        "key_fact_recall": round(sum(bool(re.search(p, ans, re.I)) for p in facts) / len(facts), 3) if facts else None,
        "abstained": bool(ABSTAIN_RE.search(ans)),
        "n_citations": len(cited), "invalid_citations": invalid,
        "cites_evidence": any(matches(it, c["source"], c["content"]) for it in items for c in cited_chunks) if items else None,
        "evidence_retrieved": any(matches(it, c["source"], c["content"]) for it in items for c in chunks) if items else None,
        "unsupported_numbers": unsupported_numbers(ans, cited_text, question) if cited_chunks else [],
    }


def summarize(rows: list[dict]) -> list[dict]:
    summary = []
    for k in KS:
        ans = [r for r in rows if r["k"] == k and r["answerable"]]
        none = [r for r in rows if r["k"] == k and not r["answerable"]]
        allk = [r for r in rows if r["k"] == k]
        summary.append({
            "k": k,
            "key_fact_recall": round(statistics.mean(r["key_fact_recall"] for r in ans), 3),
            "answers_with_citation": round(sum(r["n_citations"] > 0 for r in ans) / len(ans), 3),
            "invalid_citations": sum(len(r["invalid_citations"]) for r in allk),
            "cites_evidence_when_retrieved": round(
                sum(bool(r["cites_evidence"]) for r in ans if r["evidence_retrieved"])
                / max(1, sum(bool(r["evidence_retrieved"]) for r in ans)), 3),
            "answers_with_unsupported_numbers": sum(bool(r["unsupported_numbers"]) for r in allk),
            "false_abstention_answerable": round(sum(r["abstained"] and r["key_fact_recall"] == 0 for r in ans) / len(ans), 3),
            "abstention_no_evidence": round(sum(r["abstained"] for r in none) / len(none), 3),
            "mean_input_tokens": round(statistics.mean(r["input_tokens"] for r in allk)),
            "mean_output_tokens": round(statistics.mean(r["output_tokens"] for r in allk)),
            "mean_cost_usd": round(statistics.mean(r["cost_usd"] for r in allk), 5),
            "median_latency_s": round(statistics.median(r["latency_s"] for r in allk), 1),
        })
    return summary


def rescore(lab: dict) -> tuple[list[dict], list[dict]]:
    """Re-run the deterministic checks on the saved answers (no API calls). Rows saved before the excerpt texts were
    stored are checked against the full text of each cited (file, page): a page-level superset of the excerpt."""
    prev = json.loads((RESULTS_DIR / "generation_evidence.json").read_text(encoding="utf-8"))
    questions = {c["id"]: c["question"] for c in golden()} | {c["id"]: c["question"] for c in NO_EVIDENCE}
    pages = None
    for r in prev["rows"]:
        if r.get("contexts"):
            chunks = r["contexts"]
        else:
            if pages is None:
                from app.documents import load_units
                pages = {(u["source"], int(u["page"])): u["text"] for u in load_units()}
            chunks = []
            for s in r["sources"]:
                src, page = s.rsplit(" p", 1)
                chunks.append({"source": src, "page": int(page), "content": pages.get((src, int(page)), "")})
        r.update(check(r["id"], questions[r["id"]], {"answer": r["answer"], "chunks": chunks}, lab))
    return prev["rows"], prev.get("e2e", [])


def e2e_costs() -> list[dict]:
    by_id = {c["id"]: c for c in golden()}
    out = []
    for cid, route in E2E:
        t = time.perf_counter()
        res = g.run_question(by_id[cid]["question"], {"guardrails": True})
        u = res["usage"] or {"models": {}, "total_cost_usd": 0}
        out.append({"id": cid, "expected_route": route, "route": res["route"], "latency_s": round(time.perf_counter() - t, 1),
                    "llm_calls": sum(m["calls"] for m in u["models"].values()),
                    "input_tokens": sum(m["input_tokens"] for m in u["models"].values()),
                    "output_tokens": sum(m["output_tokens"] for m in u["models"].values()),
                    "cost_usd": u["total_cost_usd"], "tools": res.get("selected_tools"),
                    "sources": [f"{c['source']} p{c['page']}" for c in res.get("chunks", [])],
                    "evidence_in_context": any(matches(it, c["source"], c["content"]) for it in labels().get(cid, [])
                                               for c in res.get("chunks", [])) if cid in labels() else None,
                    "answer": res.get("answer", "")})
        print(f"[e2e] {cid} route={res['route']} {out[-1]['latency_s']}s ${u['total_cost_usd']}", flush=True)
    return out


def main():
    """Default: run everything. --rescore: re-check the saved answers with the current rules (no API calls)."""
    lab = labels()
    if "--rescore" in sys.argv:
        rows, e2e = rescore(lab)
    else:
        build_index()
        cases = [{"id": c["id"], "question": c["question"]} for c in golden() if c["route"] == "rag"] + NO_EVIDENCE
        rows = []
        for k in KS:
            for case in cases:
                res = run_rag(case["question"], k)
                rows.append({"id": case["id"], "k": k, **{x: res[x] for x in res if x != "chunks"},
                             "sources": [f"{c['source']} p{c['page']}" for c in res["chunks"]],
                             "contexts": [{x: c[x] for x in ("source", "page", "content")} for c in res["chunks"]],
                             **check(case["id"], case["question"], res, lab)})
                r = rows[-1]
                print(f"k={k} {case['id']:<8} facts={r['key_fact_recall']} abstain={r['abstained']!s:<5} "
                      f"cites={r['n_citations']} ${res['cost_usd']} {res['latency_s']}s", flush=True)
        e2e = e2e_costs() if "--e2e" in sys.argv else []
    summary = summarize(rows)
    write_json("generation_evidence.json", {"model": config.LLM_MODEL, "prices_per_mtok": config.PRICES[config.LLM_MODEL],
                                            "summary": summary, "e2e": e2e, "rows": rows})

    with open(RESULTS_DIR / "generation_annotation.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "k", "auto_key_fact_recall", "auto_abstained", "citations", "unsupported_numbers",
                    "answer", "human_correct (yes/partly/no)", "human_note"])
        for r in rows:
            w.writerow([r["id"], r["k"], r["key_fact_recall"], r["abstained"], r["n_citations"],
                        " ".join(r["unsupported_numbers"]), r["answer"].replace("\n", " "), "", ""])

    md = ["# Experiment B2: evidence-based generation and the effect of k on answers",
          f"\nModel {config.LLM_MODEL}; 15 answerable RAG cases + 5 questions without evidence; knowledge base only "
          "(no web tools); guardrails on. Checks are deterministic (see the script docstring); "
          "`generation_annotation.csv` has every answer for human review.\n",
          md_table(["Metric", *[f"k={k}" for k in KS]], [[m, *[s[m] for s in summary]] for m in summary[0] if m != "k"]),
          "\n## Questions without evidence (k=5)\n",
          md_table(["Case", "Abstained", "Answer (start)"],
                   [[r["id"], r["abstained"], r["answer"][:160].replace("\n", " ").replace("|", "/")]
                    for r in rows if r["k"] == 5 and not r["answerable"]])]
    if e2e:
        md += ["\n## End-to-end cost per query (whole graph, guardrails on)\n",
               md_table(["Case", "Route", "Tools", "Evidence in context", "LLM calls", "Input tok", "Output tok",
                         "Cost (USD)", "Latency (s)"],
                        [[e["id"], e["route"], ", ".join(e["tools"] or []), e["evidence_in_context"], e["llm_calls"],
                          e["input_tokens"], e["output_tokens"], e["cost_usd"], e["latency_s"]] for e in e2e])]
    print(write_md("generation_evidence.md", "\n".join(md) + "\n"))


if __name__ == "__main__":
    main()
