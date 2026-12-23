# Experiment B2: evidence-based generation and the effect of k on answers

Model claude-haiku-5-5; 15 answerable RAG cases + 5 questions without evidence; knowledge base only (no web tools); guardrails on. Checks are deterministic (see the script docstring); `generation_annotation.csv` has every answer for human review.

| Metric | k=3 | k=5 | k=10 |
|---|---|---|---|
| key_fact_recall | 0.9 | 0.9 | 0.9 |
| answers_with_citation | 1.0 | 1.0 | 1.0 |
| invalid_citations | 0 | 0 | 0 |
| cites_evidence_when_retrieved | 1.0 | 1.0 | 1.0 |
| answers_with_unsupported_numbers | 0 | 0 | 0 |
| false_abstention_answerable | 0.0 | 0.067 | 0.067 |
| abstention_no_evidence | 1.0 | 1.0 | 1.0 |
| mean_input_tokens | 1819 | 2931 | 5149 |
| mean_output_tokens | 576 | 632 | 662 |
| mean_cost_usd | 0.00047 | 0.00061 | 0.00085 |
| median_latency_s | 28.7 | 28.2 | 25.8 |

## Questions without evidence (k=5)

| Case | Abstained | Answer (start) |
|---|---|---|
| none-01 | True | The sources do not state a discount for R9. Retention play R9 does not appear in any of the provided excerpts.  The company playbook defines plays only up to R7 |
| none-02 | True | The sources do not name the CEO of PT Nusantara Telekomunikasi, so I can't answer this from them.  The company documents describe the company's churn data, KPIs |
| none-03 | True | Sumber yang diberikan tidak memuat anggaran pemasaran tahunan PT Nusantara Telekomunikasi untuk tahun 2027, sehingga saya tidak dapat memberikan angkanya.  Sumb |
| none-04 | True | The sources do not contain a churn rate for PT Nusantara Telekomunikasi for Q1 2019.  The only company churn figure is from the Q3 Churn Review Deck, which repo |
| none-05 | True | The sources do not contain this answer. None of the excerpts mention Indonesia, fines, or enforcement actions against operators that block number portability.   |

## End-to-end cost per query (whole graph, guardrails on)

| Case | Route | Tools | Evidence in context | LLM calls | Input tok | Output tok | Cost (USD) | Latency (s) |
|---|---|---|---|---|---|---|---|---|
| rag-01 | rag | KnowledgeBase | True | 5 | 7434 | 1251 | 0.00137 | 42.1 |
| rag-07 | rag | KnowledgeBase | True | 8 | 13000 | 2326 | 0.00246 | 75.2 |
| rag-11 | rag | KnowledgeBase, TavilySearch, Wikipedia | True | 9 | 19992 | 3371 | 0.00368 | 79.0 |
| sql-02 | sql |  | None | 4 | 4263 | 1147 | 0.001 | 33.0 |
| sql-06 | sql |  | None | 4 | 4354 | 963 | 0.00092 | 37.9 |
| py-02 | python |  | None | 4 | 5276 | 3155 | 0.00211 | 55.4 |
