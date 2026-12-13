# Allocation Desk: a campaign budget agent that shows its proof

![Allocation Desk home page](docs/images/home.jpg)

**Allocation Desk decides where a client's next advertising dollar should go, and shows the evidence for every number.** It reads a client's question, gathers only the reports published by the decision date, checks each placement against the client's limits and creative rules, splits the budget, and records why. Money without enough evidence stays unallocated.

Built for [HackerRank Orchestrate, December 2026](problem_statement.md): 500 scored requests across 30 client campaigns.

| Result (final run) | Value |
| --- | --- |
| Independent evaluator | **499 PASS, 1 WARN, 0 FAIL** of 500 |
| Worked samples, allocations | **37 / 37** |
| Worked samples, metric values / limit flags | **540 / 540** and **270 / 270** |
| Budget funded / held back | $63,204 / $6,932 of $70,136 |
| Automated tests | 204 passed, plus 3 live model tests |
| Model tokens in the final run | 0 (one cached answer) |

![The agent working on a request](docs/images/agent-done.jpg)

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
