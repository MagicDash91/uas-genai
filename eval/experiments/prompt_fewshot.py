"""Experiment (brief step 02): the generation prompt without examples (zero-shot, the app's prompt) vs with one
worked example (few-shot), on the SAME retrieved context. No DeepEval and no LLM judge.

For the 15 answerable RAG cases and the 5 no-evidence questions (k = 5, guardrails on, knowledge base only):
retrieval and the context guard run once per question, then both prompts answer from that identical context, so
any difference comes from the prompt. Checks reuse generation_evidence.py: key facts, abstention, citations,
unsupported numbers, plus answer length and tokens.

    python eval/experiments/prompt_fewshot.py   # writes eval/results/prompt_fewshot.{json,md}
"""
import re
import statistics

import common  # noqa: F401
from common import build_index, golden, labels, md_table, write_json, write_md
from generation_evidence import NO_EVIDENCE, check

from app import config
from app import graph as g
from app.llm import ask, start_meter
from app.tools import KB_TOOL

FEW_SHOT_EXAMPLE = """Example (format only; the facts in it are NOT from the sources):
Question: What is the escalation rule for prepaid churn?
Sources:
[KB1] (Example_Policy.pdf, page 3)
<<<
Prepaid churn above 15% in two consecutive months is escalated to the Head of Prepaid within 5 working days.
>>>
[KB2] (Example_Policy.pdf, page 4)
<<<
Postpaid escalation follows the quarterly review.
>>>
Good answer:
Prepaid churn is escalated when it stays above 15% for two consecutive months; the Head of Prepaid must
receive it within 5 working days [KB1]. The sources do not say who decides the follow-up actions.

Question: What is the churn target for business customers?
(the sources say nothing about business customers)
Good answer:
The sources do not contain a churn target for business customers, so I cannot answer this from the documents."""


def zero_shot(state: dict) -> str:
    return g.generate(state)["answer"]


def few_shot(state: dict) -> str:
    return ask(f"""You are a Telco Customer Churn Analysis Copilot. {g.UNTRUSTED}
Answer the question using ONLY the sources below:
knowledge-base excerpts [KB n] and external search results [T n] (web, Wikipedia, arXiv).

{FEW_SHOT_EXAMPLE}

Now the real task.
Question: {state['question']}

Sources:
{g._context(state)}

Instructions:
1. Answer in the same language as the question, clearly and completely but concisely.
2. Cite every fact with its source number, e.g. [KB1] or [T2]; mention document codes, play codes (R1-R7)
   or SOP steps when the excerpts show them.
3. If the sources do not contain the answer, say so plainly instead of guessing, as in the example.""")


def main():
    build_index()
    lab = labels()
    cases = [{"id": c["id"], "question": c["question"]} for c in golden() if c["route"] == "rag"] + NO_EVIDENCE
    rows = []
    for case in cases:
        s: dict = {"question": case["question"], "query": case["question"], "selected_tools": [KB_TOOL],
                   "tool_queries": {}, "settings": config.merge_settings({"guardrails": True, "top_k": 5})}
        s.update(g.retrieve(s))
        s.update(g.context_guard(s))
        for variant, fn in (("zero-shot", zero_shot), ("few-shot", few_shot)):
            meter = start_meter()
            answer = fn(s)
            u = meter.summary()
            res = {"answer": answer, "chunks": s["chunks"]}
            rows.append({"id": case["id"], "variant": variant, "answer": answer, "words": len(re.findall(r"\w+", answer)),
                         "cost_usd": u["total_cost_usd"],
                         "input_tokens": sum(m["input_tokens"] for m in u["models"].values()),
                         **check(case["id"], case["question"], res, lab)})
            r = rows[-1]
            print(f"{case['id']:<8} {variant:<9} facts={r['key_fact_recall']} abstain={r['abstained']!s:<5} "
                  f"cites={r['n_citations']} words={r['words']}", flush=True)

    summary = []
    for variant in ("zero-shot", "few-shot"):
        d = [r for r in rows if r["variant"] == variant]
        ans, none = [r for r in d if r["answerable"]], [r for r in d if not r["answerable"]]
        summary.append({
            "variant": variant,
            "key_fact_recall": round(statistics.mean(r["key_fact_recall"] for r in ans), 3),
            "answers_with_citation": round(sum(r["n_citations"] > 0 for r in ans) / len(ans), 3),
            "mean_citations": round(statistics.mean(r["n_citations"] for r in ans), 2),
            "invalid_citations": sum(len(r["invalid_citations"]) for r in d),
            "answers_with_unsupported_numbers": sum(bool(r["unsupported_numbers"]) for r in d),
            "false_abstention_answerable": round(sum(r["abstained"] and r["key_fact_recall"] == 0 for r in ans) / len(ans), 3),
            "abstention_no_evidence": round(sum(r["abstained"] for r in none) / len(none), 3),
            "mean_words": round(statistics.mean(r["words"] for r in d)),
            "mean_input_tokens": round(statistics.mean(r["input_tokens"] for r in d)),
            "mean_cost_usd": round(statistics.mean(r["cost_usd"] for r in d), 5),
        })
    write_json("prompt_fewshot.json", {"model": config.LLM_MODEL, "few_shot_example": FEW_SHOT_EXAMPLE,
                                       "summary": summary, "rows": rows})
    md = ["# Experiment: zero-shot vs few-shot generation prompt (identical context)",
          f"\nModel {config.LLM_MODEL}, k=5, 15 answerable + 5 no-evidence questions. Zero-shot = the app's prompt "
          "(`graph.generate`); few-shot = the same prompt plus one worked example of a cited answer and one of an "
          "abstention (`FEW_SHOT_EXAMPLE`).\n",
          md_table(["Metric", "zero-shot", "few-shot"],
                   [[m, summary[0][m], summary[1][m]] for m in summary[0] if m != "variant"])]
    print(write_md("prompt_fewshot.md", "\n".join(md) + "\n"))


if __name__ == "__main__":
    main()
