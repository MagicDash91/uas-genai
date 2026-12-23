"""Experiment B1: effect of k, retrieval mode and reranking on retrieval quality (local only, no API cost).

For the 15 RAG cases of eval/golden.json and the hand-written evidence in eval/retrieval_labels.json:
  Hit@k       at least one evidence chunk in the top k
  Recall@k    share of the case's evidence items found in the top k
  Precision@k share of the top k chunks that are evidence chunks
  MRR         1 / rank of the first evidence chunk (0 if none in the top 10)
  Context     average characters handed to the generator at k (drives tokens and cost)
Every configuration retrieves the top 10 once; the top k is a prefix of it (fusion and reranking keep order).

    python eval/experiments/retrieval_k.py                 # run, write eval/results/retrieval_k.{json,md}
    python eval/experiments/retrieval_k.py --check-labels  # show which chunks each evidence item matches
"""
import statistics
import sys
import time

import common  # noqa: F401  (sets up paths and env first)
from common import build_index, golden, labels, matches, md_table, write_json, write_md

KS = [1, 3, 5, 10]
CONFIGS = [  # (name, mode, rerank)
    ("BM25", "bm25", False),
    ("Dense", "dense", False),
    ("Hybrid a=0.7", "hybrid", False),
    ("Hybrid + rerank (default)", "hybrid", True),
]


def check_labels(idx, lab):
    for cid, items in lab.items():
        for item in items:
            hits = [c for c in idx.chunks if matches(item, c["source"], c["text"])]
            print(f"{cid} {item['source']} {item['all']} -> {len(hits)} chunk(s): "
                  + ", ".join(f"{c['source'][:22]} p{c['page']}" for c in hits[:5]))
            if not hits:
                print("   !! no chunk matches this evidence item")


def evaluate(hits: list[dict], items: list[dict], k: int) -> dict:
    top = hits[:k]
    found = [any(matches(it, h["source"], h["content"]) for h in top) for it in items]
    rel = [any(matches(it, h["source"], h["content"]) for it in items) for h in top]
    return {"hit": float(any(found)), "recall": sum(found) / len(items), "precision": sum(rel) / k,
            "context_chars": sum(len(h["content"]) for h in top)}


def first_rank(hits: list[dict], items: list[dict]) -> int | None:
    for r, h in enumerate(hits, 1):
        if any(matches(it, h["source"], h["content"]) for it in items):
            return r
    return None


def main():
    idx = build_index()
    lab = labels()
    if "--check-labels" in sys.argv:
        check_labels(idx, lab)
        return
    cases = [c for c in golden() if c["route"] == "rag"]
    results, per_case = [], {}
    for name, mode, rr in CONFIGS:
        rows, latencies = [], []
        for case in cases:
            t = time.perf_counter()
            hits = idx.search(case["question"], k=10, mode=mode, rerank=rr)
            latencies.append(time.perf_counter() - t)
            items = lab[case["id"]]
            rank = first_rank(hits, items)
            rows.append({"id": case["id"], "first_rank": rank,
                         "by_k": {k: evaluate(hits, items, k) for k in KS},
                         "top10": [f"{h['source']} p{h['page']}" for h in hits]})
        per_case[name] = rows
        for k in KS:
            m = [r["by_k"][k] for r in rows]
            results.append({"config": name, "k": k,
                            "hit": round(statistics.mean(x["hit"] for x in m), 3),
                            "recall": round(statistics.mean(x["recall"] for x in m), 3),
                            "precision": round(statistics.mean(x["precision"] for x in m), 3),
                            "mrr": round(statistics.mean(1 / r["first_rank"] if r["first_rank"] else 0 for r in rows), 3),
                            "context_chars": round(statistics.mean(x["context_chars"] for x in m)),
                            "latency_s": round(statistics.median(latencies), 3)})
        print(f"[{name}] done, median latency {statistics.median(latencies):.2f} s", flush=True)

    write_json("retrieval_k.json", {"cases": len(cases), "chunks": len(idx.chunks), "summary": results,
                                    "per_case": per_case})
    md = ["# Experiment B1: effect of k, mode and reranking on retrieval",
          f"\n{len(cases)} RAG cases, {len(idx.chunks)} chunks (chunk_size 1400, overlap 250), evidence labels in "
          "`eval/retrieval_labels.json`. Latency = median per query on CPU (reranking scores 20 candidates).\n",
          md_table(["Config", "k", "Hit@k", "Recall@k", "Precision@k", "MRR", "Context chars", "Latency (s)"],
                   [[r["config"], r["k"], r["hit"], r["recall"], r["precision"], r["mrr"], r["context_chars"],
                     r["latency_s"]] for r in results]),
          "\n## Rank of the first evidence chunk per case\n",
          md_table(["Case", *[n for n, _, _ in CONFIGS]],
                   [[c["id"], *[next(r["first_rank"] for r in per_case[n] if r["id"] == c["id"]) or "miss (>10)"
                                for n, _, _ in CONFIGS]] for c in cases])]
    print(write_md("retrieval_k.md", "\n".join(md) + "\n"))


if __name__ == "__main__":
    main()
