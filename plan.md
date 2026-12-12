# Plan: building the campaign-allocation agent, phase by phase

This file turns [analysis.md](analysis.md) into an execution plan. It covers every module, from the repo foundation to the final upload. Each phase lists its goal, the files it creates, the tasks in order, the edge cases it must handle, the tests, and the exit criteria that let the next phase start.

- Written: 2026-12-13. Inputs: [analysis.md](analysis.md), [problem_statement.md](problem_statement.md), [SUBMISSION.md](SUBMISSION.md), [AGENTS.md](AGENTS.md), [dataset/output_json.md](dataset/output_json.md).
- Readers: the developer (you) and any coding agent that continues the work in a later session.
- Status of the analysis: many numbers in analysis.md were measured. Some rules were inferred from samples. Phase 3 re-measures every claim with scripts and labels each one **measured**, **derived** or **interpretation**. Until then, treat the inferred rules as hypotheses.

---

## Contents

1. [Guiding decisions](#1-guiding-decisions)
2. [Target architecture](#2-target-architecture)
3. [Repository layout](#3-repository-layout)
4. [Phase overview and order](#4-phase-overview-and-order)
5. [Phase 0: Foundation and repo hygiene](#phase-0-foundation-and-repo-hygiene)
6. [Phase 1: Data layer](#phase-1-data-layer)
7. [Phase 2: Core deterministic engine](#phase-2-core-deterministic-engine)
8. [Phase 3: Analysis verification scripts](#phase-3-analysis-verification-scripts)
9. [Phase 4: Component framework (n8n-style nodes)](#phase-4-component-framework-n8n-style-nodes)
10. [Phase 5: FastAPI async server](#phase-5-fastapi-async-server)
11. [Phase 6: AI brain (Groq first)](#phase-6-ai-brain-groq-first)
12. [Phase 7: Decision layer, A/B tests and creatives](#phase-7-decision-layer-ab-tests-and-creatives)
13. [Phase 8: Integration and the full scored run](#phase-8-integration-and-the-full-scored-run)
14. [Phase 9: Evaluation](#phase-9-evaluation)
15. [Phase 10: Frontend](#phase-10-frontend)
16. [Phase 11: Docker and deployment](#phase-11-docker-and-deployment)
17. [Phase 12: Submission](#phase-12-submission)
18. [Cross-cutting rules](#18-cross-cutting-rules)
19. [Risk register](#19-risk-register)
20. [Decisions still open](#20-decisions-still-open)
21. [Progress checklist](#21-progress-checklist)

---

## 1. Guiding decisions

| # | Decision | Reason |
| --- | --- | --- |
| G1 | **Hybrid engine.** Code computes every number. The LLM reads questions, interprets unknown notes, looks at creatives and writes prose. | analysis.md §1 and §13: a pure LLM makes cutoff and math errors, and pure regex cannot read the questions. |
| G2 | **Deterministic first.** The pipeline must produce a valid plan with **no LLM at all** (regex reader + template prose). The LLM improves the plan; it is never required for a valid row. | Free-tier rate limits, outages and cost. A valid `output.csv` exists from Phase 5 onward. |
| G3 | **Component architecture like n8n.** Each step is a node with typed inputs and outputs. A graph wires the nodes. A runner executes the graph per case and records a trace. | Your design. It also gives the per-case traces that the submission needs. |
| G4 | **Decision hierarchy.** Facts (deterministic nodes) feed policies (decision layer), and the AI brain sits on top as reader, writer and reviewer. The brain can ask for a re-solve with changed constraints. It can never write numbers into the output. | Keeps the arithmetic correct while still using the LLM's reading skill. |
| G5 | **Groq is the primary LLM provider** (groq.com, the inference host for gpt-oss and other open models; not xAI's Grok). Gemini is an optional fallback. A fake provider serves tests. | Your choice. The `groq` SDK 1.1.2 is already installed. |
| G6 | **FastAPI, async, one process.** One uvicorn worker, in-memory dataset, background run tasks. | Render single-server target. The dataset is small (about 11k rows plus 26 MB of media). |
| G7 | **`output.csv` is produced through the API.** `code/main.py` drives the app over HTTP (in-process by default, or a remote base URL). | [AGENTS.md](AGENTS.md): "Generate output.csv … by running the solution through its API." |
| G8 | **Never edit `output.csv` by hand.** Fix the code and rerun. | [SUBMISSION.md](SUBMISSION.md#output-csv). |
| G9 | **Simple UI.** Static HTML, CSS and vanilla JS served by FastAPI. No build step. | Your choice. One deployable server. |
| G10 | **Render, not Vercel,** for hosting. | Vercel runs serverless functions with short time limits and no long background tasks. A 500-case run needs a long-lived process. Vercel stays a fallback for a read-only demo. |

---

## 2. Target architecture

### 2.1 Layers

```text
┌──────────────────────────────────────────────────────────────────────┐
│  Web UI (static HTML/JS)        CLI: code/main.py   evaluation/main.py│
└───────────────┬──────────────────────────┬───────────────────────────┘
                │ HTTP (JSON, SSE, CSV)     │ HTTP (in-process or remote)
┌───────────────▼──────────────────────────▼───────────────────────────┐
│  FastAPI server  (routes, auth, run manager, SSE, errors, middleware) │
└───────────────┬──────────────────────────────────────────────────────┘
                │
┌───────────────▼──────────────────────────────────────────────────────┐
│  Workflow engine (Node, Graph, Runner, Registry, Trace)               │
│   ├─ Tier 1  Fact nodes        retrieve, cutoff, snapshots, limits,   │
│   │                            metrics, A/B arms, video segments      │
│   ├─ Tier 2  Decision nodes    family router, constraint merge,       │
│   │                            policy, solver, test cost, creative    │
│   ├─ Tier 3  AI brain nodes    reader, note interpreter, vision,      │
│   │                            writer, reviewer (bounded loop)        │
│   └─ Guard   Validator node    hard invariants, repair, fallback      │
└───────────────┬──────────────────────────────────────────────────────┘
                │
┌───────────────▼──────────────┐   ┌───────────────────────────────────┐
│ Data layer (read-only,        │   │ AI provider layer (Groq, Gemini,  │
│ in-memory indexes of 9 SQLite │   │ Fake), cache, rate limiter,       │
│ tables, CSVs, briefs, media)  │   │ usage meter                       │
└───────────────────────────────┘   └───────────────────────────────────┘
```

### 2.2 Per-case workflow (the default graph)

```text
load_request ─► retrieve_scopes ─► retrieve_deliveries ─┬─► outcome_snapshots ─┐
      │                                                  ├─► secondary_snapshots├─► metrics_table ─┐
      │                                                  ├─► ad_limits ─────────┘                  │
      │                                                  ├─► ab_tests ─► ab_arms                   │
      │                                                  └─► video_segments                        │
      ├─► load_brief                                                                               │
      ├─► regex_reader ─┐                                                                          │
      └─► llm_reader ───┴─► constraint_merge ─► family_router ─────────────────────────────────────┤
                                                                                                   ▼
                                     policy (per family) ─► solver ─► test_cost ─► comparisons ─► creative
                                                                                                   │
                                     writer (LLM or template) ◄────────────────────────────────────┘
                                          │
                                     reviewer (LLM, optional) ──(re-solve request, max 1 loop)──► policy
                                          │
                                     validator ─► assemble_row ─► trace_flush
```

Independent branches run concurrently (`asyncio.TaskGroup`). The reviewer loop runs at most once per case.

### 2.3 Data contracts between nodes (pydantic models)

| Model | Produced by | Key fields |
| --- | --- | --- |
| `Request` | load_request | case_id, campaign_id, question, as_of, deadline, budget (Decimal), objective, success_event, values, secondary metric, operator, limit |
| `Brief` | load_brief | campaign_id, title, success rules, attribution windows, conventions (e.g. "leave the ratio blank") |
| `ScopeView` | retrieve_scopes | scope rows, eligible flag, cap (Decimal or None), normalized attributes |
| `DeliveryView` | retrieve_deliveries | delivery rows for case scopes + any delivery named in the question |
| `Snapshot` | outcome/secondary_snapshots | value or None, status, report_id, reported_on, settles_on, note_class, rejected snapshots with reasons |
| `LimitView` | ad_limits | current limit per (scope, ad), plus rejected limits with reasons (future, superseded, provisional, not approved) |
| `MetricRow` | metrics_table | ad, scope, eligible, spend, outcomes, primary{…}, secondary{…}, flags (peer, stale, ineligible, distractor) |
| `ConstraintSheet` | constraint_merge | see §Phase 6.4; every field carries a `quote` from the question |
| `Family` | family_router | family id F1–F23, confidence, matched phrase |
| `Decision` | policy + solver | allocations, unallocated, candidate ranking, per-candidate reason codes, decision log |
| `ComparisonBlock` | comparisons | analyzed and proposed comparisons, test cost fields |
| `CreativeBlock` | creative | recommendations with element, change, reference, source_id |
| `Narrative` | writer | rationale, A/B finding text, decision rule text, evidence detail texts |
| `PlanRow` | assemble_row | the 8 output columns, already serialized |
| `NodeRun` | runner | node name, version, start, end, ms, status, input hash, output digest, tokens, error |

---

## 3. Repository layout

Everything that ships lives in `code/`. The dataset stays in `dataset/` and is never copied into `code/`.

```text
code/
├── main.py                      # one command: runs the scored set through the API, writes ../output.csv
├── README.md                    # setup, run command, comparisons, evaluator, costs, nondeterminism
├── requirements.txt             # pinned runtime deps
├── requirements-dev.txt         # pytest, pytest-asyncio, ruff
├── .env.example                 # names only, no values
├── Dockerfile                   # built with the repo root as context
├── render.yaml                  # Render blueprint
├── app/
│   ├── config.py                # pydantic-settings: paths, provider, models, limits, tokens
│   ├── logging_setup.py         # structured JSON logs, secret masking, UTF-8
│   ├── data/
│   │   ├── loaders.py           # sqlite (read-only URI), CSV, briefs, media index
│   │   ├── models.py            # row models for all tables
│   │   ├── normalize.py         # dates, age bands, CTA casing, media paths, NULLs
│   │   └── repository.py        # in-memory indexes and lookup API
│   ├── core/                    # pure functions, no I/O, no LLM
│   │   ├── money.py             # Decimal and Fraction helpers, rounding, formatting
│   │   ├── cutoff.py
│   │   ├── notes.py             # measurement_definition and ad_limits.reason classifiers
│   │   ├── snapshots.py
│   │   ├── limits.py
│   │   ├── metrics.py
│   │   ├── gates.py
│   │   ├── solver.py            # greedy fill, blocks, bundles, shared caps
│   │   ├── ab.py                # arm metrics, pooling, isolation check
│   │   ├── video.py             # segment drop-off and CTA per 100
│   │   └── testcost.py          # proposed-test cost and timing
│   ├── engine/                  # workflow framework
│   │   ├── node.py  graph.py  runner.py  registry.py  context.py  trace.py
│   ├── nodes/                   # concrete nodes, one file per group
│   │   ├── retrieve.py  facts.py  reader.py  router.py  policy.py  solve.py
│   │   ├── comparisons.py  creative.py  writer.py  reviewer.py  validate.py  assemble.py
│   ├── workflows/
│   │   └── default.py           # the default per-case graph (also exportable as JSON)
│   ├── decision/
│   │   ├── families.py          # F1–F23 regex signatures
│   │   └── policies/            # one policy module per family group
│   ├── ai/
│   │   ├── providers/  base.py  groq_provider.py  gemini_provider.py  fake_provider.py
│   │   ├── llm.py               # model routing, fallback chain, retries
│   │   ├── cache.py             # disk cache keyed by hash(prompt, inputs, model, params)
│   │   ├── ratelimit.py         # token bucket per model (RPM and TPM)
│   │   ├── usage.py             # per-call usage ledger (JSONL)
│   │   ├── jsonfix.py           # strict parse, then repair, then retry
│   │   └── prompts/             # reader.md, notes.md, vision.md, writer.md, reviewer.md, judge.md
│   ├── creative/
│   │   ├── frames.py            # keyframes from mp4 (OpenCV headless)
│   │   └── library.py           # per-asset captions cache (built once, reused by 500 cases)
│   ├── output/
│   │   ├── contract.py          # header, JSON shape checks
│   │   └── csv_writer.py        # UTF-8, LF, compact JSON
│   ├── runs/
│   │   └── manager.py           # batch runs, checkpoints, progress, cancel
│   └── server/
│       ├── api.py               # create_app(), lifespan
│       ├── deps.py  errors.py  middleware.py  security.py  schemas.py
│       └── routes/  health.py  cases.py  plans.py  runs.py  workflow.py  evaluation.py  media.py
├── web/                         # index.html, app.js, styles.css
├── evaluation/
│   ├── main.py                  # runs the evaluator over a run, writes the two reports
│   ├── checks/  contract.py  evidence.py  reasoning.py  decision.py
│   ├── reference.py             # independent rules-only solver for diffing
│   ├── judge.py                 # optional LLM judge for qualitative checks
│   ├── samples.py               # regression against the 37 worked plans
│   ├── evaluation.md            # generated: one verdict per scored case
│   └── usage_report.md          # generated: tokens and cost of the run that made output.csv
├── audit/                       # Phase 3 scripts that verify analysis.md claims
│   ├── claims.yaml  verify.py  report.md
├── traces/                      # generated: one JSONL per scored case (ships in code.zip)
└── tests/                       # unit, property, sample-regression and API tests
```

Generated and local-only paths (`.cache/`, `runs/`, `.env`, `submission-stage/`) go in `.gitignore`.

---

## 4. Phase overview and order

| Phase | Name | Depends on | Main output | LLM needed |
| --- | --- | --- | --- | --- |
| 0 | Foundation and repo hygiene | none | skeleton, config, .gitignore, deps | no |
| 1 | Data layer | 0 | in-memory repository with indexes | no |
| 2 | Core deterministic engine | 1 | metrics, limits, solver; 37 sample allocations match | no |
| 3 | Analysis verification scripts | 1, 2 | `audit/report.md` with every analysis claim labelled | no |
| 4 | Component framework | 2 | Node, Graph, Runner, traces; deterministic graph runs | no |
| 5 | FastAPI async server | 4 | API, run manager, SSE; **MVP output.csv through the API** | no |
| 6 | AI brain (Groq) | 5 | providers, reader, notes, vision, writer, reviewer, usage ledger | yes |
| 7 | Decision layer, A/B, creatives | 6 | family policies F1–F23, comparisons, test costs, creative recs | partly |
| 8 | Integration and full run | 7 | full graph, `python code/main.py`, 500-row output.csv, traces | yes |
| 9 | Evaluation | 8 | evaluator, accuracy loop, evaluation.md, usage_report.md | optional judge |
| 10 | Frontend | 5 (API), 8 (data) | static UI | no |
| 11 | Docker and Render | 10 | image, render.yaml, live URL | no |
| 12 | Submission | 9, 11 | code.zip, output.csv, chat_transcript.zip | no |

**Milestones**

- **M1 "math is right"** (end of Phase 2): 37/37 sample allocations and unallocated amounts match exactly.
- **M2 "basic feature"** (end of Phase 5): `python code/main.py` writes a contract-valid 500-row `output.csv` through the API, with no LLM.
- **M3 "agent"** (end of Phase 8): the full graph with the AI brain runs all 500 cases and writes traces and the usage ledger.
- **M4 "measured"** (end of Phase 9): evaluator verdicts for 500 cases meet the targets in Phase 9.5.
- **M5 "shipped"** (end of Phase 12): live URL plus the three upload files.

---

## Phase 0: Foundation and repo hygiene

**Goal.** A clean skeleton that every later phase builds on, with secrets and generated files kept out of git.

### 0.1 Tasks

1. **`.gitignore` at the repo root.** Cover `.env`, `.env.*` (except `.env.example`), `*.key`, `*.pem`, `credentials*.json`, `__pycache__/`, `.venv/`, `.pytest_cache/`, `.ruff_cache/`, `code/.cache/`, `code/runs/`, `submission-stage/`, `agent-trace/`, `*.zip`, `output.csv` (root), `log.txt`.
2. **Untrack `log.txt`.** It is committed today (`git ls-files` lists it), but [AGENTS.md](AGENTS.md#submission) says to keep the log out of version control. Run `git rm --cached log.txt`. The file stays on disk. Do this only with your approval, at the next commit.
3. **Create the folder tree** from §3, with empty `__init__.py` files.
4. **Dependencies.** `requirements.txt` (pinned): `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `httpx`, `asgi-lifespan`, `groq`, `google-genai` (optional fallback), `opencv-python-headless`, `pillow`, `python-dotenv`, `sse-starlette`. `requirements-dev.txt`: `pytest`, `pytest-asyncio`, `ruff`. Do not add pandas to runtime unless a module needs it; the stdlib `sqlite3` and `csv` are enough.
5. **Config (`app/config.py`).** pydantic-settings with these keys (env var names in caps):

   | Key | Default | Purpose |
   | --- | --- | --- |
   | `DATASET_DIR` | `../dataset` relative to `code/` | dataset root |
   | `OUTPUT_PATH` | repo-root `output.csv` | CSV target |
   | `LLM_MODE` | `off` until Phase 6, then `auto` | `off`, `auto`, `required` |
   | `LLM_PROVIDER` | `groq` | `groq`, `gemini`, `fake` |
   | `GROQ_API_KEY`, `GEMINI_API_KEY` | unset | secrets, read only from env |
   | `MODEL_READER`, `MODEL_WRITER`, `MODEL_VISION`, `MODEL_JUDGE` | set in Phase 6 | model routing |
   | `LLM_CONCURRENCY` | 4 | global semaphore |
   | `CASE_CONCURRENCY` | 8 | cases in flight per run |
   | `CASE_TIMEOUT_S` | 120 | per-case timeout |
   | `NULL_SCOPE_CAP_POLICY` | `uncapped` | see [§20](#20-decisions-still-open) |
   | `ADMIN_TOKEN` | unset | protects batch and LLM endpoints when deployed |
   | `CORS_ORIGINS` | empty | allowed origins |
   | `CACHE_DIR`, `RUNS_DIR`, `TRACES_DIR` | under `code/` | storage paths |

6. **Logging (`app/logging_setup.py`).** JSON lines with `request_id`, `case_id`, `node`. A filter masks anything that looks like a key (`gsk_…`, `AIza…`, `Bearer …`). Force UTF-8 on stdout and stderr at startup (`sys.stdout.reconfigure(encoding="utf-8")`) because the Windows console uses cp1252 (analysis D19).
7. **Tooling.** `ruff` config in `pyproject.toml` (lint only). `pytest.ini` with `asyncio_mode = auto`.
8. **`.env.example`** with every key name and empty values.

### 0.2 Exit criteria

- `python -c "import app.config"` works from `code/`.
- `git status` shows no `.env`, cache or run files after a test run.
- `pytest` runs (zero tests is fine).

---

## Phase 1: Data layer

**Goal.** Load every input once, normalize it, and expose fast lookups. No business rules here.

### 1.1 Loading (`app/data/loaders.py`)

| Source | How | Notes |
| --- | --- | --- |
| 9 SQLite files | `sqlite3.connect("file:<path>?mode=ro&immutable=1", uri=True)`; read each table fully; close | Read-only, so no lock or write risk. About 11k rows in total, so memory is trivial. |
| `marketing_requests.csv`, `sample_marketing_requests.csv` | `csv.DictReader`, `encoding="utf-8"`, `newline=""` | Keep a `split` tag: `scored` or `sample`. |
| `sample_output.csv` | same | Parse every `_json` cell with `json.loads`. Used for regression only, never for scored answers. |
| `campaign_briefs/*.md` | read text; parse the `Campaign ID` line to map campaign_id to file | File names are brand slugs (analysis §5.3). |
| `media/` | walk the tree; index by relative path; record size and type | Never read media bytes at startup. |

Fail fast at startup: if a file or table is missing, or a column is missing, raise a clear error that names it.

### 1.2 Normalization (`app/data/normalize.py`)

| Field | Rule | Analysis ref |
| --- | --- | --- |
| Dates | parse to `datetime.date`; reject bad formats loudly | §5 |
| Money and counts | `Decimal(str(x))` for money, `int` for counts; keep `None` as `None` | D3, D4, D21 |
| `budget_usd`, `secondary_limit_pct` | accept `180` and `180.0` | §5.2 |
| `age_band` | replace en-dash with hyphen in a normalized copy; keep the raw value for display | D17 |
| `cta` | keep raw; add `cta_norm = casefold(strip)`; `None` means no CTA label | D17 |
| `media_path` | split on `\n`, strip, drop empties; empty list means text-only | D18 |
| `ad_copy` | keep raw text, including emoji and non-Latin scripts; add `first_line` | §5.5 |
| `language` | keep `None`; never guess | D17 |

### 1.3 Repository (`app/data/repository.py`)

An immutable object built once in the FastAPI lifespan and shared by all requests. Indexes:

- `requests[case_id]`, `scopes_by_case[case_id]`, `scope[scope_id]`
- `deliveries_by_scope[scope_id]`, `delivery[delivery_id]`, `deliveries_by_ad[ad_id]`
- `outcomes_by_delivery[delivery_id]`, `secondaries_by_delivery[delivery_id]`
- `limits_by_scope_ad[(scope_id, ad_id)]`
- `ab_by_comparison[comparison_id]`, `ab_by_delivery[delivery_id]`
- `segments_by_delivery[delivery_id]`
- `ad[ad_id]`, `ads_by_campaign[campaign_id]`, `brief[campaign_id]`
- `all_ids`: one set of every citable ID (`case_*`, `scope_*`, `delivery_*`, `outcome-report_*`, `secondary-report_*`, `ad-limit_*`, `ab-test_*`, `video-segment_*`, `ad_*`), used by the validator and the evaluator.

All lists are sorted by date, then ID, so output order is stable.

### 1.4 Edge cases

- Peer scopes have `case_id = NULL` and `eligible = NULL`. Index them under a `peer` key, never under a case.
- A delivery named in the question may sit on a peer or ineligible scope. The lookup must find it by ID, not only through case scopes.
- Duplicate (scope, ad, date) deliveries exist (D13). Keep both rows; Phase 2 decides on pooling.
- Twin cases share identical evidence (`delivery_2469` and `delivery_2473`). Never merge across cases.

### 1.5 Tests

- Row counts match analysis §5 (1239 scopes, 221 ads, 2155 deliveries, 4571 outcome rows, 2193 secondary rows, 792 limits, 210 A/B rows, 594 segments).
- Every foreign key resolves.
- Normalization round-trips: `"25–44"` normalizes to `"25-44"`, `"180.0"` parses to `Decimal("180")`, a multi-line media path splits into a list.

### 1.6 Exit criteria

The repository loads in under 2 seconds, and all Phase 1 tests pass.

---

## Phase 2: Core deterministic engine

**Goal.** Pure functions that turn evidence into numbers and an allocation. No I/O and no LLM. This phase reaches **M1**.

### 2.1 `core/money.py`

- Money is `Decimal`. Rates are compared as `fractions.Fraction` (exact), so `82/1025` vs `8%` is exact (D20).
- `round_money(x)`: round half up to cents. `render_number(x)`: output an int when whole (`55`, not `55.0`), else 2 decimals. Check the sample style in Phase 2.9 (the samples show `6.0` for metric values and `55` for allocations).
- `floor_units(numerator, denominator, multiplier)`: multiply first, then floor, in Fraction space (D21: 135 × 220 ÷ 1024.2 = 28.998 floors to 28).

### 2.2 `core/cutoff.py`

- `visible(rows, as_of)`: keep rows with `reported_on <= as_of` (inclusive).
- Return the dropped rows too, tagged `post_cutoff`, so the trace and the evaluator can show the trap was seen (D1).

### 2.3 `core/notes.py` (rule-based classifiers)

Text notes are templated, so rules can cover them. The LLM is a fallback only for text the rules do not know.

`classify_measurement(text) -> NoteClass`:

| NoteClass | Trigger phrase (case-insensitive) | Use |
| --- | --- | --- |
| `PENDING_REVIEW` | "review still open" | not final |
| `FINAL` | "final unique qualifying outcomes" | authoritative |
| `SIGNED_REPLACEMENT` | "signed review replacing" | authoritative, replaces the earlier count |
| `PILOT_FINAL` | "final attributed outcome for the randomized placement pilot" | authoritative for A/B |
| `DASHBOARD_PLACEHOLDER` | "dashboard placeholder" | never use |
| `PARTIAL_WINDOW` | "final day is incomplete" | status `partial_window` |
| `PLANNING_DECK` | "planning deck" | never use as truth; explain |
| `ENGAGEMENT_ONLY` | "paid outbound clicks", "all counted interactions" | not an outcome |
| `PEER_DEFINITION` | "peer campaign outcome" | comparability check |
| `UNKNOWN` | none matched | send to the LLM note interpreter (Phase 6) |

`classify_limit_reason(text) -> LimitClass` with parsed parameters:

| LimitClass | Trigger | Parsed data |
| --- | --- | --- |
| `PROVISIONAL` | "earlier provisional" | none |
| `SIGNED_CURRENT` | "current signed" | none |
| `NEXT_WINDOW` | "next allocation window" | none |
| `NOT_APPROVED` | "not approved" | none |
| `INDIVISIBLE_BLOCK` | "indivisible booking", "no partial placement" | block price |
| `FINANCE_TERMS` | "contribution is $X per" | contribution per outcome, incentive |
| `CREATIVE_RULE` | "the creative names", "requires the" | the required or forbidden cue text |
| `UNKNOWN` | none matched | LLM fallback |

Phase 3 lists every distinct note text and proves that the rules classify 100% of them. The target is **zero `UNKNOWN`** on the shipped dataset; the LLM fallback is insurance for hidden data.

### 2.4 `core/snapshots.py`

`select_outcome(rows, event, as_of) -> Snapshot`:

1. Keep rows for this delivery whose `event == success_event` exactly.
2. Drop distractor classes (`DASHBOARD_PLACEHOLDER`, `PLANNING_DECK`, `ENGAGEMENT_ONLY`).
3. Apply the cutoff.
4. Order by `reported_on`. On a tie, authority wins: `SIGNED_REPLACEMENT` > `FINAL` / `PILOT_FINAL` > unlabeled > `PENDING_REVIEW`.
5. Take the last row. `count is None` gives status `pending` (value `null`). `count == 0` stays numeric `0` and is `confirmed`.
6. `PARTIAL_WINDOW` gives status `partial_window`.
7. Return the chosen row plus every rejected row with a reason code.

`select_secondary(rows, metric, as_of) -> Snapshot`: the same steps keyed on `metric == secondary_metric`. `numerator is None` means pending. Keep numerator and denominator as reported (D14). Flag `window_days` that differ from the brief's window as a possible partial window (confirm the rule in Phase 3).

### 2.5 `core/limits.py`

`current_limit(rows, as_of) -> LimitView` for one (scope, ad):

1. Drop rows with `reported_on > as_of` or `effective_on > as_of` (D6). Keep them as `future` so the plan can say what changes later.
2. Drop `PROVISIONAL`, `NOT_APPROVED` and anything a later `SIGNED_CURRENT` supersedes (D7).
3. Take the latest remaining row by `effective_on`, then `reported_on`.
4. `max_spend_usd == 0` is a hard stop (fund nothing).
5. No row at all means no ad-level limit (the scope cap and budget still bind).
6. Return block, finance and creative parameters parsed in 2.3.

`effective_cap(scope_cap, ad_limit, shared_caps, budget_left)`: the minimum of all that apply (D8). `None` for the scope cap follows `NULL_SCOPE_CAP_POLICY` (D9).

### 2.6 `core/metrics.py`

`build_metric_rows(request, scopes, deliveries, snapshots, limits) -> list[MetricRow]`, one row per (ad, scope) with delivery data:

- **Pooling.** Sum spend and outcomes across that pair's deliveries. If any part is pending, the pooled primary is `pending`. Phase 3 must measure how often a pair has more than one delivery in a case, and whether the samples pool them.
- **Primary.**
  - `cost_per_outcome = spend / outcomes`. With 0 outcomes: `value: null`, `status: unavailable`, and keep `spend_usd` and `qualifying_outcomes: 0` (brief convention, analysis §5.3).
  - `max_confirmed_outcomes = outcomes` (or a projection for blocks, status `projected`).
  - `net_value = outcomes × (value − incentive) − spend`, with value from the column, the question or a `FINANCE_TERMS` limit (in that priority, to be confirmed in Phase 3).
- **Secondary.** `rate = 100 × num / den`. `meets_limit` uses an inclusive comparison in Fraction space. Pending gives `meets_limit: null`.
- **Flags.** `ineligible`, `zero_cap`, `stale` (delivery more than 180 days before `as_of`, D12), `peer`, `post_cutoff_seen`.

### 2.7 `core/gates.py`

Each gate returns `(passed: bool | None, reason_code, detail)`:

- `secondary_gate` (confirmed and meets limit).
- `primary_confirmed_gate`.
- `min_outcomes_gate(n)` (F2).
- `positive_net_value_gate` (F18).
- `audit_floor_gate(formula, floor)` (F16, the question defines the formula).
- `worst_case_gate(known, unresolved, denominator, limit)` (F21).
- `creative_rule_gate(required_cue, ad)` (F8, `CREATIVE_RULE` limits).
- `closed_scope_gate(scope)` (markets closed by the question).

### 2.8 `core/solver.py`

1. **Greedy fill (default).** Candidates are eligible (scope, ad) pairs that pass all gates. Sort by primary metric, best first (lower CPO, higher outcomes or higher net value). Tie-break: higher confirmed outcomes, then lower secondary rate, then ad_id (stable). For each candidate, allocate `min(scope cap left, ad limit, shared cap left, budget left)`. Scope caps are shared by all ads in the scope (samples case_16, case_26).
2. **Blocks (F17).** At most one complete block. Choose by objective (most projected outcomes for `max_confirmed_outcomes`). No partial blocks.
3. **Bundles and fixed options (F20).** Enumerate all subsets (there are at most 3 options, so 8 subsets). Keep subsets within budget whose **combined** secondary rate passes and that pass any per-market cap. Pick the best by objective.
4. **Net value alternatives (F18, F19).** Full-budget alternatives; fund only the best positive one.
5. **Output.** Allocations, unallocated amount (`budget − Σ allocations`), and a decision log: one line per candidate ("ad_12 @ scope_110: capped at $55 by ad-limit_01", "ad_13 @ scope_110: fails uninstall 12% > 10%").

### 2.9 `core/ab.py`, `core/video.py`, `core/testcost.py`

- **A/B arms.** Gather each arm's deliveries. Pool multi-delivery arms only when the roster note allows it. Compute each arm's primary and secondary with the same snapshot rules.
- **Isolation check.** Diff the two arms' ad rows: first line of copy, the rest of the copy, `cta_norm`, media path list, language. The element is "isolated" only when exactly one of these differs and it matches `changed_element`. Export-style assignments ("the traffic handoff also reports a CTA difference") must be checked against the catalog (analysis §5.10).
- **Video.** For each segment: drop-off = start − end; CTA per 100 starts = 100 × cta_clicks ÷ playbacks_at_start. Return the best window, with bounds in `mm:ss.s` and the segment ID.
- **Test cost.** `estimated_cost_usd = per_arm × 2 + one-time fees`. `available_for_test_usd = budget − rollout`. `fits_budget = estimated ≤ available`. `fits_deadline` only when the question gives a result date: `as_of + delivery days + reporting days ≤ date`. Samples case_636 (fits) and case_637 (does not fit).

### 2.10 Sample regression harness (`tests/test_samples.py`)

- For each of the 37 sample requests: build the metric rows and run the solver with a **hand-written constraint sheet fixture** (`tests/fixtures/sample_constraints.json`) for the cases that need question facts. (The fixture is replaced by the reader in Phase 6.)
- Compare allocations (set of `(ad, scope, amount)`) and `unallocated_budget_usd` exactly.
- Compare every `decision_metrics_json` value and status that the sample lists.

### 2.11 Exit criteria (M1)

- 37/37 allocations and unallocated amounts match.
- Metric values match the samples to 2 decimals; statuses match exactly.
- Property tests pass on all 500 scored cases (with the regex reader stubbed): Σ allocations ≤ budget, no ineligible scope funded, no cap exceeded, no pending or failing secondary funded.

---

## Phase 3: Analysis verification scripts

**Goal.** Replace assumptions in analysis.md with measured facts. You noted that some edge cases were inferred from the overall data. This phase checks each one with code.

### 3.1 Design

- `audit/claims.yaml` lists every claim in analysis.md as `{id, section, text, kind, expected}`. `kind` is `count`, `distribution`, `rule` or `example`.
- `audit/verify.py` runs one function per claim. It uses the Phase 1 repository and the Phase 2 core, so the audit and the solution share loaders but the audit computes its answers with **independent SQL and regex** where possible.
- It writes `audit/report.md`: claim ID, section link, expected, measured, and a label:
  - **MEASURED**: a direct count reproduces the number.
  - **DERIVED**: the core engine reproduces the rule or worked example.
  - **INTERPRETATION**: no script can prove it; the report lists the evidence for and against it.
  - **MISMATCH**: the claim is wrong. Fix analysis.md, and fix the code if the code relied on it.

### 3.2 Claims to verify (minimum list)

| Group | Claims |
| --- | --- |
| Inputs (§5.1–5.2) | 500 rows; 30 campaigns at 16–20 requests each; 171 duplicate question texts; `as_of` range; deadline offsets 98 / 290 / 112; objectives 418 / 52 / 30; `outcome_value_usd` filled in 36 rows; `incentive_cost_usd` in 10; operators 490 / 10 |
| Scopes (§5.4) | 1239 rows; 45 peer; 726 eligible / 468 ineligible; 80 eligible NULL caps over 73 scored cases; 29 zero caps over 20 cases; 344 / 154 / 2 eligible-scope distribution; 66% of cases with deliveries on ineligible scopes |
| Ads (§5.5) | 221 ads, 207 campaign / 14 peer; 8 empty media paths; carousel counts; 3 NULL copies; 18 NULL CTAs |
| Deliveries (§5.6) | 2155 rows; 211 in 2025; 137 older than 180 days; 10 duplicate (scope, ad, date) triples and their classification |
| Outcomes (§5.7) | 4571 rows; 62 NULL; 40 zeros; 54 post-cutoff; 167 multi-snapshot pairs; downward revisions; every distinct `measurement_definition` text and its class |
| Secondary (§5.8) | 2193 rows; 77 NULL numerators; 71 post-cutoff; 76 multi-snapshot pairs; `window_days` distribution vs brief windows |
| Limits (§5.9) | 792 rows; 21 zero; 22 above scope cap; 68 future-effective; 194 multi-limit groups; every distinct `reason` text and its class |
| A/B (§5.10) | 210 rows, 98 comparisons; 14 multi-delivery arms; `changed_element` distribution; isolation verified against the catalog for every comparison |
| Video (§5.11) | 594 rows over 270 deliveries; contiguity (no gaps); `video_starts == first segment playbacks_at_start` |
| Traps (§8, §9) | per-trap counts of affected scored cases (D1–D22); 23 boundary rates; 29 within 0.5 pp |
| Families (§7) | regex signatures for F1–F23 and their counts; every scored case gets exactly one family (or an explicit `UNMATCHED` list) |
| Rules (§6) | the snapshot tie rule, the limit supersession rule, pooling, the 180-day stale flag, the NULL-cap policy, net-value source priority, fill order when the budget binds |
| Worked examples (§16) | rerun all 15 examples through the core; compare with the derived decisions |

### 3.3 Exit criteria

- `audit/report.md` exists and has no unresolved `MISMATCH`.
- Zero `UNKNOWN` note or reason classes on the shipped data.
- analysis.md is updated where the audit corrected it, with a short "verified by audit" note per section.

This phase can run in parallel with Phase 4, since it only needs Phases 1 and 2.

---

## Phase 4: Component framework (n8n-style nodes)

**Goal.** A small, typed workflow engine. Each node does one job, gets typed inputs, returns typed outputs and is traced. Keep it small: no plugin loading, no workflow persistence, no visual editor.

### 4.1 `engine/node.py`

```python
class Node(ABC, Generic[I, O]):
    name: ClassVar[str]            # unique, e.g. "outcome_snapshots"
    version: ClassVar[str]         # bump when logic changes (part of cache keys)
    kind: ClassVar[Literal["fact", "decision", "ai", "guard", "io"]]
    Input: ClassVar[type[I]]       # pydantic model
    Output: ClassVar[type[O]]
    timeout_s: ClassVar[float] = 30
    retries: ClassVar[int] = 0     # AI nodes override
    optional: ClassVar[bool] = False   # failure does not fail the case; fallback output is used

    async def run(self, ctx: RunContext, inp: I) -> O: ...
    def fallback(self, ctx: RunContext, inp: I, error: Exception) -> O | None: ...
```

### 4.2 `engine/graph.py`

- A `Graph` holds nodes and edges. An edge maps one output field (or the whole output) of node A to one input field of node B.
- **Conditional edges**: `when=lambda state: state.family in {"F14", "F20"}` skips a branch. This is how the decision hierarchy branches by family.
- Build-time validation: no cycles, every required input is wired, and types are compatible (checked by comparing pydantic field types).
- `graph.to_json()` exports nodes and edges for the UI (Phase 10) and for the README.
- The **reviewer loop** is not a cycle in the graph. The runner allows one explicit re-entry: the reviewer returns `ReSolve(constraint_patch)`, and the runner reruns `policy → … → validator` once with the patched sheet.

### 4.3 `engine/runner.py`

- Topological levels; nodes in one level run concurrently with `asyncio.TaskGroup`.
- Each node call is wrapped in `asyncio.timeout(node.timeout_s)`, retries with backoff for retryable errors, and a fallback for `optional` nodes.
- A case-level timeout (`CASE_TIMEOUT_S`). On timeout, the runner returns the safe fallback plan: deterministic allocation and template prose, marked `degraded=true` in the trace.
- State is a `RunContext` holding the case ID, repository handle, LLM client, usage ledger, settings and node outputs by name.
- Errors in non-optional nodes fail the case with a structured error. The batch continues with other cases.

### 4.4 `engine/trace.py`

- One `NodeRun` record per node call: node, version, status (`ok`, `skipped`, `fallback`, `error`), start, end, ms, input hash, a compact output digest (IDs and numbers, not whole tables), LLM model and tokens when used, and error text (secrets masked).
- Plus case-level records: `case_start`, `family`, `constraints`, `decision_log`, `validator_findings`, `case_end`.
- Flushed to `code/traces/<case_id>.jsonl` by the batch run. These are the scored agent traces for `code.zip`.

### 4.5 `engine/registry.py`

Maps `name → Node class` so graphs can be declared by name and listed by the API.

### 4.6 Phase 4 nodes (deterministic only)

`load_request`, `load_brief`, `retrieve_scopes`, `retrieve_deliveries`, `outcome_snapshots`, `secondary_snapshots`, `ad_limits`, `metrics_table`, `ab_tests`, `video_segments`, `regex_reader` (Phase 4 version: numbers, `$` amounts, percentages, dates, `delivery_N`, `ad_N`, `scope_N`), `family_router` (regex signatures from Phase 3), `policy_default`, `solver`, `template_writer`, `validator`, `assemble_row`.

### 4.7 Tests

- Graph validation catches a missing wire and a cycle.
- Concurrency: two independent nodes overlap in time.
- Timeout and fallback paths produce a valid row.
- A traced run of sample `case_01` reproduces the sample allocation.

### 4.8 Exit criteria

The deterministic graph produces contract-valid rows for all 537 requests (500 scored + 37 samples), with traces, in under 60 seconds in total.

---

## Phase 5: FastAPI async server

**Goal.** A production-shaped API around the engine. At the end of this phase, `python code/main.py` writes a valid 500-row `output.csv` through the API with no LLM (**M2**).

### 5.1 App structure (`server/api.py`)

- `create_app(settings) -> FastAPI`. The **lifespan** loads the repository, builds the default graph, creates the LLM client (if enabled), the run manager and the usage ledger, and closes them on shutdown.
- Routers are mounted under `/api`. The static UI is mounted at `/` (Phase 10).
- One uvicorn worker. Run state lives in memory and checkpoints on disk.

### 5.2 Endpoints

| Method and path | Purpose | Notes |
| --- | --- | --- |
| `GET /api/health` | liveness | always cheap; no data access |
| `GET /api/ready` | readiness | repository loaded, graph built, LLM provider reachable (or `LLM_MODE=off`) |
| `GET /api/meta` | dataset counts, version, git SHA, LLM mode, model names | no secrets |
| `GET /api/cases?split=scored&family=F4&campaign=…&page=1&size=50` | list requests | paginated, filterable |
| `GET /api/cases/{case_id}` | request, brief, scopes, deliveries, reports (with cutoff flags) | 404 for an unknown ID |
| `GET /api/cases/{case_id}/evidence` | the computed metric table and constraint sheet | deterministic, cheap |
| `POST /api/plans/{case_id}` | run the graph for one case and return the plan row and the trace | body: `{llm_mode?, reviewer?: bool}`; LLM use needs the token |
| `GET /api/plans/{case_id}` | last stored plan for a case | 404 if not run |
| `POST /api/runs` | start a batch run | body: `{split: "scored"|"sample", case_ids?, llm_mode?, resume_run_id?}`; returns `run_id` (202) |
| `GET /api/runs` / `GET /api/runs/{run_id}` | list runs; status and progress | counts: queued, running, done, failed, degraded |
| `GET /api/runs/{run_id}/events` | progress stream | Server-Sent Events |
| `POST /api/runs/{run_id}/cancel` | cancel | cooperative cancel; finished cases stay |
| `GET /api/runs/{run_id}/output.csv` | the CSV of a finished run | built by `csv_writer`, LF, UTF-8 |
| `GET /api/runs/{run_id}/traces/{case_id}` | one case trace | JSONL |
| `GET /api/runs/{run_id}/usage` | token and cost ledger summary | |
| `GET /api/workflow` | the graph as JSON | for the UI |
| `POST /api/evaluations` / `GET /api/evaluations/{id}` | run and read the evaluator (Phase 9) | |
| `GET /api/media/{ad_id}/{index}` | serve one creative file | looked up by ad ID; never by a client path |

### 5.3 Run manager (`runs/manager.py`)

- A run has an ID, a split, a case list, settings and per-case state.
- Execution: an `asyncio.Semaphore(CASE_CONCURRENCY)` over cases, plus the global LLM semaphore inside the AI layer.
- **Checkpoints**: each finished case appends one JSON line to `runs/<run_id>/results.jsonl`. `resume_run_id` skips finished cases. This makes a 500-case run on a rate-limited free tier restartable.
- **Idempotency**: the same case in the same run is never processed twice; a rerun creates a new run ID.
- **One active scored run at a time** (a lock). A second request gets `409 Conflict` with the active run ID.
- Progress events go to an `asyncio.Queue` per subscriber for SSE.

### 5.4 Edge cases the server must handle

| Edge case | Handling |
| --- | --- |
| Dataset missing or malformed at startup | Fail at startup with a clear message. `/api/ready` never reports ready. |
| Unknown or malformed `case_id` | Validate against `^case_\d+$` and the index. Return 404 or 422 with a JSON error body. |
| Sample vs scored IDs | `split` is explicit; sample IDs are rejected from scored runs. |
| Duplicate batch start | 409 with the active run ID. |
| Client disconnects during SSE | Detect it and drop the subscriber; the run continues. |
| Long requests | Batch work never runs in the request handler. `POST /api/runs` returns 202 at once. |
| Per-case timeout or crash | Fallback plan, marked `degraded`. The run continues. The error is in the trace. |
| LLM 429, 5xx, timeout | Retries with backoff and jitter, honor `retry-after`, then the provider fallback chain, then the deterministic fallback. |
| Graceful shutdown | The lifespan cancels runs cooperatively and flushes checkpoints and the usage ledger. |
| Unicode | UTF-8 JSON responses; CSV written with `encoding="utf-8"`, `newline=""`, `lineterminator="\n"`. |
| Path traversal on media | Media is served only by `ad_id` plus index, resolved inside `DATASET_DIR/media`; the resolved path must stay inside it. |
| Cost abuse on the public deploy | `ADMIN_TOKEN` (Bearer) is required for `POST /api/runs`, LLM-mode plans and evaluations. Read endpoints stay open. A simple per-IP rate limit protects `POST /api/plans`. |
| Error leakage | One exception handler returns `{error, code, request_id}`. Stack traces go only to logs, with secrets masked. |
| CORS | Off by default (same origin); allowed origins come from config. |
| Large responses | Pagination on lists; traces returned per case, not per run. |
| Memory on Render free (512 MB) | Dataset in memory is small. Never load media bytes except when serving one file. Results stream to disk. |
| Clock and dates | All "today" logic uses the request's `as_of`, never the server clock. |

### 5.5 `code/main.py` (the one command)

1. Parse flags: `--split scored` (default), `--base-url` (default: in-process), `--llm-mode`, `--resume RUN_ID`, `--out ../output.csv`.
2. In-process mode: build the app, wrap it with `asgi_lifespan.LifespanManager` (an in-process ASGI transport does not run the lifespan by itself), and use `httpx.AsyncClient(transport=httpx.ASGITransport(app))`.
3. `POST /api/runs`, follow `/events` (or poll), then `GET /api/runs/{id}/output.csv` and write it to the repo root.
4. Verify before exit: exact header, 500 records, every scored `case_id` once, every `_json` cell parses to an array of objects. Exit non-zero on failure and print the reason. Never patch rows.

### 5.6 Tests

- API tests with `httpx.AsyncClient` + `ASGITransport` for every endpoint, including the 404, 409, 422 and 401 paths.
- An SSE test receives progress and a final event.
- A resume test: kill a run after N cases, resume, and get 500 rows with no duplicates.
- A CSV test: bytes contain no `\r\n`; the header matches; JSON is compact.

### 5.7 Exit criteria (M2)

`python code/main.py --llm-mode off` writes a contract-valid 500-row `output.csv` through the API. All server tests pass.

---

## Phase 6: AI brain (Groq first)

**Goal.** Add the LLM where it adds value (analysis §13): reading the question, interpreting unknown notes, looking at creatives, writing prose and reviewing the plan. Numbers stay in code.

### 6.1 Model choice (verify at the start of the phase)

Checked on 2026-12-13 in the Groq docs ([models](https://console.groq.com/docs/models), [vision](https://console.groq.com/docs/vision), [rate limits](https://console.groq.com/docs/rate-limits), [changelog](https://console.groq.com/docs/changelog)):

| Role | Proposed model | Why | Fallback |
| --- | --- | --- | --- |
| Reader (question to constraint sheet) | `openai/gpt-oss-120b` | strongest general model listed, 131k context | `openai/gpt-oss-20b`, then the regex reader |
| Note interpreter, writer | `openai/gpt-oss-20b` | cheap and fast for short prose | template writer |
| Vision (images, video keyframes) | `qwen/qwen3.8-27b` (listed as multimodal, text + image) | Groq's vision page lists it | Gemini (if a key exists), else "not inspected" |
| Reviewer | `openai/gpt-oss-120b` | needs reasoning | skip the review |
| Evaluator judge (Phase 9) | a different model from the writer when possible | reduces self-agreement bias | deterministic checks only |

Notes from the docs: Llama 3.3 70B and Llama 3.1 8B are now enterprise-only, and Llama 4 Scout was shut down on 2026-07-17. The docs disagree on some limits, and the free-tier numbers are shown only in the account's limits page. **Task 6.1.1:** call `GET https://api.groq.com/openai/v1/models` with your key, read your account's limits page, and record the real RPM, TPM and TPD per model in `app/config.py` defaults and in the README. Confirm JSON mode or structured outputs support per model.

### 6.2 Provider layer (`ai/providers/`)

- `base.py`: `async def complete(messages, *, model, json_schema=None, images=None, temperature=0, max_tokens) -> LLMResult(text, parsed, usage{input, output}, model, latency_ms, cached)`.
- `groq_provider.py`: the `groq` async client. JSON mode or structured output when the model supports it. Images as base64 data URLs (respect the per-request image limit).
- `gemini_provider.py`: the `google-genai` client, the same interface. Optional.
- `fake_provider.py`: returns canned responses from fixtures; used by all tests and CI. No network.

### 6.3 Reliability (`ai/llm.py`, `ratelimit.py`, `cache.py`, `jsonfix.py`, `usage.py`)

- **Rate limiter**: a token bucket per model for requests and tokens, set from 6.1.1. A daily token budget guard stops LLM calls (and falls back to deterministic) before the free tier is exhausted.
- **Retries**: on 429, 5xx and timeouts; exponential backoff with jitter; honor `retry-after`.
- **Fallback chain** per role (table in 6.1). Each step is logged in the trace.
- **Cache**: disk cache keyed by `sha256(role, prompt_version, model, params, canonical inputs)`. Temperature 0. Reruns are free and repeatable. The cache is the main defense against nondeterminism.
- **JSON handling**: strict `json.loads`, then validation against the pydantic schema, then a light repair (strip code fences, fix trailing commas), then one retry with the validation error in the prompt, then the deterministic fallback.
- **Usage ledger**: one JSONL line per real API call: timestamp, run ID, case ID, role, provider, model, input and output tokens from the API response (not estimates), latency and cache hit. Cache hits are logged with zero tokens and `cached=true`. This ledger feeds `usage_report.md`.

### 6.4 Reader node: question to `ConstraintSheet`

The sheet depends only on the question text and the request fields, not on the evidence. So it can be cached by `hash(question, as_of, budget, objective)`. This cuts calls for the 171 duplicate texts, while the evidence-dependent answer is still computed per case (analysis §9.1 item 11: never cache *answers* by text).

```text
ConstraintSheet
├── asks: allocation, creative_recommendation, analyzed_comparison, proposed_test,
│         test_feasibility, peer_benchmark, explain_disagreement, new_creative_brief
├── closed_markets[]          {scope_hint, quote}
├── shared_caps[]             {ads[], scopes[]?, amount, published_on, effective_on, quote}
├── per_ad_values[]           {ad_id, value_usd, quote}          # F19
├── incentive_usd             {value, quote}
├── min_confirmed_outcomes    {value, quote}                     # F2
├── blocks[]                  {ad_id?, price_usd, quote}         # F17 (also from limits)
├── fixed_options[]           {name, ads[], scopes[], price, quote}  # F20
├── per_market_rate_cap       {limit_pct, quote}                 # F20 twin
├── audit_formula             {numerator, denominator, floor_pct, quote}  # F16
├── worst_case                {known, unresolved, denominator, quote}     # F21
├── test_prices               {per_arm_usd, setup_fee_usd, result_needed_by, delivery_days, reporting_days, quote}
├── reference_deliveries[]    {delivery_id, role: "reference"|"peer", quote}
├── required_creative_cues[]  {cue, scope_hint?, quote}
├── creative_permissions[]    {e.g. crop_allowed: true/false, quote}
├── conditional_rules[]       {condition, action, quote}         # e.g. case_55
└── notes                     free text the solver ignores
```

**Anti-hallucination rule.** Every field carries `quote`, which must be an exact substring of the question. Every number in a field must appear in its quote. Every ID must exist in the repository. A field that fails any check is dropped and logged.

**Merge with the regex reader (`constraint_merge`).** The regex reader extracts numbers, IDs, dates and amounts with spans. The merge keeps LLM fields whose numbers agree with regex spans and flags any disagreement in the trace. When the LLM is off or fails, the regex sheet plus family-specific regex templates (from Phase 3 signatures) is used alone.

### 6.5 Note interpreter node

Runs only for `UNKNOWN` classes from `core/notes.py`. It returns a class from the fixed enum plus parsed parameters, with a quote. Expected volume on the shipped data: zero calls.

### 6.6 Vision and creative library (`creative/`)

- **Offline build step**: `python -m app.creative.library build`. For every media file used by any case: images go as is; carousels go card by card; videos get keyframes at 0 s, 1 s, 2 s, 3 s, at every segment boundary from `video_segment_metrics`, and then every 2 s, using OpenCV headless. ffmpeg is not needed.
- One vision call per asset (keyframes batched in one call within the image limit) returns: visible text per frame with timestamps, the scene per frame, people, product, logo, address or market names, CTA text, language, whether the text is legible in the first seconds with sound off, and crop safety (what is lost in the top 76% crop, case_638/639).
- Results are stored in `code/.cache/creative_library.json` keyed by `sha256(file bytes)`. About 130 assets serve 500 cases, so this is a one-time cost.
- Decision nodes use the library through deterministic matching (for example, "required cue in visible text or scene") and cite `ad_id`, frame timestamp and file name.

### 6.7 Writer node

- Input: the final `Decision`, metric rows, comparison block, creative block, constraint sheet and brief conventions. Output: `rationale` (2–4 sentences), A/B `finding` texts, `decision_rule` texts, and `detail` texts for evidence refs.
- **Numbers are passed in, never generated.** After writing, a checker extracts every number from the prose and verifies that each one appears in the input facts (after rounding). Any mismatch triggers one retry, then the template writer.
- The template writer (no LLM) is always available and is the Phase 5 default.

### 6.8 Reviewer node (optional, bounded)

- Reads the question, the constraint sheet, the decision log and the draft row. It answers with a schema: `{ok: bool, issues: [{type, detail, quote}], constraint_patch?}`.
- If `constraint_patch` is present and valid (the quotes check passes), the runner re-solves once. The reviewer never edits allocations or metrics directly.
- Turn it on per family where Phase 9 shows reading errors, to control cost.

### 6.9 Token budget estimate (to confirm with real usage)

| Call | Count | Tokens per call (in + out) | Total |
| --- | --- | --- | --- |
| Reader (after text dedupe, about 330 unique sheets) | ~330 | ~2.5k + 0.6k | ~1.0M |
| Writer | 500 | ~2.0k + 0.4k | ~1.2M |
| Reviewer (only flagged families, say 30%) | ~150 | ~3.5k + 0.3k | ~0.6M |
| Vision library (one time) | ~130 | ~2k + 0.5k (plus image tokens) | ~0.35M |
| **Total, first full run** | | | **about 3M** |

A second run with a warm cache costs close to zero. If the free tier's daily token limit is below this, split the first run across days using `--resume`, or reduce the writer to families that need custom prose.

### 6.10 Tests

- Fake-provider tests for each AI node: good JSON, broken JSON (repair path), schema failure (retry path), and timeout (fallback path).
- The quote validator rejects an invented number and an invented ID.
- The number checker rejects prose with a changed number.
- A live smoke test (marked, skipped without a key): 3 cases end to end on Groq.

### 6.11 Exit criteria

- With `LLM_MODE=auto`, the 37 samples still give 37/37 allocations, now with the reader instead of the hand-written fixture.
- With the provider forced to fail, the run still completes with valid rows (degraded, deterministic).
- The usage ledger records every call with real token counts.

---

## Phase 7: Decision layer, A/B tests and creatives

**Goal.** Family-specific policies that turn facts and the constraint sheet into the full plan: allocation, comparisons, creative advice and test feasibility.

### 7.1 Family router

- Primary: regex signatures from Phase 3 on the opening phrase (families are templated, analysis §7).
- Secondary: the constraint sheet's `asks` flags. A case can need features from several families (for example, F14 needs both rollout and a test).
- Fallback: `F_GENERIC`, which runs the default policy plus every block whose `asks` flag is set.

### 7.2 Policy table

Each policy is a small module with `apply(facts, sheet) -> PolicyResult(gates, solver_mode, extra_caps, outputs_required)`.

| Family | Policy rules | Required outputs |
| --- | --- | --- |
| F1, F4 Core allocation | default gates; greedy fill; explain which breakdown (delivery level vs region) matters | metrics for all (ad, scope) pairs |
| F2 Minimum sample | add `min_outcomes_gate(n)`; use the final snapshot only when visible | say which option is unproven |
| F3 Past report | resolve the reference delivery; mark it ineligible, stale, clicks-only or peer; never use it as a benchmark | evidence ref that explains the rejection |
| F5 Limit timing | zero limits, superseded limits, future windows from `core/limits` | what the next window would add, and when |
| F6 Deck credit | ignore `PLANNING_DECK`; attribute by delivery | name the misattribution |
| F7 Single-edit credit | A/B isolation check; credit only an isolated element; where it can be repeated depends on eligibility | analyzed comparison |
| F8 Placement review | `creative_rule_gate` with the creative library; tie-break by the rule | creative recommendation with reference |
| F9 Disappointing launch | zero settled outcomes; ignore dashboard placeholder; apply `conditional_rules` | conditional proposed test |
| F10 Peer target | comparability check: goal (event and definition), audience and market, window (`window_days`, attribution window) | creative idea from the peer creative, with reference |
| F11 A/B with pending arm | the pending treatment cannot be funded; the control can; ignore post-cutoff reports | analyzed comparison with the pending arm marked |
| F12 Shared cap | the shared cap from the question, latest published ≤ `as_of`; applies across scopes | decision log shows the binding cap |
| F13 Two-market split | split by greedy fill; a test awaiting approval does not change today's spend | proposed or analyzed comparison as asked |
| F14 Test slot | rollout first; then `testcost`: per arm × 2 + fee vs remaining budget; timing vs review date | proposed comparison with cost fields |
| F15 Funnel vs final | explain the funnel vs qualifying gap; a post-cutoff signed review is invisible | evidence refs for both events |
| F16 Audit floor | `>=` share gate with the question's formula | |
| F17 Blocks | block solver; projection with floor; status `projected` | |
| F18, F19 Net value | net value with contribution and incentive; must be positive | |
| F20 Fixed options and bundles | subset enumeration; combined-rate check; per-market cap in the twin case | |
| F21 Worst case | `worst_case_gate` | |
| F22 Language | check the copy language (from the creative library or script detection) and the scope `language` and audience text | analyzed comparison: credit the language only if isolated |
| F23 Creative inspection | creative library lookups; cite timestamp, image detail or copy line; one follow-up test | creative recommendation + proposed test |

### 7.3 Comparisons node

- **Analyzed**: real `comparison_id` and arm IDs; `varied` from the isolation diff (not only `changed_element`); `held_fixed` from the record plus the diff; `finding` lists both arms' spend, outcomes, primary, secondary counts and rate, which arms meet the limit, which are pending, and whether the change is isolated. Pooled arms list their delivery IDs.
- **Proposed**: `comparison_id: null`; short arm names; `varied`, `held_fixed`; `decision_rule` = "switch if <primary> improves and <secondary> stays <op> <limit>% after both arms settle"; cost and timing fields only when the question gives prices or dates.
- Include a comparison only when the question asks for one or when a completed A/B test in the case evidence affects the decision.

### 7.4 Creative node

- Sources: the creative library, video segments, A/B results, ad copy, peer creatives (ideas only).
- Each recommendation: `ad_variant_id` (or `null` for a new idea), `element`, `proposed_change`, `reference` (timestamp window `mm:ss–mm:ss`, image detail or exact copy line), `reason`, `source_id`. The cited source also goes into `evidence_refs_json`.
- A new-creative brief describes the scene, the headline or copy, and the CTA (problem statement, "When a request asks for a new creative").
- Empty `[]` when the question does not ask for creative advice and nothing in the creative changes the decision.

### 7.5 Evidence refs builder

Cite, with a one-line `detail` each: the case ID, every scope used or rejected, each delivery behind a metric, each chosen outcome and secondary report, rejected post-cutoff or superseded records that the rationale mentions, the binding ad limits, A/B comparison IDs, video segments and ad IDs used for creative claims. Every ID must exist and must belong to the case or be named in the question (the validator checks this).

### 7.6 Tests

- One test per family using 2–3 scored cases from analysis §16 with the derived decisions as expected values (labelled "derived, not official").
- Isolation-check tests on all 98 comparisons (from the Phase 3 audit).
- Test-cost tests on samples case_636 and case_637.

### 7.7 Exit criteria

Every family has a policy and at least one passing test. The 15 worked examples in analysis §16 reproduce (or the audit explains why the derived answer was wrong).

---

## Phase 8: Integration and the full scored run

**Goal.** Wire everything into the default workflow and produce the real submission run (**M3**).

### 8.1 Tasks

1. **Default graph (`workflows/default.py`)** with all nodes from Phases 4, 6 and 7, conditional branches by family and `asks`, and the reviewer loop.
2. **Validator node (hard invariants)**. Any failure triggers a repair (re-solve with deterministic rules), and if the repair fails, the safe fallback plan (`allocations: []`, full budget unallocated, honest rationale) is used and flagged:
   - only eligible scopes of this case are funded; no closed market is funded;
   - Σ allocations + unallocated = budget (to the cent); all amounts ≥ 0;
   - no scope cap, ad limit, shared cap or block rule is exceeded;
   - every funded pair has a confirmed primary and a confirmed secondary that meets the limit, and passes every gate;
   - statuses are consistent: `pending` ⇒ `value: null` and `meets_limit: null`;
   - `0` stays `0`; no `NaN` or `Infinity`;
   - every cited ID exists and belongs to the case or the question;
   - no cited report has `reported_on > as_of`;
   - every `_json` cell is an array of objects; JSON is compact; the rationale has no newlines.
3. **Assemble row** in the exact column order.
4. **Batch run**: `python code/main.py` (scored, `LLM_MODE=auto`). Write `output.csv` at the repo root, traces to `code/traces/`, and the usage ledger to `code/runs/<run_id>/usage.jsonl`.
5. **Reproducibility notes**: record the run ID, git SHA, models, prompt versions and cache state in `runs/<run_id>/manifest.json`. The README cites it.

### 8.2 Exit criteria (M3)

- 500 rows, the exact header, every scored ID once, all JSON valid, no CRLF.
- Zero validator failures in the final rows (repairs are allowed and are counted in the trace).
- 500 trace files.
- The usage ledger covers the run.

---

## Phase 9: Evaluation

**Goal.** Our own evaluator, run over the full scored run, with one verdict per case. Then iterate on the agent until the accuracy targets are met (**M4**).

### 9.1 Inputs

`output.csv` (or the run's results), the traces, the dataset, and the 37 samples.

### 9.2 Checks by axis

| Axis | Deterministic checks | Judgment checks (LLM judge, optional) |
| --- | --- | --- |
| **Contract** | header, row count, ID coverage, JSON shape, LF, UTF-8, `null` vs `0` rules | none |
| **Evidence** | the case's scopes were retrieved; every cited ID exists and belongs to the case or the question; no post-cutoff record is cited as support; the brief was loaded; required records were retrieved per family (A/B test for F7/F11, segments for video questions, limits for F5/F12, the reference delivery for F3/F10) | were the *relevant* records used, given the question? |
| **Reasoning** | recompute every primary and secondary value from the cited records; status consistency; test cost arithmetic and `fits_budget`; isolation claims match the catalog diff; projections use floor | do creative claims follow from the asset? does the proposed test answer the question? is the finding faithful to both arms? |
| **Decision** | eligibility; budget reconciliation; caps and limits; funded pairs pass gates; best-first order (no better qualifying pair left unfunded while budget and cap remain) | does the rationale match the numbers and the objective? |

### 9.3 Independent reference solver (`evaluation/reference.py`)

A second, simpler implementation of the deterministic rules. It uses direct SQL queries on the SQLite files (not the app's repository) and the regex constraint sheet. For each case it computes the expected allocation and metrics, and the evaluator diffs them against the agent. Disagreements are labelled with a trap category from analysis §8 and §9. Where the two disagree, a human (you) decides which is right, and the fix goes into the code.

### 9.4 Verdict format (`evaluation/evaluation.md`)

One section per scored case, in `case_id` order:

```text
### case_43 — PASS
Family: F2 (minimum sample). Objective: cost_per_outcome. Budget: $160.
Evidence: PASS. Scopes scope_333 (eligible); final count outcome-report_N published on as_of; no post-cutoff citations.
Reasoning: PASS. CPO 4.15 recomputed from spend 83 / 20; returns 4/56 = 7.14% ≤ 8.
Decision: PASS. ad_41 @ scope_333 $160 = scope cap; unallocated 0; reference solver agrees.
Steps: retrieve → snapshots (1 pending replaced by final) → gates (min 15 outcomes: pass) → greedy fill.
```

Verdict values: `PASS`, `PASS_WITH_NOTES` (soft issues only), `FAIL` (any hard check fails). A summary table at the top shows counts by verdict, by axis and by family.

### 9.5 Accuracy targets

| Metric | Target |
| --- | --- |
| Sample allocations and unallocated amounts (37) | 37/37 exact |
| Sample metric values and statuses | ≥ 98% of fields exact |
| Contract checks (500) | 100% |
| Hard decision checks (500) | 100% |
| Agent vs reference solver allocation agreement (500) | ≥ 95%, and every disagreement reviewed and explained |
| Evidence citation validity | 100% of cited IDs valid; 0 post-cutoff support citations |
| Judge-rated rationale consistency (if the judge runs) | ≥ 90% |

### 9.6 Improvement loop

1. Run the evaluator.
2. Group failures by family and trap.
3. Fix the code (rules, prompts, policies). **Never edit `output.csv`.**
4. Rerun the affected families first (`POST /api/runs` with `case_ids`), then the full run.
5. Stop when the targets are met. The final full run's `output.csv`, traces and usage ledger are the submission set.

### 9.7 Usage report (`evaluation/usage_report.md`)

Generated from the final run's usage ledger. It lists providers and models; call counts; input, output and total tokens; average tokens per request (divided by 500); cached vs real calls; and an estimated total cost and cost per request, using the public list prices of each model on the run date (free-tier billing is $0, but the estimate is still reported, with its source and date). It has per-model breakdowns and overall totals. A separate section reports the evaluator judge's usage, clearly separated from the agent run.

### 9.8 Exit criteria (M4)

The targets in 9.5 are met. `evaluation.md` has exactly 500 verdicts, and `usage_report.md` matches the run that produced the final `output.csv`.

---

## Phase 10: Frontend

**Goal.** A simple, useful UI for the demo and for debugging. Three static files served by FastAPI. No build step and no framework.

### 10.1 Pages (one `index.html` with hash routes)

| View | Content | API |
| --- | --- | --- |
| **Dashboard** | dataset counts, last run status, verdict summary, token and cost summary | `/api/meta`, `/api/runs`, `/api/evaluations/{id}` |
| **Cases** | a filterable table (split, campaign, family, verdict); search by `case_id` | `/api/cases` |
| **Case detail** | the question, request fields and brief; scopes with eligible and cap; the metric table; the allocation as a bar per (ad, scope) against caps; comparisons; creative recommendations with media thumbnails; evidence refs; rationale; verdict | `/api/cases/{id}`, `/api/plans/{id}`, `/api/media/...` |
| **Trace** | a timeline of node runs with time, status, tokens; expand a node to see its output digest | `/api/runs/{id}/traces/{case_id}` |
| **Workflow** | the graph as boxes and arrows (simple SVG from `/api/workflow`), in the spirit of n8n | `/api/workflow` |
| **Runs** | start a run (token prompt), live progress from SSE, cancel, download `output.csv` | `/api/runs`, `/events`, `/output.csv` |

### 10.2 Rules

- Plain `fetch`; escape all text from the API before inserting it into the page (ad copy and questions are untrusted text). Use `textContent`, not `innerHTML`.
- The admin token is kept in `sessionStorage` only, never in the URL.
- Works on a laptop screen; no heavy charts library.

### 10.3 Exit criteria

All views work against a local server, and a run can be started and watched from the UI.

---

## Phase 11: Docker and deployment

**Goal.** One container on Render that serves the API and the UI.

### 11.1 Dockerfile (`code/Dockerfile`, built from the repo root)

- `python:3.12-slim`; install `requirements.txt` with `--no-cache-dir`; a non-root user.
- Copy `code/` to `/app` and `dataset/` to `/data` (the deployed service needs the data; the dataset is still excluded from `code.zip`).
- Copy the creative library cache so the server never needs vision calls at boot.
- `ENV DATASET_DIR=/data PYTHONUNBUFFERED=1 PYTHONIOENCODING=utf-8`.
- `CMD uvicorn app.server.api:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1 --proxy-headers`.
- `HEALTHCHECK` on `/api/health`.
- A `.dockerignore` that excludes `.env`, caches, runs, `.git`, zips and `agent-trace/`.

Build and test locally: `docker build -f code/Dockerfile -t campaign-agent .` then `docker run -p 8000:8000 --env-file code/.env campaign-agent`.

### 11.2 Render (`code/render.yaml`)

- A Docker web service with `healthCheckPath: /api/health`.
- Env vars: `GROQ_API_KEY` and `ADMIN_TOKEN` as secrets (`sync: false`), `LLM_MODE=auto`, model names.
- Known limits of the free plan to check on the Render pricing page at deploy time: the instance sleeps when idle, the disk is ephemeral (run results are lost on restart), and memory is small. Mitigation: ship the final run's `output.csv`, traces and evaluation as read-only "published run" files in the image, so the demo works after a cold start without new LLM calls.

### 11.3 Vercel (fallback only)

Serverless functions cannot hold a 500-case background run. If Vercel is ever used, deploy a read-only mode (published run + per-case evidence endpoints, `LLM_MODE=off`).

### 11.4 Exit criteria

The live URL serves the UI. `/api/ready` is green. A single-case plan works with the token. The published run is browsable.

---

## Phase 12: Submission

Follow [SUBMISSION.md](SUBMISSION.md) and [agent_trace_instructions.md](agent_trace_instructions.md). The checklist:

1. **Final run.** `python code/main.py` from a clean state with the final code. This produces `output.csv`, the traces and the usage ledger.
2. **Evaluate.** `python code/evaluation/main.py --run <run_id>` writes `code/evaluation/evaluation.md` and `code/evaluation/usage_report.md`.
3. **Check `output.csv`**: exact header; 500 parsed records; every scored `case_id` once; `_json` cells are arrays of objects; UTF-8; LF only; compact JSON; `null` for pending, `0` for measured zero. A script does this check; it never modifies the file.
4. **README** (`code/README.md`): setup; the one command (`python code/main.py`); evaluator command; architecture (nodes and graph); how comparisons are used; how the evaluator reviews decisions; models, costs and nondeterminism (temperature 0, cache, fallbacks); the deployed URL.
5. **Stage `code.zip`**: copy `code/` contents into `submission-stage/` without `.env`, `.cache/` (decide about the LLM cache in [§20](#20-decisions-still-open)), `runs/`, `__pycache__/`, `.venv/` and the dataset. Keep `traces/`, `evaluation/`, prompts, `requirements*.txt`, `.env.example`, `Dockerfile` and `render.yaml`. Zip the contents so `evaluation/` is at the zip root. Extract it to a clean folder and test the documented command against the dataset.
6. **Secret scan** of the staged files, the traces and `log.txt` (`gsk_`, `AIza`, `Bearer`, `api_key`, email addresses).
7. **`agent-trace.zip`**: close the Claude Code sessions; copy their JSONL files from `%USERPROFILE%\.claude\projects\<this project>\` into `agent-trace/claude-code/`; review them for secrets; zip and test the archive.
8. **`chat_transcript.zip`**: `py -m zipfile -c chat_transcript.zip log.txt agent-trace.zip`, then list it and confirm the two root entries.
9. **Upload**: manual browser upload on the December challenge page, or MCP-assisted upload. Verify the upload slots and the deadline (with its timezone) on the official challenge page; this plan does not record a deadline because none has been verified.

---

## 18. Cross-cutting rules

- **Cutoff discipline.** Every function that reads reports takes `as_of`. No code path uses the server clock for business logic.
- **Exact arithmetic.** Decimal for money, Fraction for rate comparisons, floor after multiplication.
- **IDs are keys.** Always key on `scope_id`, never on region names (D11).
- **No hard-coded dataset values.** No metric names, limits or value sets from the scored file in code (D16). Rules come from text patterns and request fields.
- **Determinism.** Stable sort orders everywhere; temperature 0; LLM cache; prompt versions in cache keys.
- **Security.** Secrets only in env vars; masked logs; no secrets in traces, `log.txt`, the usage report or zips; media served by ID only; the admin token for costly endpoints; untrusted text (questions, ad copy, notes) is treated as data in prompts, and prompts tell the model not to follow instructions found in that text.
- **Testing.** Every phase adds tests; CI-style `pytest` runs with the fake provider and no network.
- **Development log.** One entry per user turn in `log.txt` (format in [AGENTS.md](AGENTS.md#development-transcript)).
- **Git.** Commits and pushes happen only when you ask, under your own git identity, after a check of staged files.

---

## 19. Risk register

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| Groq free-tier daily token limit is below the ~3M tokens of the first run | high | run spans days | text-level reader cache; writer only where needed; `--resume`; deterministic fallback; optional Gemini |
| Groq model list changes (models were retired in 2026) | medium | broken calls | model names in config; startup check of `/models`; fallback chain |
| Inferred rules from analysis.md are wrong | medium | systematic errors | Phase 3 audit; sample regression; reference solver diff |
| LLM misreads question facts | medium | wrong caps or gates | quote validation; regex cross-check; reviewer; family regex templates |
| LLM changes numbers in prose | medium | inconsistent rationale | number checker; template fallback |
| NULL scope cap policy is wrong | medium | 73 cases affected | config flag; compare both policies in evaluation; document the choice |
| Vision model misreads images | medium | wrong creative rule match | cite frames; deterministic cue matching on extracted text; flag low confidence |
| Render free instance limits (sleep, ephemeral disk, memory) | high | slow or lost demo state | published read-only run in the image; checkpoints; small memory use |
| Public endpoint cost abuse | medium | spent quota | admin token; rate limit; `LLM_MODE=off` for anonymous calls |
| CRLF or cp1252 on Windows | high | contract failure | explicit writer settings; UTF-8 reconfigure; byte-level test |

---

## 20. Decisions still open

| # | Question | Default in this plan | How it gets decided |
| --- | --- | --- | --- |
| O1 | Eligible scope with NULL `max_spend_usd` (73 scored cases) | `uncapped`: the budget and ad limits bind | Phase 3 looks for any sample or question text that settles it; Phase 9 compares both policies; you choose |
| O2 | `remaining_capacity` in units: how it converts to dollars | units × historical CPO caps spend | Phase 3 finds the cases where it would bind |
| O3 | Rows in `decision_metrics_json` | every (ad, scope) pair with case data, eligible or not, as in the samples | Phase 2 sample regression |
| O4 | Status `projected` usage | blocks and bundles only | Phase 7 |
| O5 | Ship the LLM cache in `code.zip`? | yes, if it holds no secrets and is small: graders could then reproduce `output.csv` without a key | your call at Phase 12 |
| O6 | Gemini as a second provider | only if you get a key | your call at Phase 6 |
| O7 | Reviewer on all cases or only weak families | weak families only | Phase 9 results and token budget |
| O8 | Commit and push permission for this repo | not yet granted | you say so; it is recorded in project memory |

---

## 21. Progress checklist

- [ ] Phase 0: Foundation and repo hygiene
- [ ] Phase 1: Data layer
- [ ] Phase 2: Core deterministic engine (M1)
- [ ] Phase 3: Analysis verification scripts
- [ ] Phase 4: Component framework
- [ ] Phase 5: FastAPI async server (M2)
- [ ] Phase 6: AI brain (Groq)
- [ ] Phase 7: Decision layer, A/B tests and creatives
- [ ] Phase 8: Integration and full scored run (M3)
- [ ] Phase 9: Evaluation (M4)
- [ ] Phase 10: Frontend
- [ ] Phase 11: Docker and Render
- [ ] Phase 12: Submission (M5)
