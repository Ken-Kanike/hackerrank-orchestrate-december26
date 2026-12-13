# Token usage and cost

Run that produced output.csv: `run_20261213T081830_039eba`.

Total: 0 calls, 1 cache hits, 0 input tokens, 0 output tokens, USD 0.0000 at list prices.

| Model | Provider | Calls | Cache hits | Input | Output | USD |
| --- | --- | --- | --- | --- | --- | --- |
| openai/gpt-oss-120b | groq | 0 | 1 | 0 | 0 | 0.0000 |

Cached answers cost nothing on reruns; a cold-cache run costs the totals of the first run.

## One-time artwork checks

Signed artwork rules were judged once by vision models and stored in `app/creative/verdicts.json`; runs reuse them. That preparation, including reruns during development, made 244 calls: 767638 input tokens, 204597 output tokens, USD 0.1546 at list prices (unpriced models not included). The calls ran on free-tier keys.
