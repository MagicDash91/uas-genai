# Experiment B1: effect of k, mode and reranking on retrieval

15 RAG cases, 2333 chunks (chunk_size 1400, overlap 250), evidence labels in `eval/retrieval_labels.json`. Latency = median per query on CPU (reranking scores 20 candidates).

| Config | k | Hit@k | Recall@k | Precision@k | MRR | Context chars | Latency (s) |
|---|---|---|---|---|---|---|---|
| BM25 | 1 | 0.267 | 0.267 | 0.267 | 0.469 | 784 | 0.006 |
| BM25 | 3 | 0.667 | 0.667 | 0.267 | 0.469 | 2681 | 0.006 |
| BM25 | 5 | 0.733 | 0.733 | 0.173 | 0.469 | 4711 | 0.006 |
| BM25 | 10 | 0.733 | 0.733 | 0.087 | 0.469 | 10479 | 0.006 |
| Dense | 1 | 0.133 | 0.133 | 0.133 | 0.228 | 897 | 0.031 |
| Dense | 3 | 0.333 | 0.333 | 0.111 | 0.228 | 2953 | 0.031 |
| Dense | 5 | 0.4 | 0.4 | 0.08 | 0.228 | 5087 | 0.031 |
| Dense | 10 | 0.4 | 0.4 | 0.04 | 0.228 | 10439 | 0.031 |
| Hybrid a=0.7 | 1 | 0.2 | 0.2 | 0.2 | 0.335 | 904 | 0.04 |
| Hybrid a=0.7 | 3 | 0.333 | 0.333 | 0.111 | 0.335 | 2854 | 0.04 |
| Hybrid a=0.7 | 5 | 0.467 | 0.467 | 0.093 | 0.335 | 4980 | 0.04 |
| Hybrid a=0.7 | 10 | 0.733 | 0.733 | 0.08 | 0.335 | 10320 | 0.04 |
| Hybrid + rerank (default) | 1 | 0.6 | 0.6 | 0.6 | 0.717 | 1094 | 24.096 |
| Hybrid + rerank (default) | 3 | 0.8 | 0.8 | 0.311 | 0.717 | 3296 | 24.096 |
| Hybrid + rerank (default) | 5 | 0.867 | 0.867 | 0.2 | 0.717 | 5615 | 24.096 |
| Hybrid + rerank (default) | 10 | 0.867 | 0.867 | 0.1 | 0.717 | 11353 | 24.096 |

## Rank of the first evidence chunk per case

| Case | BM25 | Dense | Hybrid a=0.7 | Hybrid + rerank (default) |
|---|---|---|---|---|
| rag-01 | 2 | miss (>10) | 7 | 1 |
| rag-02 | 3 | miss (>10) | 7 | 2 |
| rag-03 | 1 | 3 | 2 | 1 |
| rag-04 | 1 | 1 | 1 | 1 |
| rag-05 | 2 | 2 | 2 | 1 |
| rag-06 | 1 | miss (>10) | 4 | 1 |
| rag-07 | miss (>10) | miss (>10) | miss (>10) | miss (>10) |
| rag-08 | 5 | 3 | 4 | 2 |
| rag-09 | 1 | 4 | 1 | 1 |
| rag-10 | 2 | miss (>10) | 10 | 1 |
| rag-11 | miss (>10) | miss (>10) | miss (>10) | miss (>10) |
| rag-12 | 2 | miss (>10) | miss (>10) | 1 |
| rag-13 | 2 | miss (>10) | 7 | 1 |
| rag-14 | miss (>10) | miss (>10) | miss (>10) | 2 |
| rag-15 | miss (>10) | 1 | 1 | 4 |
