# Backend status report (2026-12-13)

## 1. Evaluation matrix

| Area | Result | Confidence |
| --- | --- | --- |
| Allocations, 37 worked samples | 37/37 | measured |
| Metric values and limit flags | 540/540 and 270/270 | measured |
| Comparisons (status and ID) | 37/37 | measured, wording not scored |
| Evidence refs | 97.1% recall, 78.6% precision | measured; extras are real delivery records |
| Creative advice on samples | given 6/7, same ad 6/7, same source 4/7 | measured, text quality not scored |
| 500 scored cases | 499 PASS, 1 WARN, 0 FAIL | checks limits and evidence; there is no answer key |
| Artwork rules | 80 (ad, rule) checks stored; all rows that fund an ad under a rule passed their check | all 80 reviewed by the assistant against the served frames (not by a person) |
| Tests and lint | 191 pass, 3 live tests skipped, lint clean | measured |
| Contract | 500 rows, pass | measured |
| Model calls in a normal run | 0 when verdicts are stored; reader needed on 4 of 537 requests | measured |

The rules were built against the 37 samples, so sample agreement does not estimate accuracy on the 500.

The one warning is case_642: the question itself states a worst case for a secondary metric that has not settled.

## 2. How it fits together

```text
 client            code/main.py        uvicorn / Swagger (/docs)
                        |                       |
                        +-----------+-----------+
                                    v
 server        FastAPI: auth, rate limit, errors, runs, SSE, media
                                    |
                                    v
 runs          RunManager: 8 cases at once, checkpoints, resume, cancel
                                    |
                                    v
 engine        node graph (parallel levels, timeouts, fallback, JSONL trace)
                     |                                   |
          Data layer (read-only)                AI layer (optional)
          9 SQLite tables, CSVs,                key pool -> Groq models -> Gemini
          briefs, media index                   cache, usage ledger, JSON checks
```

Per case (`*` = AI step, passes through when LLM is off):

```text
load_request
  |-- load_brief
  |-- family_router
  |-- regex_reader --+
  |-- llm_reader* ---+--> constraint_merge  (quote, number, ID, wording checks)
                              |
                          case_facts        (cutoff, snapshots, limits, metrics, A/B, video)
                              |
                           vision*          (artwork rules, descriptions)
                              |
                           policy           (gates -> greedy | block | reservation | fixed options)
                              |
        +-----------+---------+--------+-------------+
   comparisons   evidence   creative   template_writer
        +-----------+---------+--------+-------------+
                              |
                        assemble_row -> writer* -> reviewer* -> validator -> output row
```

Who decides what:

```text
 money, rates, caps, gates, allocations   code only
 extra constraints from the question      LLM proposes, code verifies
 artwork meets a placement rule           LLM judges (weakest link)
 rationale wording                        LLM writes, code checks every number
```

## 3. Commands (PowerShell, from the repo root)

```powershell
# tests and lint
cd code; .venv\Scripts\python.exe -m pytest -q; .venv\Scripts\python.exe -m ruff check app audit main.py tests evaluation; cd ..

# deterministic run; --out keeps output.csv untouched
code\.venv\Scripts\python.exe code\main.py --llm-mode off --out code\runs\check.csv

# regenerate the real output.csv, then evaluate it and audit the analysis
code\.venv\Scripts\python.exe code\main.py --llm-mode off
code\.venv\Scripts\python.exe code\evaluation\main.py
code\.venv\Scripts\python.exe code\audit\verify.py

# samples with the AI on (spends Groq quota)
code\.venv\Scripts\python.exe code\main.py --split sample --llm-mode auto
$env:RUN_LIVE="1"; cd code; .venv\Scripts\python.exe -m pytest -q tests\system\test_live.py; cd ..; Remove-Item Env:RUN_LIVE

# artwork-rule cases, after the vision quota resets (spends quota)
code\.venv\Scripts\python.exe code\main.py --llm-mode auto --cases case_75,case_101,case_103,case_162,case_188,case_236,case_237,case_303,case_513,case_614,case_625 --out code\runs\vision.csv

# API server
$env:ADMIN_TOKEN="pick-a-local-token"
code\.venv\Scripts\python.exe -m uvicorn app.server.api:create_app --factory --app-dir code --port 8000
# open http://127.0.0.1:8000/docs
# in a second window:
Invoke-RestMethod http://127.0.0.1:8000/api/ready
Invoke-RestMethod http://127.0.0.1:8000/api/cases/case_54/evidence | ConvertTo-Json -Depth 8
Invoke-RestMethod -Method Post http://127.0.0.1:8000/api/plans/case_54 | ConvertTo-Json -Depth 8
```

`code/.env` has `LLM_MODE=auto`. Without `--llm-mode off`, `code/main.py` calls Groq.

## 4. Where to look when reviewing

| What | File |
| --- | --- |
| Output | `output.csv` |
| Per-case verdicts | `code/evaluation/evaluation.md` |
| Why a case decided as it did | `code/traces/<case_id>.jsonl` |
| Allocation rules | `code/app/decision/policy.py`, `code/app/core/solver.py` |
| AI checks | `code/app/decision/merge.py`, `code/app/ai/llm.py` |
| Checklist and issue log | `plan.md` sections 21 and 23 |

## 5. Fixed in this pass

1. 31 cases used a second wording of signed artwork rules that was ignored. They are now checked, using only the footage that played.
2. A signed handoff containing "is not approved" was read as a rejected proposal (case_93).
3. Artwork verdicts: per-requirement answers, two models, third on disagreement, side-by-side comparison of variants, top-76% crop and first-second windows.
4. A rate limit on one Gemini model no longer blocks the key for other models.
5. New-creative brief (case_275), run manifest, allocation snapshot test, one-time vision cost in the usage report.

## 6. Added after the review

1. All 80 artwork verdicts reviewed against the frames; none changed. One judgement call is noted in the file (`ad_200`, fit placement).
2. Proposed tests now name the subject ad, the one element that changes, what is held fixed and the switch rule.
3. Note interpreter: a note no rule recognises is classified by a model from a fixed list and stored in `app/core/note_classes.json`; code still parses every amount. The shipped data has no such note.
4. OpenCode provider (`app/ai/opencode.py`) for local testing, with all tools denied, a call cap and the same request shape as the key providers.

## 7. Open items

1. **OpenCode cannot serve requests today**: free usage limit reached, account balance empty, no OpenCode Go subscription. The adapter reaches the service and reports the refusal; no successful answer has come through it.
2. A person has not reviewed the artwork verdicts.
3. The `golden_allocations.json` test flags changes; it does not prove the values are correct.
4. There is no answer key for the 500 cases.
5. Not started: frontend, trace graph, Docker and deployment, submission packaging.
