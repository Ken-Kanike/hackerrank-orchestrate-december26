# UI design

Theme: "amber signal", after the supplied landing-page reference. Warm near-black, orange and amber light, glass cards, large uppercase headlines. Light theme: warm paper with the same accents.

The reference's artwork is not copied. The 3D element is our own: a canvas sphere of evidence points with glowing orbit bands.

## Architecture

```
browser (ES modules, no build step)          one FastAPI process
  app.js     router and pages        REST    /api/cases, /published, /sandbox, /runs
  home.js    landing, 3D scene       WS      /api/ws/plan, /api/ws/runs/{id}
  flow.js    node canvas (n8n style)          |
  engine.js  live execution                  graph engine, data repository, optional LLM
  record.js  plan and trace rendering
  ui.js      DOM and component helpers
```

## Screens

| Route | Purpose |
| --- | --- |
| `#/home` | Landing: headline, 3D scene, live figures, how it works, system architecture |
| `#/overview` | Dashboard figures and charts |
| `#/cases`, `#/case/{id}` | 500 submitted plans, evidence, gates, media, trace |
| `#/workflow/{id}` | Agent canvas: drag, pan, zoom, execute, inspect each node, activity feed |
| `#/sandbox/{id}` | Custom request and evidence, CSV and JSON upload, export |
| `#/runs` | Batch runs with live progress, case list upload |
| `#/evaluation` | Verdicts and cost |

## Components (shadcn-style, hand written)

Tokens in `styles.css`; pill and ghost buttons, badges, cards with pointer spotlight, inputs, segmented theme switch (dark, light, system), tables, drop zone, side inspector, toast.
