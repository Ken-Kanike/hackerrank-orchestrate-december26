# Project report: Allocation Desk (2026-12-13)

## 1. Summary

The agent, evaluator, API, web UI and tests are complete. The final run solved 500 of 500 scored requests and passed the output contract. It is deployed at <https://allocation-desk-ne6g.onrender.com>. **Not yet done: packaging and upload.**

## 2. Final run

| Item | Value |
| --- | --- |
| Run ID | `run_20261213T115344_0731de` |
| Rows | 500, header and JSON contract pass |
| `output.csv` SHA-256 | `385c42973323a0be59b51ff1cc024f3fc438ed3de43467d90c00c75b624f4e8e` |
| Reproducibility | byte-identical with models on, models off, and in a clean Docker build |
| Traces | 500 files; all 18 steps `ok` in every case |
| Model calls | 0 |

## 3. Evaluation scores

| Area | Result | What it means |
| --- | --- | --- |
| Evaluator, 500 scored cases | 499 PASS, 1 WARN, 0 FAIL | limits, evidence and metrics hold; no answer key exists |
| Sample allocations and unallocated | 37/37 | exact match |
| Sample metric values | 540/540 | within 0.01 |
| Sample limit flags | 270/270 | exact match |
| Sample comparisons (status, ID) | 37/37 | wording not scored |
| Sample evidence references | recall 97.1%, precision 78.6% | extras are real delivery records |
| Sample creative advice | given 6/7, same ad 6/7, same source 4/7 | text quality not scored |

The rules were built against the 37 samples, so sample agreement does not estimate accuracy on the 500.

The one WARN is `case_642`: the question states a worst case for a secondary metric that has not settled.

Budget across the 500: $70,136 reviewed, $63,204 funded (90.1%), $6,932 held back. 585 funded placements, 139 distinct ads, 226 comparisons (130 of them proposed tests).

## 4. Tests

| Check | Result |
| --- | --- |
| `pytest` (unit, API, system, web) | 218 passed, 3 skipped |
| Live model tests (`RUN_LIVE=1`) | 3 passed |
| Line coverage of `code/app` | 86% |
| `ruff` | clean |
| Analysis audit (`audit/verify.py`) | 47 measured, 26 derived, 7 mismatches all resolved, 3 interpretations |
| Browser pass (Playwright) | every screen and one live agent run, no console errors; no mobile overflow |
| Clean-environment install and run | passed (Docker build, Linux) |

## 5. Problem statement coverage

| Requirement | Where | Status |
| --- | --- | --- |
| Retrieve brief, performance and creative details | `app/data`, `app/nodes` | done |
| Allocate within budget and limits; leave unsupported money | `app/decision`, `app/core/solver.py` | done |
| Use completed comparisons; propose tests with cost and timing | `app/core/ab.py`, `app/output/testplan.py` | done |
| Creative recommendations with cited timestamps or copy | `app/decision/creative.py` | done; a new-creative brief covers the one request that asks |
| `output.csv` with the eight columns | `app/output` | done |
| Evaluator with one verdict per case, reason and steps | `evaluation/evaluation.md` | done |
| Token and cost report with totals and per-request averages | `evaluation/usage_report.md` | done |
| Scored traces in `code.zip` | `code/traces/` | ready to package |
| Run through the API | `code/main.py` | done |
| Forecasts and uncertainty bounds where asked | `app/output/builders.py` | done |

## 6. How it fits together

See the diagrams in [README.md](README.md). Layers: web UI and CLI → FastAPI server → run manager → 18-step agent graph → read-only data layer and optional AI layer → `output.csv` and traces → independent evaluator.

## 7. Known limits

1. No answer key for the 500 scored cases.
2. A person has not reviewed the 80 artwork verdicts (all were checked against the served frames by the assistant).
3. 56 of 537 requests match no question family and are solved by the shared gates.
4. No per-family golden tests; `golden_allocations.json` detects change, not correctness.
5. No rate limiter with a daily budget guard; key rotation and retries only.

## 8. Before submission

| Step | Status |
| --- | --- |
| Docker image | built and tested locally |
| Deploy to Render (free plan) | live and tested: <https://allocation-desk-ne6g.onrender.com> |
| Decide whether to untrack `log.txt` (tracked against `AGENTS.md`) | needs approval |
| Build `code.zip`, extract elsewhere, rerun | done: byte-identical `output.csv` |
| Secret scan of staged files, traces and `log.txt` | done: nothing found |
| Export `agent-trace.zip`; build `chat_transcript.zip` | built; rebuild if the session continues |
| Check upload slots and deadline on the challenge page | to do |

Full checklist: [plan.md](plan.md) section 21.

## 9. Reviewing

| What | File |
| --- | --- |
| Output | `output.csv` |
| Verdicts | `code/evaluation/evaluation.md` |
| Why a case decided as it did | `code/traces/<case_id>.jsonl` |
| Allocation rules | `code/app/decision/policy.py`, `code/app/core/solver.py` |
| Checks on model answers | `code/app/decision/merge.py`, `code/app/ai/llm.py` |
