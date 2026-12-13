# UI design

Theme: warm near-black with one amber accent, hairline borders, Space Grotesk headings and Inter text. Light theme: warm paper.

## Architecture

```
browser (ES modules, no build step)           one FastAPI process
  app.js     router, console tabs, cases      REST  /api/cases, /published, /insights, /campaigns, /sandbox, /runs
  home.js    landing, Spline 3D scene         WS    /api/ws/plan, /api/ws/runs/{id}
  hub.js     agent chip and its modules
  engine.js  live run, validation, confirmation
  pages.js   analytics, campaigns, experiments, evaluation
  charts.js  ECharts wrapper          record.js  plan and trace        ui.js  helpers
  vendor/    echarts, lucide, spline runtime, fonts
```

## Screens

The problem statement requires no UI. Each screen maps to a part of it.

| Route | Problem-statement part |
| --- | --- |
| `#/home` | Introduction |
| `#/console/case`, `/batch`, `/custom` | The agent: task in, work shown, plan out, validated and confirmed |
| `#/analytics` | Where the next dollar goes, across all requests |
| `#/cases`, `#/cases/{id}` | Required output, evidence and trace per request |
| `#/campaigns` | Brief retrieval and creative inspection |
| `#/experiments` | Completed comparisons and proposed A/B tests |
| `#/evaluation` | Evaluator verdicts, token usage and cost |

## Third-party pieces

ECharts (Apache-2.0), Lucide (ISC), Spline runtime, Inter and Space Grotesk (OFL), all served from `vendor/`. The 3D robot is the public Spline scene used by 21st.dev's "Spline Scene" component; it loads from prod.spline.design, so it needs a network connection. No React, shadcn or 21st.dev code is included.
