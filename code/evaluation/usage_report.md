# Token usage and cost

Run that produced output.csv: `run_20261213T112008_788e39`.

- Requests in the run: 500
- Model calls: 0 (0 answers served from the disk cache)
- Input tokens: 0; output tokens: 0; total: 0
- Average tokens per request: 0.00
- Estimated total cost: USD 0.0000; per request: USD 0.000000

This run made **no model calls** (LLM_MODE=off): 0 input tokens, 0 output tokens, USD 0.

## One-time artwork checks

Signed artwork rules were judged once by vision models and stored in `app/creative/verdicts.json`; runs reuse them. That preparation, including reruns during development, made 261 calls: 815933 input tokens, 210049 output tokens, USD 0.1546 at list prices (unpriced models not included). The calls ran on free-tier keys.
