# Token usage and cost

Run that produced output.csv: `run_20261213T075341_3c8df6`.

This run made **no model calls** (LLM_MODE=off): 0 input tokens, 0 output tokens, USD 0.

## One-time artwork checks

Signed artwork rules were judged once by vision models and stored in `app/creative/verdicts.json`; runs reuse them. That preparation, including reruns during development, made 209 calls: 671636 input tokens, 193733 output tokens, USD 0.1546 at list prices (unpriced models not included). The calls ran on free-tier keys.
