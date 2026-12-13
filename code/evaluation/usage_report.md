# Token usage and cost

Run that produced output.csv: `run_20261213T100735_a52bab`.

- Requests in the run: 500
- Model calls: 0 (1 answers served from the disk cache)
- Input tokens: 0; output tokens: 0; total: 0
- Average tokens per request: 0.00
- Estimated total cost: USD 0.0000; per request: USD 0.000000

Per model, at list prices:

| Model | Provider | Calls | Cache hits | Input | Output | USD |
| --- | --- | --- | --- | --- | --- | --- |
| openai/gpt-oss-120b | groq | 0 | 1 | 0 | 0 | 0.0000 |

Cached answers cost nothing on reruns; a cold-cache run costs the totals of the first run.

## One-time artwork checks

Signed artwork rules were judged once by vision models and stored in `app/creative/verdicts.json`; runs reuse them. That preparation, including reruns during development, made 261 calls: 815933 input tokens, 210049 output tokens, USD 0.1546 at list prices (unpriced models not included). The calls ran on free-tier keys.
