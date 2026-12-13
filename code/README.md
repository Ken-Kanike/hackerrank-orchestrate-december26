# Campaign allocation agent

Reads each marketing request, gathers the evidence visible at its cutoff, and writes one allocation row per case.
Code computes every number. The LLM reads the question, looks at creatives and writes prose; each of its answers is checked.

## Setup

```bash
python -m venv code/.venv
code/.venv/Scripts/python -m pip install -r code/requirements-dev.txt   # Linux/macOS: code/.venv/bin/python
cp code/.env.example code/.env                                           # then add keys
```

`GROQ_API_KEYS` and `GEMINI_API_KEYS` take a comma-separated list. A rate-limited key cools down and the next one is used;
a rejected key is retired. With no keys, the run is deterministic.

## Run

```bash
python code/main.py                          # scored set, LLM mode from .env, writes output.csv
python code/main.py --llm-mode off           # deterministic only
python code/main.py --resume RUN_ID          # redo only unfinished or degraded cases
python code/main.py --cases case_1,case_2 --out some.csv
uvicorn app.server.api:create_app --factory --app-dir code   # API; set ADMIN_TOKEN to allow writes
python -m app.creative.library build         # optional: describe all creatives once (run in code/)
python code/evaluation/main.py               # writes evaluation.md and usage_report.md
python code/audit/verify.py                  # checks analysis.md claims against the data
cd code && python -m pytest -q               # RUN_LIVE=1 adds tests that spend LLM quota
```

## Web UI

```
python code/serve.py                  # http://127.0.0.1:8000
```

One process serves the API and the UI (no build step). Screens: landing, agent console (one request, batch, your own data; live over WebSocket), analytics, cases, campaigns, experiments, evaluation. Design: [DESIGN.md](DESIGN.md). With `--host 0.0.0.0`, set `ADMIN_TOKEN` first, or batch runs and model calls stay disabled. Rules-only single cases and sandbox verdicts stay open, rate limited per client.

## How a case is solved

request → regex reader + LLM reader → merge (quote, number, ID and wording checks) → evidence at the cutoff →
creative rules (catalog, then vision) → gates and solver → comparisons, creative advice, evidence → writer
(number-checked) → optional reviewer (`--reviewer`, one re-solve) → contract validator.

## Comparisons

A completed A/B test is reported with each arm's spend, qualifying outcomes and secondary counts. A change is credited
only when the ad catalog and playback windows show exactly one difference.

## Evaluator

`evaluation/main.py` re-checks every row with its own SQL: eligibility, scope cap, ad limit, budget, secondary limit,
cited records (exist, visible at the cutoff, from this case), recomputed metrics, comparison support. It does **not**
judge creative placement rules or the quality of the prose.

## Cost and nondeterminism

`evaluation/usage_report.md` gives tokens and cost for the run behind `output.csv`. LLM calls use temperature 0 and a
disk cache (`code/.cache/llm`), so reruns repeat the same answers. A cold cache can give different wording and, for
creative rules judged by vision, different verdicts.

## Known limits

- Vision verdicts are model judgements; they can be wrong and should be spot-checked.
- Free-tier rate limits make a full 500-case LLM run take far more than one sitting.
- Family handling is driven by the constraints read from each question, not by 23 separate policy modules.
- The note-interpreter node is not implemented: every note in the shipped data is classified by rules.

## Artwork rules and token use

Signed artwork rules are judged once and stored in `app/creative/verdicts.json` (two vision models, a third on disagreement, variants of one rule compared side by side). Runs reuse the file, so they spend no vision tokens. To check rules that are not stored yet:

```bash
python -m app.creative.library build
```

The constraint reader calls a model only when the request has numbers the regex reader cannot account for. `LLM_WRITER=false` (default) keeps the template rationale.

## Local testing through OpenCode

Set `OPENCODE_ENABLED=true` to add the `opencode` CLI as the last fallback, or also `LLM_PROVIDER=opencode` to try it first. It uses the CLI's own login, so no key goes in `.env`. `OPENCODE_MODEL` picks the model and `OPENCODE_MAX_CALLS` caps calls per process. Each call runs in an empty temporary directory with every tool denied. Free models may keep or train on what they receive. Turn it off in production.
