# Allocation Desk: campaign allocation agent

For each marketing request the agent gathers the evidence visible at the cutoff (`as_of`), applies the client's limits, splits the budget, and writes one row of `output.csv` with its citations. Code computes every number. A model reads the question, looks at creatives and can write prose; each answer is checked.

## Setup

Needs Python 3.12+. This folder sits beside the challenge's `dataset/` folder:

```text
<checkout>/
  dataset/     challenge inputs (not in code.zip)
  code/        this folder (the contents of code.zip)
  output.csv   written by the run
```

```bash
python -m venv code/.venv
code/.venv/Scripts/python -m pip install -r code/requirements.txt   # Linux/macOS: code/.venv/bin/python
```

API keys are optional. To use models, copy `code/.env.example` to `code/.env` and set `GROQ_API_KEYS` / `GEMINI_API_KEYS` (comma-separated; a rate-limited key cools down and the next is used).

On the web app, visitors can use their own keys instead (**API keys** page): encrypted in the browser with a passcode, sent per run, never stored or logged by the server.

## Reproduce output.csv

One command, from the checkout root:

```bash
code/.venv/Scripts/python code/main.py
```

It starts the API in-process, runs all 500 requests through it, checks the output contract and writes `output.csv`. Add `--llm-mode off` to force the deterministic path. With or without keys, the current code produces the same file (verified in a clean environment).

## Evaluate

```bash
code/.venv/Scripts/python code/evaluation/main.py   # writes evaluation/evaluation.md and usage_report.md
```

The evaluator does not import the decision engine. It re-reads the raw data with its own SQL and arithmetic and checks, per case:

- **Evidence:** every cited record exists, was published by the cutoff and belongs to this case.
- **Reasoning:** metrics recomputed from the reports match; analyzed tests match their records; proposed tests have a decision rule and a consistent cost and budget check.
- **Decision:** allocations plus unallocated equal the budget; scope eligibility, scope cap, ad limit, secondary limit and signed artwork rules hold; no qualifying placement is left unfunded without cause.

PASS means all checks held, WARN needs a human look, FAIL breaks a rule. It does **not** judge the quality of the prose.

`usage_report.md` uses token counts from the run ledger (`.cache/usage.jsonl`). `traces/<case_id>.jsonl` records every step of each scored case.

## How comparisons are used

A completed A/B test is reported with each arm's spend, qualifying outcomes and secondary counts, from records published by the cutoff. A creative element gets credit only when the catalog and playback windows show exactly one difference between the arms; otherwise the result compares the whole ads. When evidence is missing, the agent proposes a test: arms, what changes, what stays fixed, the switch rule and, when the request gives prices, its cost against the money left.

## How a case is solved

request → rule reader + model reader → merge (quote, number, ID and wording checks) → evidence at the cutoff → creative rules (catalog, then vision) → gates and solver → comparisons, creative advice, evidence → rationale (number-checked) → optional reviewer (`--reviewer`, one re-solve) → contract validator

## Models, cost and nondeterminism

| Role | Model | When it runs |
| --- | --- | --- |
| Reader | `openai/gpt-oss-120b` | only when a request has numbers the rule reader cannot account for (4 of 537) |
| Writer | `openai/gpt-oss-20b` | only with `LLM_WRITER=true`; off by default |
| Vision | `qwen/qwen3.8-27b`, Gemini | only for artwork rules not already stored |

- Signed artwork rules were judged once and stored in `app/creative/verdicts.json`; runs spend no vision tokens. To check new ones: `python -m app.creative.library build` (in `code/`).
- Model calls use temperature 0 and a disk cache. A cold cache can change wording, and for new creative rules, a verdict.
- The final run made 0 model calls; see `evaluation/usage_report.md`, which also reports the one-time artwork preparation.

## Web UI

```bash
code/.venv/Scripts/python code/serve.py   # http://127.0.0.1:8000
```

One process serves the API and the UI (no build step). Screens: home, agent console (one request, batch, your own data; live over WebSocket), analytics, cases, campaigns, experiments, evaluation, API keys. Design notes: [DESIGN.md](DESIGN.md). With `--host 0.0.0.0`, set `ADMIN_TOKEN` first, or batch runs and model calls stay disabled.

## Docker and Render

Run from the repository root (the image needs `dataset/`):

```bash
docker build -f code/Dockerfile -t allocation-desk .
docker run -p 8000:8000 allocation-desk                        # add --env-file code/.env for model keys
```

The build rebuilds `output.csv` and the traces with the deterministic path, so the container shows the published results without keys. `render.yaml` (repository root) describes a free Render web service:

```bash
render login && render workspace set
render blueprints validate ./render.yaml
```

Create the service once from the Render dashboard (**New > Blueprint**, pick this repository), which reads `render.yaml`. Later deploys: `render deploys create <service-id> --wait`. Set the keys as secrets in the dashboard; `ADMIN_TOKEN` is generated there and unlocks batch runs and model calls. The free plan sleeps after 15 idle minutes and loses new run results on restart.

## Tests

```bash
code/.venv/Scripts/python -m pip install -r code/requirements-dev.txt
cd code
.venv/Scripts/python -m pytest -q          # RUN_LIVE=1 adds tests that spend model quota
.venv/Scripts/python -m ruff check app audit main.py serve.py tests evaluation
.venv/Scripts/python audit/verify.py       # checks analysis.md claims against the data
```

## Other options

```bash
python code/main.py --resume RUN_ID                       # redo only unfinished or degraded cases
python code/main.py --cases case_1,case_2 --out some.csv  # partial run
```

Set `OPENCODE_ENABLED=true` to add the `opencode` CLI as a last fallback for local testing (all tools denied, call cap `OPENCODE_MAX_CALLS`). Free models may keep what they receive; leave it off in production.

## Known limits

- Vision verdicts are model judgements and have not been reviewed by a person.
- The 500 scored cases have no answer key: PASS means limits and evidence hold, not that the choice is proven best.
- Question families share one set of gates and a solver; there are not 23 separate policies.
- Free-tier rate limits prevent a full 500-case run with every model step in one sitting.
