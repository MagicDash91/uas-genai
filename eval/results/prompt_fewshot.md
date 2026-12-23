# Experiment: zero-shot vs few-shot generation prompt (identical context)

Model claude-haiku-5-5, k=5, 15 answerable + 5 no-evidence questions. Zero-shot = the app's prompt (`graph.generate`); few-shot = the same prompt plus one worked example of a cited answer and one of an abstention (`FEW_SHOT_EXAMPLE`).

| Metric | zero-shot | few-shot |
|---|---|---|
| key_fact_recall | 0.9 | 0.9 |
| answers_with_citation | 1.0 | 1.0 |
| mean_citations | 2.67 | 2.87 |
| invalid_citations | 0 | 0 |
| answers_with_unsupported_numbers | 0 | 0 |
| false_abstention_answerable | 0.067 | 0.067 |
| abstention_no_evidence | 1.0 | 1.0 |
| mean_words | 139 | 115 |
| mean_input_tokens | 2637 | 2921 |
| mean_cost_usd | 0.00056 | 0.00057 |
