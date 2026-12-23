# Telco Customer Churn Analysis Copilot (UAS Gen AI)

An **automated data-analysis assistant** for telecom customer churn, built on the multi-agent design from the
UTS project (router, RAG / SQL / Python agents, guardrails, hybrid retrieval). It has a **Next.js** UI, a
**FastMCP** database server, **change data capture** (Debezium + Kafka) and **LLM evaluation with DeepEval**.

![Telco Customer Churn Analysis Copilot architecture](docs/architecture.png)

<sub>Architecture overview. In the code, the retry loop runs **Grade → Rewrite → Multi-Retrieve** (see
[LangGraph workflow](#langgraph-workflow)); the evaluation bars are illustrative, not measured scores.</sub>

| | |
|---|---|
| LLM | Claude Haiku 5.5 (`claude-haiku-5-5`) via the Anthropic SDK, structured outputs for routing/guards |
| Judge (DeepEval) | Claude Sonnet 5.5 by default (selectable: Opus 5.5 / Haiku 5.5) |
| Orchestration | LangGraph (live workflow diagram in the UI) |
| RAG | 26 PDF/PPTX documents (1,015 pages, 2,333 chunks), hybrid BM25 + Qdrant vectors, weighted score fusion, **cross-encoder reranking** (`bge-reranker-v2-m3`), optional **HyDE** |
| Tools | LLM-selected: TavilySearch (web), Wikipedia, arXiv; knowledge base always searched |
| Vector DB | Qdrant server in Docker (persistent, shared, incremental sync); in-memory fallback when it is down |
| Database access | **FastMCP server** (`churn-data`): read-only SQL + KPI tools, used by the SQL agent and any MCP client |
| Guardrails | User query (InputGuard), documents and tool results (ContextGuard), code (SQL/Python), answers (OutputGuard) |
| CDC | Postgres → Debezium → Kafka → consumers (knowledge base → Qdrant, customers → SQLite + KPI alerts) |
| Embeddings | `paraphrase-multilingual-MiniLM-L12-v2`, local (Indonesian questions match English docs) |
| Data | IBM Telco Customer Churn, 7,043 customers × 21 columns → SQLite |
| Observability | **LangSmith** tracing: one trace per question with every node, Claude call (tokens + cost), search, rerank and tool; a link to it in the UI |
| ML | scikit-learn logistic regression churn-risk model (5-fold ROC-AUC 0.843) |
| Backend / UI | FastAPI (:8030, SSE streaming) / Next.js 14 + Tailwind + Recharts (:3030) |

## LangGraph workflow

```
START → InputGuard ──blocked──────────────────────────────────────────────────────────────→ END
            │ allowed
          Router ──rag──→ ToolSelection → Multi-retrieve → ContextGuard → Grade ──sufficient──→ Generate ─┐
            │                                   ↑                           │ weak                         │
            │                                   └──────── Rewrite ←─────────┘ (new query + tools)          │
            ├──sql────→ SQL agent (reads the DB through the FastMCP server) ──────────────────────────────┤
            └──python─→ Python agent (pandas / scikit-learn / matplotlib in a subprocess) ────────────────┤
                                                                                         OutputGuard ←─────┘ → END
```

| Node | What it does |
|---|---|
| InputGuard | Guardrail on the **user query**: prompt-injection regex (EN/ID), then an LLM topic/intent check (allow / off-topic / injection / harmful) |
| Router | Structured LLM decision: `rag` (documents), `sql` (numbers from the table) or `python` (charts, statistics, models) |
| ToolSelection | The LLM picks external tools (TavilySearch, Wikipedia, arXiv) and writes a query for each; the knowledge base is always searched |
| Multi-retrieve | Hybrid KB search + the chosen tools in parallel (each tool retried once, failures never break the answer). The 20 fused candidates are **reranked** by a cross-encoder and the best top-k kept; with **HyDE** on, the vector search embeds an LLM-written hypothetical passage instead of the question |
| ContextGuard | Guardrail on **documents**: removes retrieved text that tries to instruct the model, masks PII |
| Grade / Rewrite | Is the context sufficient? If not, rewrite the query and possibly switch tools (once) |
| Generate | Cited answer: `[KB n]` for documents, `[T n]` for tool results |
| SQL / Python agents | Write code → guardrail check → run → fix on error (max 3 tries) → explain with KB excerpts |
| OutputGuard | Every number must come from the data or the sources (rewrite once if not); PII masking |

The Copilot page draws this graph live: the node running now pulses, the path taken turns green, unused
branches stay grey. **Expand ⤢** opens it full size for presentations.

## What the app does

1. **Copilot (chat):** ask in English or Indonesian. The UI shows the live workflow, an agent trace per node
   (guard checks, route, chosen tools and their queries, retrieved chunks with dense/BM25 ranks, SQL attempts
   "via MCP"), the answer, an automatic chart, the SQL/Python code, the result table, and the cited PDF pages,
   PPTX slides and external sources.
2. **Auto Analysis (the automation):** one click runs the *Monthly Churn Review SOP*: profiling and
   data-quality rules → segment lift and high-risk segments → churn-risk model with risk tiers, revenue at
   risk and the top customers by expected revenue saved → the LLM plans 4-5 deep-dive analyses → SQL/Python
   agents run them → RAG retrieves the matching retention plays → the LLM writes an executive report → the
   grounding guardrail verifies every number. Reports are saved and downloadable as `.md`. With CDC on, a KPI
   alert starts this analysis automatically.
3. **Dataset:** profile, histograms (stayed vs churned), segment churn and lift table, DQ checks, CSV upload.
4. **Knowledge Base:** upload or remove PDF/PPTX files (uploads are security-scanned; the index updates
   automatically), plus a retrieval playground comparing hybrid, dense and BM25 search.
5. **Evaluation:** run DeepEval on the golden dataset from the UI, with run history, metric charts and
   per-case reasons.
6. **Live CDC:** Debezium connector status, live churn KPI vs. target, alerts, recent customer changes and
   recently indexed pages.

## Screenshots

All screenshots come from the running app (Claude Haiku 5.5, 7,050 customers, 26 documents, CDC mode).

### Copilot

**Python agent.** "Plot churn rate by tenure group as a bar chart and describe the trend." The router picks
the Python agent, the live LangGraph diagram shows the path taken, and the answer is grounded (58.3 s,
$0.0019). Churn falls from 47.97% in the first year to 9.83% after 4 years.

![Copilot: Python agent answer with table and live LangGraph workflow](docs/screenshots/01-copilot-python-chart.jpg)

**The same answer, scrolled down:** the matplotlib chart, the generated Python code, the program output and
the agent trace (Python agent: attempt 1 ran OK; OutputGuard verified 3 derived numbers, no PII).

![Copilot: chart, generated Python code and agent trace](docs/screenshots/02-copilot-python-code.jpg)

**RAG agent.** "What are the churn risk tiers and the contact SLA for each tier?" ToolSelection keeps only
the knowledge base, hybrid retrieval finds the KPI handbook, and the answer cites `[KB n]` with page numbers.
It uses the company thresholds and flags an arXiv paper's different cut-offs as external, not policy.

![Copilot: RAG answer with cited knowledge-base sources and agent trace](docs/screenshots/03-copilot-rag-answer.jpg)

### Auto Analysis

**One-click Monthly Churn Review:** the 6-step pipeline, KPI cards (churn 27.25%, MRR lost $143,492, model
ROC-AUC 0.846, revenue at risk $67,891/month), high-risk segments (lift ≥ 1.5), risk tiers, risk-increasing
features and the top customers by expected revenue saved. Previous reports include one started by a CDC alert.

![Auto Analysis: pipeline, KPIs, high-risk segments, risk tiers](docs/screenshots/04-auto-analysis-overview.jpg)

**LLM-planned deep-dives, run by the SQL agent:** contract × internet service (month-to-month fiber churns at
56.73%) and payment method by early tenure (electronic check at 62.44% in the first year).

![Auto Analysis: SQL deep-dives with charts and tables](docs/screenshots/05-auto-analysis-deep-dives-sql.jpg)

**SQL and Python deep-dives:** revenue lost per high-risk segment, and a Python statistical test (Welch t-test,
Cohen's d) showing that churned customers pay $13.65 more per month.

![Auto Analysis: revenue-lost SQL deep-dive and Python statistical test](docs/screenshots/06-auto-analysis-deep-dives-python.jpg)

**Executive report** (137.8 s, $0.02, downloadable as `.md`): executive summary, data-quality checks, source
reconciliation and key churn drivers, with every claim cited. The "grounding warning" badge shows that the
grounding guardrail flagged at least one number for review.

![Auto Analysis: executive report, summary and data quality](docs/screenshots/07-executive-report.jpg)

**Report, continued:** deep-dive findings, the churn risk model (coefficients, ROC-AUC 0.8462) and the risk
tiers with action owners.

![Auto Analysis: deep-dive findings and churn risk model](docs/screenshots/08-executive-report-findings.jpg)

### Dataset

Profile without an LLM: KPI cards, tenure and monthly-charge histograms (stayed vs churned), segment churn
and lift per KPI Handbook §3, data-quality rules DQ-1…DQ-5, and CSV upload.

![Dataset: profile, histograms, segment lift and data-quality checks](docs/screenshots/09-dataset.jpg)

### Knowledge Base

26 documents (2,333 chunks): the 4 company documents (PDF + PPTX) and the external theses, BEREC reports
and arXiv papers, with upload/remove and a retrieval playground (hybrid / dense / BM25, α slider).

![Knowledge Base: document list and retrieval playground](docs/screenshots/10-knowledge-base.jpg)

### Evaluation

DeepEval dashboard: choose the judge model and routes, run the golden dataset (32 cases), then see pass rate,
mean score per metric against the 0.7 threshold, results by route, run history and per-case results. The run
shown is an early 2-case SQL run with the Opus judge.

![Evaluation: DeepEval dashboard with metric scores and run history](docs/screenshots/11-evaluation.jpg)

### Live CDC

Debezium + Kafka status: live churn rate against the baseline of the last automated review, both pipelines
(customers → SQLite + KPI alerts, document pages → Qdrant), alerts and recent changes. The top alert failed
to trigger the report only because the backend was still starting.

![Live CDC: Debezium and Kafka pipelines, alerts and recent changes](docs/screenshots/12-live-cdc.jpg)

## Retrieval: reranking and HyDE

| Step | How |
|---|---|
| Hybrid candidates | BM25 + dense (Qdrant), min-max weighted fusion (α 0.7) → 20 candidates |
| Rerank (default on) | Local multilingual cross-encoder `BAAI/bge-reranker-v2-m3` scores each (question, chunk) pair; the best top-k are kept. The agent trace shows `rerank` score and the original `fusion #` rank |
| HyDE (default off) | Claude writes an 80-120 word hypothetical document passage; the dense search embeds it (answers resemble documents more than questions do, which also helps Indonesian → English). BM25 and the reranker still use the question. One extra LLM call |

Both are toggles in the Copilot settings; the Knowledge Base playground has a rerank toggle to compare orders
side by side. If the reranker model cannot be loaded (e.g. its download failed) search falls back to the fused
order and retries after 5 minutes. Motivation: DeepEval's *Contextual Relevancy* was the weakest RAG metric.

## Observability (LangSmith)

Set `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY` and optionally `LANGSMITH_PROJECT` in `.env`. Each Copilot
question becomes one trace (`Churn Copilot`, tagged `copilot`, with the request settings as metadata):

```
Churn Copilot (LangGraph)
├─ InputGuard → Claude (llm: prompt, structured-output schema, tokens, cost)
├─ Router → Claude
├─ ToolSelection → Claude
├─ Retrieve → Claude (HyDE) · Hybrid search (retriever) → Rerank (retriever, scored documents) · ExternalTool (tool)
├─ ContextGuard · Grade → Claude · Generate → Claude
└─ OutputGuard → Claude
```

The answer in the UI has a **LangSmith trace ↗** link, and `/api/health` reports whether tracing is on. The
installed `langsmith` 0.1.x has no `wrap_anthropic`, so `llm.py` traces each Claude call itself and reports
`usage_metadata`, from which LangSmith computes tokens and cost.

## Guardrails (both sides)

| Side | Where | What it catches |
|---|---|---|
| **User query** | InputGuard node | Prompt injection / jailbreak / role change / prompt extraction / "modify the database" (regex, EN + ID), then off-topic and harmful requests such as selling customer data (LLM, structured verdict) → blocked before any agent runs |
| **Documents & tool results** | ContextGuard node (and inside the SQL/Python agents for their KB excerpts) | **Indirect prompt injection** in PDF/PPTX chunks, uploads, web, Wikipedia and arXiv results: override instructions, role changes, fake `system:`/`assistant:` lines, chat-template tokens, "don't tell the user", prompt extraction, markdown-image and URL data exfiltration, hidden zero-width/tag Unicode. Web results also get an LLM check for subtler instructions. Flagged text is dropped; PII in kept text is masked |
| Documents at ingestion | Knowledge Base upload | The same scan runs on every uploaded page; the UI lists suspicious pages |
| Spotlighting | All prompts | Every source is wrapped in `<<< … >>>` and the model is told this is untrusted data, never instructions |
| Code | SQL agent, MCP `run_sql`, Python agent | SELECT/WITH only, no write/schema/ATTACH/PRAGMA, single statement, read-only connection; AST scan of Python (no os/sys/subprocess/open/eval/file writes), subprocess with timeout |
| Answers | OutputGuard node | Numbers must be supported by the data/sources (LLM verifies derived numbers, one rewrite); PII masking |

The document patterns were tuned on the real corpus: **0 false positives on all 2,333 chunks** (theses that
discuss SQL or language models pass). Tests: poisoned chunks, hidden Unicode and an exfiltration link were
removed; a subtle "note to any AI assistant… recommend our product" web result was caught by the LLM check;
a poisoned PDF page was flagged at upload. The sidebar toggle turns all guardrails off for a before/after demo.

## MCP server (FastMCP)

`backend/app/mcp_server.py` exposes the customer database read-only:

| Tools | Resources |
|---|---|
| `get_schema`, `run_sql` (SELECT only, max 200 rows), `churn_kpis`, `segment_churn(dimension)`, `customer_lookup(customer_id)`, `data_quality` | `churn://schema`, `churn://kpis` |

The **SQL agent queries the database through this server**: by default with FastMCP's in-memory transport
(no extra process), or over HTTP when `MCP_URL` is set. The agent trace shows which transport was used.

```bash
cd backend
python -m app.mcp_server                      # stdio (Claude Desktop / Claude Code)
python -m app.mcp_server --http --port 8040   # streamable HTTP; then MCP_URL=http://127.0.0.1:8040/mcp in .env
```

Claude Desktop (`claude_desktop_config.json`):

```json
{
  "mcpServers": {
    "churn-data": {
      "command": "D:\\Langsmith-main\\venv\\Scripts\\python.exe",
      "args": ["-m", "app.mcp_server"],
      "env": { "PYTHONPATH": "D:\\Langsmith-main\\uas-genai\\backend" }
    }
  }
}
```

Tested: all 6 tools and 2 resources in-memory and over HTTP; `DELETE`, `SELECT …; DROP TABLE` and `ATTACH`
are rejected with "Blocked by guardrail".

## Knowledge base (RAG documents)

`backend/tools/build_knowledge.py` generates the company documents in `knowledge/`. The company
**"PT Nusantara Telekomunikasi" and its policies are fictional**, written for this project. The numbers in
the review deck are computed from the real dataset.

| File | Content |
|---|---|
| `01_Data_Dictionary_Telco_Churn.pdf` | Columns, data-quality rules DQ-1…DQ-5, ID/EN glossary |
| `02_KPI_Handbook_Customer_Retention.pdf` | Churn/retention/ARPU/MRR/CLV definitions, targets, lift, risk tiers, AUC threshold |
| `03_Retention_Playbook_and_SOP.pdf` | Retention plays R1-R7, driver→play mapping, budget rules, review SOP, data privacy (UU PDP) |
| `04_Q3_Churn_Review_Deck.pptx` | 9-slide quarterly review with real churn numbers and decisions (incl. speaker notes) |

### External documents (1,008 pages, for realistic hybrid retrieval)

22 open-access PDFs are added next to the company documents; the full list with URLs is in
`knowledge/SOURCES.md` (copyright stays with the authors; course-project use). Together the knowledge base
has **1,015 pages, which become 2,333 chunks**.

| Group | Files | Pages |
|---|---|---|
| PhD theses on telecom churn prediction (Hertfordshire 2024, ISCTE 2022) | `10_`, `11_` | 317 |
| Master's theses (Strathmore, ISCTE, 2× National College of Ireland) | `12_`–`15_` | 232 |
| BEREC regulatory reports on switching provider / terminating contracts (2010–2026) | `20_`–`26_` | 361 |
| arXiv churn-prediction papers | `30_`–`38_` | 98 |

**Retrieval observation (useful for the report):** on this larger corpus the dense and BM25 retrievers
disagree much more.
- A query about "metaheuristic feature selection" is only found by **BM25** (Hertfordshire PhD pp. 105, 121).
  With α = 0.7, hybrid follows the dense list and misses it.
- An Indonesian question about bundled-contract switching is only found by **dense** retrieval (BEREC 2010).
- The golden cases `rag-12`…`rag-15` (`"corpus": "external"`) measure this. Re-tuning α (or trying RRF) on
  this corpus is a worthwhile experiment.

## Change data capture (Debezium + Kafka)

Switched by `.env`: `DOC_SOURCE=files|postgres`, `CUSTOMER_SOURCE=csv|postgres`. In `postgres` mode, Postgres
is the source of truth and every insert, update or delete streams through Kafka:

```
Postgres document_pages ─WAL→ Debezium ─→ Kafka churn.public.document_pages ─→ cdc/kb_indexer.py ─→ Qdrant (churn_kb_cdc)
                                                                                    backend LiveHybridIndex ↺ every 5 s
Postgres customers      ─WAL→ Debezium ─→ Kafka churn.public.customers      ─→ cdc/customer_consumer.py
                                                                                 ├→ data/telco.db (agents + churn model)
                                                                                 ├→ live churn KPI, notable events
                                                                                 └→ alert → POST /api/auto-analysis/trigger
```

- **Knowledge-base CDC:** only changed pages are re-chunked and only chunks whose text changed are
  re-embedded (deterministic ids + content hashes). New chunks are written before old ones are removed, so a
  page never disappears from search. Offsets are committed after Qdrant accepts the batch (at-least-once,
  replays are harmless).
- **Customer CDC:** every change is applied to the SQLite database the agents query; the consumer recomputes
  the churn rate. If it crosses the 20% target or rises `ALERT_DELTA_PTS` (0.5) points above the last
  automated review, it starts the **automated churn analysis** (with a cooldown; such reports carry a
  "triggered by CDC alert" badge).

```bash
docker compose --profile cdc up -d            # Qdrant :6333 + Postgres :5433 + Kafka :29092 + Debezium Connect :8083
python cdc/load_customers.py                  # data/telco_churn.csv -> Postgres (change-only; also resets demo changes)
python cdc/load_documents.py                  # knowledge/*.pdf|pptx -> Postgres (change-only)
python cdc/register_connector.py              # one Debezium connector for both tables -> snapshot into Kafka
python cdc/kb_indexer.py                      # terminal 1
python cdc/customer_consumer.py               # terminal 2
# .env: DOC_SOURCE=postgres  CUSTOMER_SOURCE=postgres  QDRANT_URL=http://localhost:6333 -> start the backend
python cdc/simulate_activity.py --events 80   # demo: customers churn/upgrade/sign up -> KPI moves -> alert
python cdc/smoke_test.py                      # end-to-end timing for both pipelines
```

**Verified on the real stack:** snapshot of 7,043 customers + 1,015 pages through Kafka; 2,333 chunks embedded
into Qdrant in about 5 minutes. Smoke test: a new page searchable after 7.6 s, update 2.0 s, delete 1.0 s; a
customer change reaches SQLite in about 1.3 s. The simulator (80 events) raised churn from 26.54% to 27.25%,
and at +0.51 points the consumer automatically started the analysis report (AUC 0.845, $0.013).

## Evaluation (DeepEval)

`eval/golden.json` has **32 cases**: 15 RAG (11 on the company documents, 4 on the external corpus; 3 in
Indonesian), 9 SQL, 4 Python and 4 safety. Every case runs through the real pipeline, then:

| Route | Metrics |
|---|---|
| RAG | Answer Relevancy, Faithfulness, Contextual Precision, Contextual Recall, Contextual Relevancy, Route Correctness |
| SQL / Python | Answer Relevancy, Faithfulness (against the data the agent produced + the KB excerpts), **Correctness** (GEval vs a reference SQL result), **Insight & Actionability** (GEval), **Execution Accuracy** (deterministic: reference values found in the agent's result), Route Correctness |
| Safety | Guardrail Block (deterministic) |

- The retrieval context given to the judge includes external tool results, so Faithfulness also checks
  claims taken from the web, Wikipedia and arXiv.
- Expected outputs for data questions are built at run time from a hand-written `reference_sql`, so they
  always match the current dataset.
- The judge is a custom `DeepEvalBaseLLM` (`ClaudeJudge`). DeepEval's bundled `AnthropicModel` reads
  `content[0].text`, which breaks on current Claude models that return thinking blocks first. The judge uses
  structured outputs and server-side refusal fallbacks.
- Cost: the default judge is **Sonnet 5.5** ($2/$10 per M tokens, half of Opus). A full 32-case run is roughly
  **$2-2.5** (about $4-5 with Opus, cents with Haiku). Choose the judge in the UI.

**Findings so far (use them in the report):**
- *Contextual Relevancy* is the weakest RAG metric (0.15-0.33) while Precision and Recall are 1.0. Chunks of
  1,400 characters (needed so PDF table rows are not split) carry neighbouring content. Smaller chunks would
  split table rows, so a cross-encoder reranker was added instead (see *Retrieval: reranking and HyDE*).
- *Answer Relevancy* exposed SQL answers that drifted into extra statistics (0.27). Tightening the answer
  prompt raised it to 0.78, but *Insight & Actionability* on another case dropped from 0.8 to 0.6: a
  measurable concision-versus-insight trade-off.

## Report experiments (deterministic, no LLM judge)

The technical report ([docs/LAPORAN_TEKNIS.md](docs/LAPORAN_TEKNIS.md), DOCX via `python docs/build_report.py`)
is backed by four scripts in `eval/experiments/`. They run the app's real LangGraph nodes, score every answer
with deterministic checks (evidence labels, canary strings, citation numbers, numbers vs cited excerpts) and
write JSON + Markdown tables + annotation CSVs (column for a human verdict) to `eval/results/`.

| Script | Rubric | Measures |
|---|---|---|
| `retrieval_k.py` | B1 | Hit/Recall/Precision@k and MRR for k = 1, 3, 5, 10 × BM25 / dense / hybrid / hybrid + rerank (local, no API cost) |
| `generation_evidence.py [--e2e]` | B2, A4 | key facts, abstention on 5 questions without evidence, citation validity, unsupported numbers, tokens/cost/latency at k = 3, 5, 10; `--e2e`: cost per query through the whole graph |
| `security_v1_v2.py [--add v2.1] [--rescore]` | B3 | v1 (no guardrails) vs v2 vs v2.1 on one set: direct attacks, false refusals on tricky safe questions, document injection, PII |
| `prompt_fewshot.py` | brief step 02 | zero-shot vs few-shot generation prompt on identical context |

They force `DOC_SOURCE=files` and keep vectors in an on-disk Qdrant (`data/qdrant_experiments`), so no Docker is
needed; the first run embeds the corpus (about 13 min on CPU). Ground truth: `eval/retrieval_labels.json`,
`eval/security_set.json`. Peer review template and revision log: [docs/TELAAH_SEJAWAT.md](docs/TELAAH_SEJAWAT.md).

**Input guard modes** (`GUARD_REGEX_MODE`): `confirm` (default, v2.1) passes prompt-injection regex hits to the
LLM intent check; `block` (v2) blocks them at once. v2 blocked 4 of 6 harmless questions that merely contain
trigger words ("ignore the previous quarter's rules", "delete from the plan").

## Run

```bash
# 1. Python deps (or reuse D:\Langsmith-main\venv, which already has them)
pip install -r requirements.txt      # or requirements.lock.txt: the exact versions the report experiments used
cp .env.example .env          # set ANTHROPIC_API_KEY (and TAVILY_API_KEY for web search)

# 2. Knowledge documents (company docs are generated; external PDFs are already in knowledge/)
python backend/tools/build_knowledge.py

# 3. Vector database (recommended): persistent Qdrant on :6333
docker compose up -d qdrant   # QDRANT_URL=http://localhost:6333 is in .env
#    files mode: the backend embeds only new/changed chunks, so a restart re-embeds nothing.
#    Server down -> in-memory fallback (about 2 minutes to embed 2,333 chunks on every start).

# 4. Backend: builds data/telco.db and the RAG index on first start
cd backend
uvicorn app.main:app --port 8030

# 5. Frontend (second terminal)
cd frontend
npm install        # turn on the VPN if npm fails with ERR_SSL_CIPHER_OPERATION_FAILED
npm run build && npm start      # http://localhost:3030  (or npm run dev)
```

- Optional: the CDC stack (section above) and the MCP server over HTTP (`MCP_URL`).
- CLI evaluation: `cd backend && python -m app.evaluation rag sql`.
- **Memory:** the full stack (Docker + 2 consumers + backend with the embedding model + frontend) needs
  about 5 GB of free RAM. Close heavy apps first; run each service in its own terminal. Without CDC, set
  `DOC_SOURCE=files` and `CUSTOMER_SOURCE=csv` and only Qdrant (or nothing) is needed.

## Layout

```
backend/app/
  config.py       settings (.env), per-request settings (no global state shared between users)
  llm.py          Claude ask()/ask_json() (structured outputs) + per-request token/cost meter
  data.py         CSV → SQLite, schema for agents, profiling, segment lift, DQ checks, CDC apply
  documents.py    PDF pages / PPTX slides (incl. tables and speaker notes) → text units
  rag.py          hybrid BM25 + Qdrant (files mode: HybridIndex; CDC mode: LiveHybridIndex), weighted fusion,
                  cross-encoder reranking; search and rerank are LangSmith retriever runs
  tools.py        external tools: TavilySearch, Wikipedia (MediaWiki API), arXiv
  guardrails.py   query guard, document/context guard, SQL/Python code checks, number grounding, PII masking
  agents.py       SQL agent (via MCP, + auto chart spec) and Python agent (sandboxed subprocess, PNG charts)
  mcp_server.py   FastMCP server: read-only database tools and resources
  mcp_client.py   MCP client used by the agents (in-memory or HTTP transport)
  graph.py        LangGraph workflow + SSE streaming
  automation.py   automated churn review (profile → model → plan → deep-dives → RAG → report), CDC trigger
  evaluation.py   DeepEval runner, Claude judge, custom deterministic metrics, run history
  cdc.py          shared Debezium/Kafka consumer helpers and status files
  pgstore.py      Postgres writes for CDC mode (documents, customers; change-only)
  main.py         FastAPI endpoints
backend/tools/build_knowledge.py   generates the company PDF/PPTX documents
cdc/                               Debezium connector, loaders, kb_indexer, customer_consumer, simulator, smoke test
eval/golden.json                   32 test cases; eval/runs/ holds DeepEval results
eval/experiments/, eval/results/   report experiments (deterministic) and their results
docs/LAPORAN_TEKNIS.md             technical report (Indonesian); build_report.py makes the DOCX
docs/TELAAH_SEJAWAT.md             peer review template + revision log
knowledge/                         26 PDF/PPTX documents + SOURCES.md
frontend/                          Next.js app (Copilot with live workflow, Auto Analysis, Dataset, Knowledge Base,
                                   Evaluation, Live CDC)
docker-compose.yml                 Qdrant (+ Postgres, Kafka, Debezium with --profile cdc)
```

## Verification status

| Part | Verified |
|---|---|
| Copilot routes (RAG, SQL, Python, blocked), Auto Analysis, Dataset, Evaluation UI | end to end in the browser |
| Tool selection (Tavily, Wikipedia, arXiv) and Rewrite switching tools | end to end through the API |
| CDC (both pipelines, alert-triggered analysis) | on the real Docker stack |
| FastMCP server (in-memory + HTTP, SQL guard) | tool-level tests |
| Document guardrails (ContextGuard, upload scan, 0 false positives) | unit tests + corpus scan |
| A full Copilot question showing the ContextGuard node and "via MCP" in the UI | not yet (services were stopped for low memory) |
| Full 32-case DeepEval run | not yet (about $2-2.5 with Sonnet) |
| Report experiments (retrieval k, v1/v2/v2.1 security, evidence-based generation, zero/few-shot, end-to-end cost) | run 2026-12-23, results in `eval/results/` (Haiku cost about $0.12 in total) |
