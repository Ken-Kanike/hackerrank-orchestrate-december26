<p align="center"><img src="code/app/web/logo.svg" alt="Allocation Desk logo" width="180"></p>

# Allocation Desk: a campaign budget agent that shows its proof

![Allocation Desk home page](docs/images/home.jpg)

## 🔗 Live website: <https://allocation-desk-ne6g.onrender.com>

Free hosting: the first visit after a quiet spell takes about a minute. To try the model steps, add your own key under **API keys**.

**Allocation Desk decides where a client's next advertising dollar should go, and shows the evidence for every number.** It reads a client's question, gathers only the reports published by the decision date, checks each placement against the client's limits and creative rules, splits the budget, and records why. Money without enough evidence stays unallocated.

Built for [HackerRank Orchestrate, December 2026](problem_statement.md): 500 scored requests across 30 client campaigns.

| Result (final run) | Value |
| --- | --- |
| Independent evaluator | **499 PASS, 1 WARN, 0 FAIL** of 500 |
| Worked samples, allocations | **37 / 37** |
| Worked samples, metric values / limit flags | **540 / 540** and **270 / 270** |
| Budget funded / held back | $63,204 / $6,932 of $70,136 |
| Automated tests | 218 passed, plus 3 live model tests |
| Model tokens in the final run | 0 |

![The agent working on a request](docs/images/agent-done.jpg)

## Features

**The agent**

- Reads the client's question and campaign brief, including extra constraints written in plain text.
- Uses only reports published on or before the request's cutoff, and counts the later ones it ignored.
- Gates every ad and placement on eligibility, scope cap, ad limit, secondary limit and signed artwork rules.
- Splits the budget best performer first; also handles whole blocks, reservations and fixed bundles.
- Leaves unsupported money unallocated and says why.
- Reports completed A/B tests arm by arm, and credits one creative element only when the arms differ in that element alone.
- Proposes new tests with arms, fixed conditions, a switch rule, cost and budget fit.
- States forecasts for block and reservation bookings, and best and worst-case rates when reviews are unresolved.
- Recommends what to keep, edit or make, citing the timestamp, image detail or line of copy.

**Proof**

- Every number is computed by code; model answers are checked against quotes, numbers and IDs.
- A separate evaluator with its own SQL gives one verdict per case.
- A trace per case records all 18 steps.

**Plain answers**

- Every case gets an answer in everyday words: where to invest, where not to, root cause, cost and profit per outcome, precautions, references and next steps.
- With your own key, a model rewrites it as a conversational answer; if it states a number the evidence lacks, it is discarded.
- What-would-change-this-plan figures, sample-size ranges and old-evidence warnings.
- What-if sliders for budget and limit, a printable client report (PDF) and a human review page for artwork verdicts.

**The web app**

- Agent console: watch a request run live, check five validations, approve and download the plan.
- Batch runs with progress, and a sandbox to edit a case or upload your own placements (CSV or JSON).
- Analytics, case browser, campaigns and creatives, experiments, evaluation.
- Demo data in one click for the batch and custom panels, built from the released dataset.
- **API key vault:** bring your own Groq or Gemini key (below).

## Your own API keys

The site owner's keys are never shared with visitors. Open **API keys**, enter a Groq or Gemini key and a passcode of at least 8 characters, then pick **Rules + AI, my keys** in the agent console.

![API keys page](docs/images/keys.jpg)

- The keys are encrypted in your browser (AES-256-GCM, PBKDF2 with 600,000 rounds) and only the encrypted form is stored.
- Unlocked keys stay in memory and lock after 15 idle minutes or a reload. You can test, lock or delete them.
- For a run they are sent over HTTPS, used by that run alone, and never stored, logged or cached by the server.
- Your own browser's network tab shows your own key, as with any web app. No one else's key reaches the browser.
- API responses are not cached, security headers are set and the admin token is held in memory only.

## The idea

**Code computes every number. A model only reads, looks and words, and each of its answers is checked.**

| Question | Who answers |
| --- | --- |
| Money, rates, caps, gates, allocations | Code |
| Extra constraints hidden in the question | Model proposes; code verifies quote, number, ID and wording |
| Does the artwork meet a placement rule? | Vision models, judged once and stored |
| Rationale wording (optional) | Model writes; code rejects any number it cannot trace |
| Is the plan right? | A separate evaluator with its own SQL |

## Architecture

```mermaid
flowchart TB
    subgraph Clients
        UI["Web UI (vanilla JS, no build step)"]
        CLI["code/main.py"]
    end
    subgraph Server["FastAPI server"]
        API["REST + SSE + WebSocket<br/>auth, rate limit, CSP"]
        RM["Run manager<br/>8 cases at once, resume, cancel"]
    end
    subgraph Engine["Agent engine"]
        G["Node graph, 18 steps<br/>timeouts, fallback, JSONL trace"]
    end
    DATA[("9 SQLite tables, CSVs,<br/>30 briefs, media")]
    AI["AI layer (optional)<br/>key pool, cache, usage ledger"]
    LLM["Groq / Gemini"]
    OUT["output.csv + traces"]
    EVAL["Evaluator<br/>independent SQL"]

    UI --> API
    CLI --> API
    API --> RM --> G
    G --> DATA
    G --> AI --> LLM
    RM --> OUT --> EVAL
    DATA --> EVAL
```

## How one request is solved

```mermaid
flowchart LR
    A[Load request<br/>and brief] --> B[Route question<br/>family]
    B --> C[Read constraints<br/>rules + model]
    C --> D[Gather evidence<br/>up to the cutoff]
    D --> E[Check creatives]
    E --> F{Gates}
    F -->|passes| G[Allocate within caps]
    F -->|fails| H[Hold the money back]
    G --> I[Comparisons, creative<br/>advice, evidence]
    H --> I
    I --> J[Write rationale] --> K[Validate contract] --> L[(Row + trace)]
```

## Watching a live run

```mermaid
sequenceDiagram
    actor User
    participant UI as Agent console
    participant API as FastAPI (WebSocket)
    participant Agent as Engine
    participant Data
    participant Model
    User->>UI: Pick a request, press Run agent
    UI->>API: open /api/ws/plan
    API->>Agent: solve the case
    loop each of 18 steps
        Agent->>Data: lookups at the cutoff
        opt model step needed
            Agent->>Model: ask, then verify the answer
        end
        Agent-->>UI: step, lookups, tokens, timing
    end
    Agent-->>UI: plan and evaluator verdict
    User->>UI: review checks, approve, download
```

## Screens

| | |
| --- | --- |
| ![Home, green state](docs/images/home-green.jpg) Home: click the arc to turn it green | ![Home sections](docs/images/home-sections.jpg) Results with live counters |
| ![Agent running](docs/images/agent-running.jpg) Agent console, mid-run | ![Analytics](docs/images/analytics.jpg) Analytics: where the budget went |
| ![Case detail](docs/images/cases-case_36.jpg) One case: allocation and evidence | ![Cases](docs/images/cases.jpg) All 500 cases with filters |
| ![Campaigns](docs/images/campaigns.jpg) Campaigns and creatives | ![Experiments](docs/images/experiments.jpg) Completed and proposed tests |
| ![Evaluation](docs/images/evaluation.jpg) Evaluator verdicts and token use | ![Console](docs/images/console.jpg) One request, batch, or your own data |

## Run it

From the repository root, with Python 3.12 or newer:

```bash
python -m venv code/.venv
code/.venv/Scripts/python -m pip install -r code/requirements.txt   # Linux/macOS: code/.venv/bin/python
code/.venv/Scripts/python code/serve.py                             # web app on http://127.0.0.1:8000
code/.venv/Scripts/python code/main.py                              # regenerate output.csv (500 rows)
code/.venv/Scripts/python code/evaluation/main.py                   # regenerate both reports
```

No API key is needed: without keys the run is deterministic and reproduces the submitted `output.csv` byte for byte. Keys (`code/.env`, see `code/.env.example`) add the model steps.

## Repository

| Path | Contents |
| --- | --- |
| [`code/`](code/) | Agent, server, web UI, evaluator, tests. [Solution README](code/README.md) |
| [`code/evaluation/`](code/evaluation/) | [`evaluation.md`](code/evaluation/evaluation.md), [`usage_report.md`](code/evaluation/usage_report.md) |
| [`REPORT.md`](REPORT.md) | Full project report: scores, tests, limits, submission readiness |
| [`analysis.md`](analysis.md) | Data analysis; every claim is checked by `code/audit/verify.py` |
| [`plan.md`](plan.md) | Build plan, checklist and issue log |
| [`dataset/`](dataset/) | Challenge inputs (synthetic), unchanged |

Challenge rules: [problem statement](problem_statement.md), [submission guide](SUBMISSION.md), [agent trace instructions](agent_trace_instructions.md).

## License

[MIT](LICENSE) © 2026 [Junaid Shaikh](https://github.com/Ken-Kanike). The challenge dataset and documents are HackerRank's and are not covered.
