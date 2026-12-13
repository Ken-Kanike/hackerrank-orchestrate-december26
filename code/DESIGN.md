# UI design

Theme: dark only. Warm graphite with one green accent, hairline borders, Manrope type.

## Architecture

```
browser (ES modules, no build step)           one FastAPI process
  app.js     router, console tabs, cases      REST  /api/cases, /published, /insights, /campaigns, /sandbox, /runs
  home.js    landing, arc hero (scene.js)    WS    /api/ws/plan, /api/ws/runs/{id}
  hub.js     agent chip and its modules
  engine.js  live run, validation, confirmation
  pages.js   analytics, campaigns, experiments, evaluation
  vault.js   encrypted API keys  keys.js  their page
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
| `#/keys` | A visitor's own model keys |

## Third-party pieces

ECharts (Apache-2.0), Lucide (ISC), Spline runtime, Manrope (OFL), all served from `vendor/`. The landing page hero is the rendered image of an Eternal ARC Spline 2D frame (`vendor/arc.jpg`); a cursor glow and a press-to-green tint are CSS overlays. `web/motion.js` warps that image in WebGL to reproduce the ring and light motion of the frame. `web/reveal.js` adds the scroll entrances and counters below the hero. A 3D scene URL in `web/scene.js` would replace it. No React, shadcn or 21st.dev code is included.
