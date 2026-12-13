# Analysis: "Are the Campaigns Working?" (HackerRank Orchestrate, December 2026)

This file explains the whole challenge. It covers the task, every input file and column, how a correct answer is built, the question types, the data traps, the runtime edge cases, the scope and the limits. It is the input for a later `plan.md`.

- Written: 2026-12-12. Source of truth: the files in this repo, linked in each section.
- Every number below was measured with Python on the supplied files, unless the text marks it as an interpretation.
- "Derived" means that I computed the expected answer from the data. No official answer key exists for scored cases.

---

## Contents

1. [TL;DR](#1-tldr)
2. [The problem in plain words](#2-the-problem-in-plain-words)
3. [What must be delivered](#3-what-must-be-delivered-mandatory)
4. [Data map and join keys](#4-data-map-and-join-keys)
5. [File-by-file reference (every column)](#5-file-by-file-reference)
6. [How a correct plan is computed](#6-how-a-correct-plan-is-computed-reverse-engineered-from-the-samples)
7. [Question families in the 500 scored requests](#7-question-families-in-the-500-scored-requests)
8. [Data issues, outliers and quirks](#8-data-issues-outliers-and-quirks)
9. [Hidden traps and runtime edge cases](#9-hidden-traps-and-runtime-edge-cases)
10. [Output contract details and format pitfalls](#10-output-contract-details-and-format-pitfalls)
11. [Evaluator requirements](#11-evaluator-requirements)
12. [Scope: mandatory, optional, out of scope, limits](#12-scope-mandatory-optional-out-of-scope-limits)
13. [Considerations for the AI engine](#13-considerations-for-the-ai-engine-input-for-planmd)
14. [Extra feature ideas](#14-extra-feature-ideas-after-the-core-works)
15. [Open questions and ambiguities](#15-open-questions-and-ambiguities)
16. [Appendix: worked examples from scored cases](#16-appendix-worked-examples-from-scored-cases)

---

## 1. TL;DR

- **Task.** For each of 500 marketing requests, decide which ads to fund, in which placement (scope), and how many USD. Then report metrics, creative advice, A/B findings or proposals, citations and a short rationale. Source: [problem_statement.md](problem_statement.md).
- **Output.** One row per request in `output.csv` at the repo root. It has 8 columns, and 5 of them hold JSON arrays. Source: [problem_statement.md#required-output](problem_statement.md#required-output), [dataset/output_json.md](dataset/output_json.md).
- **Also required.** An evaluator with one verdict per scored case, a token and cost report, scored agent traces, and a development log with session traces. Source: [SUBMISSION.md](SUBMISSION.md), [AGENTS.md](AGENTS.md).
- **Core logic is mostly arithmetic and rules.** Filter eligible scopes, take the evidence visible at `as_of`, compute the primary metric and the secondary rate, drop ads that fail the limit, then fill caps greedily from the best ad.
- **The hard part is reading.** Each question adds case-specific rules: shared caps, contribution terms, block prices, audit floors, test prices, minimum sample sizes, "use delivery_X as reference" and conditional notes. Several facts exist only in the question text. Creative checks need image and video inspection.
- **The data is full of deliberate traps.** Examples: reports published after the cutoff, superseded snapshots and limits, future-effective limits, ineligible look-alike scopes, "dashboard" and "planning deck" distractor rows, renamed metrics, peer ads with the same event names, and pairs of cases that differ in one detail.
- **Design consequence.** A hybrid fits best. Deterministic code handles retrieval, cutoff filtering, math, caps and validation. An LLM handles the question rules, creative inspection, comparison write-ups and wording. A pure regex approach cannot read the questions. A pure LLM approach will make arithmetic and cutoff mistakes.

---

## 2. The problem in plain words

An agency runs ads for **30 client campaigns**. Each request is one budget decision for one client on one date:

- **Budget.** "We have $X to spend now." Column `budget_usd`.
- **Goal (primary metric).** For example, the lowest cost per qualifying outcome. Column `objective`.
- **Guardrail (secondary metric).** A rate that must stay under (or over) a limit, such as returns ≤ 8%. Columns `secondary_*`.
- **Cutoff.** Only evidence available on or before `as_of` may be used. Column `as_of`.

The agent must:

1. Find the eligible placements (scopes) for this request and their spend caps.
2. Find each ad's historical deliveries there and the outcome and secondary reports for each delivery.
3. Compute the metrics from the right records and check the guardrail.
4. Fund the best qualifying ad and placement pairs, within the caps and the budget. **Leave unsupported money unallocated.**
5. When the request asks, inspect the creative (copy, image, video), interpret a completed A/B test, or propose a new test with costs and timing.
6. Cite every source ID it relied on.

Terms used in this file:

| Term | Meaning |
| --- | --- |
| Scope | One placement and audience slice: country, region, audience, platform, channel, device, OS, language, age band. It belongs to one case and has `eligible` and `max_spend_usd`. |
| Delivery | One historical run of one ad in one scope on one date, with impressions, clicks and spend. |
| Funnel event | An intermediate step, such as a click, install or order started. It is not the client's goal. |
| Outcome event | The qualifying result, which is the request's `success_event`. |
| Secondary metric | A guardrail rate, numerator ÷ denominator, from `secondary_reports`. |
| Peer ad | A competitor or analog brand ad (`ad_source='peer'`). Use it for ideas only, and as a benchmark only when comparable. |

---

## 3. What must be delivered (mandatory)

Sources: [problem_statement.md](problem_statement.md), [README.md](README.md), [SUBMISSION.md](SUBMISSION.md), [AGENTS.md](AGENTS.md), [agent_trace_instructions.md](agent_trace_instructions.md).

| Artifact | Must contain | Notes |
| --- | --- | --- |
| `output.csv` (repo root) | Exact header `case_id,allocations_json,unallocated_budget_usd,decision_metrics_json,creative_recommendations_json,comparisons_json,evidence_refs_json,rationale`. Exactly 500 data rows, one per scored `case_id`. | UTF-8, **LF line endings**, compact single-line JSON. Generate it with the solution and **never edit it by hand**. If it is wrong, fix the code and rerun. |
| `code.zip` | Agent, tools, evaluator, prompts, dependency manifest, config template (no secrets), solution README with setup and **one command** to reproduce `output.csv`, **scored agent traces**, `evaluation/evaluation.md`, `evaluation/usage_report.md`. | Zip the *contents* of `code/` so `evaluation/` sits at the zip root. Exclude the dataset, venvs, caches, `.git` and generated submissions. No nested zip. |
| `evaluation/evaluation.md` | **One verdict per scored case_id (500)**, each with a reason and the relevant steps. Checks cover evidence, reasoning and decision. | Must come from running the evaluator on the full scored run. |
| `evaluation/usage_report.md` | Providers and models, call count, input and output tokens, totals, average per request, estimated total cost and cost per request, plus per-model breakdowns. | Must describe the **same run** that produced the submitted `output.csv`. |
| `chat_transcript.zip` | `log.txt` and `agent-trace.zip` at the root. | `log.txt` is append-only, UTF-8 and LF, with the format in [AGENTS.md](AGENTS.md#development-transcript). |
| README explanation | How the agent uses comparisons, how the evaluator reviews decisions, nondeterminism and model costs. | Required in [SUBMISSION.md](SUBMISSION.md#code-zip). |

Starter files are empty: [code/main.py](code/main.py), [code/evaluation/main.py](code/evaluation/main.py), [code/evaluation/evaluation.md](code/evaluation/evaluation.md), [code/evaluation/usage_report.md](code/evaluation/usage_report.md). The README run command is `python3 code/main.py`.

**How scoring works** ([README.md#evaluation](README.md#evaluation)): eligible ads and placements, reconciliation to the budget, support for the objective and the secondary limit, and whether the metrics, creative advice, comparisons, citations and rationale follow from the evidence available by `as_of`.

---

## 4. Data map and join keys

```mermaid
erDiagram
    MARKETING_REQUESTS ||--o{ CASE_SCOPES : "case_id"
    MARKETING_REQUESTS }o--|| CAMPAIGN_BRIEF : "campaign_id"
    CASE_SCOPES ||--o{ DELIVERY_REPORT : "scope_id"
    CASE_SCOPES ||--o{ AD_LIMITS : "scope_id"
    ADS ||--o{ DELIVERY_REPORT : "ad_id"
    ADS ||--o{ AD_LIMITS : "ad_id"
    ADS }o--|| CAMPAIGN_BRIEF : "campaign_id"
    DELIVERY_REPORT ||--o{ OUTCOME_REPORTS : "delivery_id"
    DELIVERY_REPORT ||--o{ SECONDARY_REPORTS : "delivery_id"
    DELIVERY_REPORT ||--o{ AB_TESTS : "delivery_id"
    DELIVERY_REPORT ||--o{ VIDEO_SEGMENT_METRICS : "delivery_id"
    ADS ||--o| MEDIA_FILES : "media_path"
```

Retrieval path for one request:

```text
request.case_id ──► case_scopes (scope_id, eligible, max_spend_usd)
request.campaign_id ──► campaign_briefs/<brand>.md
scope_id ──► delivery_report (delivery_id, ad_id, spend, impressions…)
          └► ad_limits (per scope+ad caps, dated)
delivery_id ──► outcome_reports  (funnel + outcome counts, dated snapshots)
            ├► secondary_reports (numerator/denominator, dated)
            ├► ab_tests          (arm assignment, what changed / held fixed)
            └► video_segment_metrics (timestamped playback + CTA clicks)
ad_id ──► ads (copy, CTA, media_path) ──► dataset/media/…
"delivery_N" named in question ──► may be a PEER delivery on a peer scope (case_id NULL)
```

Integrity checks (all passed): no orphan foreign keys, every scored case has at least one scope, every delivery is dated on or before its case `as_of`, and every A/B and video segment row is reported on or before `as_of`. Problems are in the **meaning** of the data, not in its referential integrity.

---

## 5. File-by-file reference

### 5.1 [`marketing_requests.csv`](dataset/marketing_requests.csv): 500 scored requests (the input)

| Column | Meaning | Observed values |
| --- | --- | --- |
| `case_id` | Request ID. Join key to `case_scopes.case_id`. | `case_36`…`case_643`. Not contiguous, no duplicates, no overlap with the sample IDs. |
| `campaign_id` | Client campaign. Join key to the brief and `ads.campaign_id`. | 30 campaigns, 16–20 requests each. |
| `question` | Free-text request. **Contains extra rules and facts not in the DB.** | 187–1116 characters, median 325. **171 exact duplicate texts** (same text, different case evidence). |
| `as_of` | Evidence cutoff date. **Inclusive** (a report with `reported_on == as_of` is visible). | 2026-01-13 … 2026-12-20 |
| `decision_deadline` | When the booking must be decided. Matters for pending reports and test timing. | 2, 3 or 4 days after `as_of` (98 / 290 / 112 rows). |
| `budget_usd` | Money to allocate now. | 120–215, median 140, integers. |
| `objective` | Primary metric type. | `cost_per_outcome` 418, `net_value` 52, `max_confirmed_outcomes` 30. |
| `success_event` | Exact `outcome_reports.event` that counts. | 30 distinct, one per campaign. |
| `outcome_value_usd` | Value per outcome, for `net_value`. | Filled in only 36 rows (26 / 34 / 42). Otherwise the value is in the question or in an `ad_limits.reason`. |
| `incentive_cost_usd` | Per-outcome incentive to subtract, for `net_value`. | Filled in only 10 rows (0.55–3.00). |
| `secondary_metric` | Exact `secondary_reports.metric` to check. | 33 distinct. 5 are "share" metrics used with `>=`. |
| `secondary_operator` | `<=` (cap) or `>=` (floor). | `<=` 490, `>=` 10 |
| `secondary_limit_pct` | Limit in **percent** (0–100). | Caps 2–20. Floors 75–95. |

### 5.2 [`sample_marketing_requests.csv`](dataset/sample_marketing_requests.csv) and [`sample_output.csv`](dataset/sample_output.csv): 37 worked examples

- IDs are `case_01`…`case_35`, `case_636` and `case_637`. They have their own scopes in `case_scopes`.
- `budget_usd` and `secondary_limit_pct` are floats here (`180.0`), and `secondary_limit_pct` takes more values (4, 7, 9, 11, 13…). **Do not hard-code the scored value sets.**
- **Secondary metric names differ from the scored set** for the same campaign. Examples: sample `kit_request_rejection_rate` vs scored `kit_eligibility_rejection_rate`, and sample `two_channel_publish_success_rate (>=)` vs scored `two_channel_publication_failure_rate (<=)`. Always use the request's own `secondary_metric` string.
- `case_34` has **`budget_usd = 0`**. Its answer is `allocations=[]`, `unallocated=0`, plus a creative recommendation and a proposed test.
- The sample answers show the expected style (see [§6](#6-how-a-correct-plan-is-computed-reverse-engineered-from-the-samples) and [§10](#10-output-contract-details-and-format-pitfalls)).

### 5.3 [`campaign_briefs/`](dataset/campaign_briefs/): 30 short markdown briefs (about 18 lines each)

Each brief has a title, a `Campaign ID`, "What the campaign is about", **Success criteria** (primary metric definition, qualifying outcome rule, attribution windows), and **Budget** (campaign total, testing allowance, decision deadline rule). Example: [starbucks.md](dataset/campaign_briefs/starbucks.md).

- The brief's *total budget* (e.g. USD 580) is the campaign total. It is **not** the request budget. The request's `budget_usd` governs.
- Briefs hold metric conventions. Example from [postman.md](dataset/campaign_briefs/postman.md): "If the cohort has zero confirmed downloads, report its spend and zero downloads and leave the ratio blank." That means `value: null`.
- File names are brand slugs, not campaign IDs. Map them by parsing the `Campaign ID` line.

### 5.4 [`case_scopes.sqlite`](dataset/case_scopes.sqlite) table `case_scopes`: 1239 rows (placements)

| Column | Meaning | Notes |
| --- | --- | --- |
| `scope_id` | Placement ID. Used in the output `scope.scope_id`. | |
| `case_id` | Owning request. **NULL = peer scope** (45 rows). | Each case has 1–4 scopes (mostly 2). |
| `country`, `region` | Market. | 20 countries (US 897). Regions are often **duplicated across eligible and ineligible scopes**. |
| `audience` | Audience description. | Free text. Sometimes it holds the language preference ("Preferred language: Spanish"). |
| `platform`, `channel` | Where the ad runs. | Facebook, Instagram, LinkedIn, YouTube, Google Ads, Fanout (in-app prompts). |
| `device`, `os` | Device environment. | mobile, desktop, tablet. iOS, Android, web… |
| `language` | Audience language setting. | 25 values (`en-US`, `te-IN`, `mr-IN`, `es-US`…). **2 NULL.** |
| `age_band` | Age band. | **Mixed hyphen `-` and en-dash `–`** (e.g. `25-34` vs `25–44`). |
| `eligible` | 1 = bookable for this request, 0 = not. NULL for peer scopes. | 726 eligible, 468 ineligible. |
| `max_spend_usd` | Scope spend cap for this request. | NULL on all ineligible scopes. **80 eligible scopes have NULL cap** (73 scored cases). **29 eligible scopes have cap 0.** |

Per scored case: 344 cases have 1 eligible scope, 154 have 2, and 2 have 3. **66% of scored cases have deliveries on an ineligible scope.** These are the "stronger result you cannot book" trap.

### 5.5 [`ads.sqlite`](dataset/ads.sqlite) table `ads` and [`media/`](dataset/media/): 221 ads

| Column | Meaning | Notes |
| --- | --- | --- |
| `ad_id` | Ad variant ID. Used in the output as `ad_variant_id`. | |
| `campaign_id` | The **client** campaign it relates to. Peer ads also carry the client campaign ID they are relevant to. | |
| `ad_copy` | Primary text. | 3 NULL. Variants often **prepend a new first line with `\n`**. Fanout "ads" are newline storyboards. Some are in Telugu, Marathi or Spanish. Some contain emoji. |
| `cta` | Button label. | 18 NULL. Inconsistent casing (`Shop Now` / `Shop now`, `Learn More` / `Learn more`). |
| `media_path` | Relative path under `dataset/`. | **Empty string on 8 ads** (text-only ads, e.g. Starbucks `ad_12` "text only"). **Some cells hold several paths separated by newlines** (carousels: DailyObjects 8 images, CHAGEE 3). 121 jpg, 92 mp4. |
| `ad_source` | `campaign` (207) or `peer` (14). | Peer brands: Best Buy, Dunkin', Lindt, Google Pixel, Ford Pro UK, Meesho, New Balance, Square, Anker soundcore, Gong cha Vietnam. |
| `brand` | Display brand. | |

`ffmpeg` and `ffprobe` are not on PATH on this machine. Python has `cv2`, `imageio`, `moviepy` and `PIL`, which can extract video frames.

### 5.6 [`delivery_report.sqlite`](dataset/delivery_report.sqlite) table `delivery_report`: 2155 rows

| Column | Meaning | Notes |
| --- | --- | --- |
| `delivery_id` | One run of one ad in one scope. | Joins all the report tables. |
| `scope_id`, `ad_id` | Where and what. | 45 deliveries are on peer scopes. |
| `delivery_date` | Run date. | 211 rows in **2025**. 137 deliveries are more than 180 days before their case `as_of` (stale or archive evidence). |
| `impressions`, `clicks`, `interactions` | Engagement counts. | No zeros, clicks ≤ impressions, interactions ≥ clicks. CTR 0.6%–9.5%, median 2.9%. |
| `video_starts` | Video plays. | NULL for 1252 non-video deliveries. Equals `playbacks_at_start` of the first video segment. |
| `spend_usd` | Historical spend. | 36–4188, median 447. **Historical spend is usually far larger than the budget** (median 4.2× the request budget). It is the denominator for metrics, not a cap. |

**10 duplicate (scope, ad, date) rows.** These are A/B arms split into two deliveries (pool them), and one pair of identical numbers in two twin-case scopes (`delivery_2469` / `delivery_2473`, cases 638/639).

### 5.7 [`outcome_reports.sqlite`](dataset/outcome_reports.sqlite) table `outcome_reports`: 4571 rows

| Column | Meaning | Notes |
| --- | --- | --- |
| `report_id` | Citation ID (`outcome-report_N`). | |
| `delivery_id` | Delivery it measures. | Every delivery has at least one row. |
| `event` | Event name. | 82 distinct. The match against `success_event` must be exact. |
| `stage` | `funnel` (intermediate) or `outcome` (qualifying). | In client cases, every outcome-stage event equals the request's `success_event`. Every other event is funnel. |
| `count` | Count at that snapshot. | **NULL = pending** (62 rows). 0 = measured zero (40 rows). |
| `reported_on` | Publication date of the snapshot. | **54 rows are published after their case `as_of`. They must be ignored.** |
| `settles_on` | For pending rows, the date the value is expected. | Set only when `count` is NULL. |
| `measurement_definition` | Free-text note. **Often a trap.** | See the list below. |

Multiple snapshots per (delivery, event): 167 pairs, up to 3 snapshots. **Later snapshots can revise counts down** (e.g. 273 → 143, 140 → 70, 228 → 108). The rule is to take the latest snapshot with `reported_on ≤ as_of`. Notes override this rule when they say so.

Notes found in `measurement_definition` (counts across all rows):

| Note | Meaning for the agent |
| --- | --- |
| "Qualification review still open for this cohort." (60) | Pending snapshot. Use a later final snapshot if it is visible at `as_of`. |
| "Final unique qualifying outcomes after reconciliation." (60) | Authoritative count. |
| "Signed review replacing the cumulative snapshot. Exclusions include…" | Authoritative and replaces the earlier, larger count. **Only usable if `reported_on ≤ as_of`.** |
| "Dashboard placeholder. The signed qualifying outcome report controls the decision." (20) | Distractor event (`dashboard_display_count`). Never use it. |
| "Session denominator for this dashboard. The final day is incomplete." (19) | Partial-window distractor. |
| "Planning deck labels this result as ad_97 across two delivery records…" | Misattributed planning number (`planning_deck_credited_outcomes`). Verify against delivery-level data. |
| "Paid outbound clicks. Reporting window…" / "All counted interactions…" | Engagement-only metric. Not an outcome (common on peer and reference deliveries). |
| "Final attributed outcome for the randomized placement pilot. Deduplicated within the assignment roster…" (60) | A/B pilot final count. |
| "Peer campaign outcome. …" | A peer's own outcome definition. It is usually not comparable. |

### 5.8 [`secondary_reports.sqlite`](dataset/secondary_reports.sqlite) table `secondary_reports`: 2193 rows

| Column | Meaning | Notes |
| --- | --- | --- |
| `report_id` | Citation ID (`secondary-report_N`). | |
| `delivery_id` | Delivery. | 59 deliveries have no secondary report. |
| `metric` | Rate name. | 61 distinct. Includes **generic peer metrics** (`return_rate`, `late_fulfillment_rate`) and **audit share metrics** (`*_share_of_*`). |
| `numerator`, `denominator` | Counts. Rate = 100 × num ÷ den. | **NULL numerator = pending** (77 rows, denominator still known). No zero denominators. 8 rows have num = den (100%). |
| `window_days` | Review window. | Mostly 3 or 7. Also 2, 4, 5, 6, 8 (possible partial windows). |
| `reported_on`, `settles_on` | Snapshot date. Expected settle date if pending. | 71 rows are published after `as_of`. 76 (delivery, metric) pairs have several snapshots. |

**The denominator is the reviewed cohort, not the outcome count.** For example, the return rate uses `orders placed` (56) as the denominator while the qualifying outcome count is 20. Report the real numerator and denominator.

### 5.9 [`ad_limits.sqlite`](dataset/ad_limits.sqlite) table `ad_limits`: 792 rows

| Column | Meaning | Notes |
| --- | --- | --- |
| `limit_id` | Citation ID (`ad-limit_N`). | |
| `scope_id`, `ad_id` | The (placement, ad) pair it limits. | |
| `max_spend_usd` | Extra spend cap for that ad in that scope. | 0 = hard stop (21 rows). It can exceed the scope cap (22 rows). In that case the scope cap still binds. |
| `remaining_capacity` | Units capacity (stock or slots). | Only 18 rows. When it binds, spend ≈ capacity × cost per outcome (interpretation). |
| `effective_on` | Date the limit starts. | **68 rows take effect after they are reported** (future windows). |
| `reported_on` | Publication date. | |
| `reason` | Free text. **Holds rules.** | "Earlier provisional…", "Current signed…", "Next allocation window after the current booking closes", "Signed indivisible booking… No partial placement", "Signed account finance terms… Contribution is $9.20 per qualifying order…", "The creative names the other market's parlour", creative or production requirements. |

The same (scope, ad) pair has several limits in 194 groups. The rule is to use the **latest limit with `effective_on ≤ as_of` and `reported_on ≤ as_of`** that is not marked as superseded, provisional or "not approved". The reason text can override the dates.

### 5.10 [`ab_tests.sqlite`](dataset/ab_tests.sqlite) table `ab_tests`: 210 rows, 98 comparisons

| Column | Meaning | Notes |
| --- | --- | --- |
| `comparison_id` | `ab-test_N`. Cite it in `comparisons_json.comparison_id`. | All have 2 arms (`arm_01` control, `arm_02` treatment). |
| `arm_id`, `delivery_id` | Arm and delivery. | 14 arms span **2 deliveries** (pool them only if the roster notes allow it). |
| `assignment_method` | How subjects were assigned. | Randomized share, or "Account experiment export / Owner-signed pilot audit…" (30). The latter warn that "the traffic handoff also reports a CTA difference. Use the ad catalog and the delivery playback window to verify the treatment." |
| `changed_element` | What changed. | "Added an opening line" (96), language swap EN→Telugu, Marathi or Spanish (12), video → text only (2), image changed in **both** cup composition **and** flavor (2, so not isolated). |
| `held_fixed` | What stayed the same. | |
| `reported_on` | Report date. | All ≤ `as_of`. |

96 scored cases (19%) have an A/B test. **Credit a single element only when only that element changed**, and verify this against the `ads` rows (copy, CTA, media) of both arms.

### 5.11 [`video_segment_metrics.sqlite`](dataset/video_segment_metrics.sqlite) table `video_segment_metrics`: 594 rows, 270 deliveries

| Column | Meaning |
| --- | --- |
| `segment_report_id` | Citation ID (`video-segment_N`). |
| `delivery_id` | Delivery. |
| `segment_start_ms`, `segment_end_ms` | Window measured from the start of the **original linked video**. Segments are contiguous, with no gaps. |
| `playbacks_at_start`, `playbacks_at_end` | Viewers at the start and end of the window. Drop-off = start − end. |
| `cta_clicks` | CTA clicks during the window. Per-100 metric = 100 × cta_clicks ÷ playbacks_at_start. |
| `reported_on` | Date. |

Used for "open with the later scene" ideas. Sample `case_34`: the selector at 00:04–00:07.8 drew 29 clicks per 549 starts (5.28 per 100) vs 0.71 in the opening. Only 26 scored cases (5%) have segments.

### 5.12 [`output.csv`](dataset/output.csv) template and [`output_json.md`](dataset/output_json.md) field guide

See [§10](#10-output-contract-details-and-format-pitfalls).

---

## 6. How a correct plan is computed (reverse-engineered from the samples)

I checked these rules against all 37 [sample answers](dataset/sample_output.csv). They match every sample allocation.

### 6.1 Evidence selection (deterministic)

1. **Scopes.** `case_scopes WHERE case_id = request.case_id`. Book only `eligible = 1`. Ineligible scopes still appear in metrics and explanations ("why not").
2. **Deliveries.** All deliveries on those scopes. A delivery named in the question may sit on a peer or ineligible scope.
3. **Cutoff.** Drop any report with `reported_on > as_of`. `as_of` itself is inclusive.
4. **Snapshot choice.** For each (delivery, event or metric), take the latest visible snapshot. If it is pending (`count` or `numerator` NULL), the value is **pending**. A future settle date does not help today, even if it falls before the deadline (sample `case_01`: "report arrives Jun 8, a day late"; sample `case_13`: hold the spend).
5. **Event choice.** Use only `event == success_event` for outcomes and `metric == secondary_metric` for the guardrail. Ignore dashboard, planning-deck and click events.
6. **Limits.** For each (scope, ad), use the current applicable `ad_limits` row (see [§5.9](#59-ad_limitssqlite-table-ad_limits-792-rows)), plus any shared or extra caps stated in the question.

### 6.2 Metric formulas

| Objective | Primary value | Better is | Unit |
| --- | --- | --- | --- |
| `cost_per_outcome` | `spend_usd ÷ outcomes` (same delivery) | lower | USD |
| `max_confirmed_outcomes` | `outcomes` (or a projection for fixed blocks) | higher | count |
| `net_value` | `outcomes × (value − incentive) − spend` (interpretation; value comes from the column, the question or the `ad_limits.reason`) | higher (and must be > 0 when the question says so) | USD |
| Secondary | `100 × numerator ÷ denominator` | must satisfy `operator limit` (inclusive) | percent |

Zero outcomes give `cost_per_outcome` = undefined. Report `value: null` with status `unavailable`, and show the spend and `0` outcomes.

### 6.3 Funding rule (greedy fill)

1. Candidates = (eligible scope, ad) pairs with a **confirmed** primary, a **confirmed** secondary that meets the limit, and any extra gate from the question (minimum outcomes, audit floor, creative requirement, language).
2. Sort the candidates by primary metric, best first. Per-dollar efficiency decides the order when the budget binds (sample `case_12`: "Book the Midwest first… more per dollar").
3. For each candidate, allocate `min(scope cap remaining, ad limit, shared cap remaining, budget remaining)`.
4. A scope cap is **shared by all ads in the scope**. If the best ad hits its own ad limit, the next qualifying ad can fill the rest of the scope (samples `case_16`, `case_26`).
5. Never fund ads that fail or are pending on the secondary metric. If nothing qualifies, return `allocations = []` and keep the whole budget unallocated (sample `case_13`).
6. `unallocated_budget_usd = budget − Σ allocations`. **Test costs are not subtracted** ([problem_statement.md](problem_statement.md#when-to-use-an-ab-comparison)).

Sample `case_01` (Starbucks, $180), traced:

| Ad @ scope | Spend / outcomes | CPO | Uninstall | Limit 10% | Funded |
| --- | --- | --- | --- | --- | --- |
| ad_13 video @ Boston scope_110 | 72 / 12 | $6.00 | 3/25 = 12% | fail | no |
| ad_12 text @ Boston scope_110 | 72 / 8 | $9.00 | 1/25 = 4% | pass | **$55** (ad-limit_01 = $55 < scope cap $70) |
| ad_13 video @ Seattle scope_29 | 90 / 15 | $6.00 | 1/30 = 3.33% | pass | **$110** (scope cap) |
| ad_12 text @ Seattle scope_29 | 90 / 9 | $10.00 | pending | unknown | no |

Total $165, so **$15 is left unallocated**. That matches the sample.

### 6.4 Comparisons, creatives and tests

- **Analyzed test.** `status: "analyzed"`, the real `comparison_id` and `arm_id`s, `varied` and `held_fixed` lists, and a `finding` with both arms' primary and secondary results (spend and counts). State whether the change is isolated.
- **Proposed test.** `status: "proposed"`, `comparison_id: null`, short arm names, `varied`, `held_fixed` and a `decision_rule` ("switch if primary improves AND secondary stays within limit after both arms settle").
- **Test feasibility** (when the question gives prices): `estimated_cost_usd` = per-arm media × 2 + one-time fees; `available_for_test_usd` = budget − rollout allocations; `fits_budget`; `fits_deadline` only when the question gives a result date (delivery time plus reporting time). Samples `case_636` (fits: 50 ≤ 60) and `case_637` (does not fit: 50 > 30).
- **Creative recommendation.** `ad_variant_id` (null for a brand-new idea), `element`, `proposed_change`, `reference` (exact timestamp, image detail or line of copy). Cite the source in `evidence_refs_json`.

---

## 7. Question families in the 500 scored requests

Questions are templated. Most families appear twice per campaign. The table groups them by their opening phrase.

| # | Family (opening phrase) | Count | Example case | What it really tests |
| --- | --- | --- | --- | --- |
| F1 | "Where would the next spend be backed by the most efficient qualified delivery…? Explain which breakdown matters." | 44 | case_49 | Core allocation. Delivery-level, not region-level, evidence. |
| F2 | "Can we commit the last $N today? … Require at least N confirmed outcomes before funding an unproven option." | 40 | case_43 | Minimum-sample gate, pending vs final snapshot. |
| F3 | "A past campaign report looks stronger… Use delivery_N as the reference extract." | 38 | case_46 | The reference delivery is ineligible, stale or clicks-only. It is not a usable benchmark. |
| F4 | "Which creative earns the next $N when the client is optimizing for X and caps Y at N%?" | 36 | case_38 | Core allocation, often a boundary rate (e.g. exactly 8.0% ≤ 8). |
| F5 | "Which additional spend can we actually use … before the next operating cutoff?" | 34 | case_62 | Limit timing: zero limits, superseded limits, future windows. |
| F6 | "The latest performance deck credits one creative for X…" | 34 | case_37 | Deck misattribution vs delivery-level truth. |
| F7 | "The account team credits a single creative edit for the improvement in X." | 30 | case_41 | Whether the A/B test isolates the edit, and where it can be repeated (eligibility). |
| F8 | "Which existing ad can we fund under the placement review, and what … keep visible?" | 20 | case_61 | Match the creative to a placement requirement, possibly image inspection. Tie-breaks. |
| F9 | "The client asks whether to revise the next creative after a disappointing launch…" | 20 | case_55 | Zero settled outcomes, dashboard placeholder, conditional test. |
| F10 | "To set an engagement target… Use delivery_N (peer)… Suggest one idea from the peer creative." | 19 | case_68 | Peer comparability (goal, window, market), plus a creative idea from a peer image. |
| F11 | "Review the A/B report for X. Can the team apply the proposed edit in <market>?" | 18 | case_85 | Treatment secondary pending at cutoff. A post-cutoff report exists as a leak trap. |
| F12 | "The client has $N left… The shared cap covers ad_A and ad_B together. The shared cap published … was $X … is $Y." | 18 | case_82 | Cross-scope shared cap that exists **only in the question**, with supersession. |
| F13 | "How should we split $N across the two approved markets…? Say whether the proposed creative comparison should affect today's spend." | 16 | case_100 | Split, plus "a test that awaits approval does not change today's spend". |
| F14 | "Use the mature evidence to fund the approved rollout… Assess a separate test slot… requires at least $N per arm (+ setup fee)." | 14 | case_91 | Test cost vs balance after rollout, and the review date. |
| F15 | "The client asks why <funnel event> and the final result disagree." | 12 | case_65 | Funnel vs qualifying outcome, and a post-cutoff signed review. |
| F16 | "The audited rate must be at least N%. Divide audited …" | 10 | case_76 | A `>=` share metric acts as the gate. The question defines the formula. |
| F17 | "Book at most one complete block… divide its quoted budget by the historical spend … multiply by outcomes… round down." | 10 | case_54 | Indivisible blocks from `ad_limits.reason`, projection with **floor**. |
| F18 | "The reservations are full-budget alternatives… positive net value… signed contribution…" | 10 | case_59 | Net value with contribution and incentive. Floor rounding (28.998 → 28). |
| F19 | "We can run one more $N block … signed contribution terms … $22 for ad_X and $25 for ad_Y." | 6 | case_36 | `net_value` with per-ad values given in the question. |
| F20 | "Build tomorrow's Starbucks rollout… three fixed booking options… bundle…" | 2 | case_293 / case_442 | Knapsack over fixed options with a combined-rate check. The twin case adds a per-market 12% cap. |
| F21 | Stripe "worst-case rate" | 2 | case_642 / case_643 | Pending audit plus question facts. Worst case = (known + unresolved) ÷ 100. Twins differ by 0 vs 1 misroute. |
| F22 | Telugu / Marathi / Spanish language tests | 2 named, plus language arms inside other families (6 language comparisons in `ab_tests`) | case_640 | Language credit. Check both the copy language and the audience `language`. |
| F23 | Bespoke creative-inspection prompts ("cite the specific timestamp, image detail, or line of copy… Propose one follow-up A/B test") | ~60 | case_638 / case_639 | Multimodal: address visible in the image, crop to the top 76%, sound-off first seconds, carousel cards. |

The objective mix inside families varies. Most families include some `net_value` and `max_confirmed_outcomes` cases, so the metric engine must not assume `cost_per_outcome`.

---

## 8. Data issues, outliers and quirks

| # | Issue | Evidence | Impact |
| --- | --- | --- | --- |
| D1 | **Reports published after `as_of`** | 54 outcome and 71 secondary rows. 53 scored cases (10%) are affected. | Silent look-ahead bias if the cutoff is not filtered. These rows often hold the "nicer" answer (e.g. case_85: treatment 8.85% published 10-24, as_of 10-17). |
| D2 | **Downward revisions** of counts | 167 multi-snapshot pairs (e.g. 273 → 143) | Using the max or the first snapshot overstates results. Use the latest visible snapshot. |
| D3 | **Pending values** | 62 outcome and 77 secondary NULLs | Must become `status: pending`, `value: null`, `meets_limit: null`. Never use them to fund. |
| D4 | **Measured zeros** | 40 outcome zero counts (10 scored cases on the target event) | `0` must stay numeric `0`. CPO becomes undefined (null, `unavailable`). |
| D5 | **Distractor events and notes** | `dashboard_display_count`, `planning_deck_credited_outcomes`, partial-day session denominators. 46% of scored cases have notes. | Must read `measurement_definition`. |
| D6 | **Future-effective limits** | 68 limit rows. 142 scored cases (28%) have a limit effective after `as_of`. | Do not apply "next window" capacity today. |
| D7 | **Superseded and provisional limits** | 194 multi-limit groups (30% of scored cases) | Pick the signed or current limit. The reason text decides. |
| D8 | **Ad limit > scope cap** | 22 rows | The smaller cap binds. |
| D9 | **Eligible scope with NULL cap** | 80 scopes, 73 scored cases (14%) | Ambiguous. Probably no scope cap, so the budget or ad limit binds. See [§15](#15-open-questions-and-ambiguities). |
| D10 | **Eligible scope with cap 0** | 29 scopes, 20 scored cases | Eligible but no money. Explain it, do not fund it (sample `case_03` Twin Cities). |
| D11 | **Look-alike scopes** | Identical attributes except `eligible` (case_46: scope_1081 vs scope_1082, both "US Eastern"). 66% of cases have ineligible deliveries. | Always key on `scope_id`, never on region or city names (sample `case_02`). |
| D12 | **Stale 2025 deliveries** | 211 rows. 71 scored cases (14%). Up to 344 days old. | "Past campaign" trap. Not comparable to the current window. |
| D13 | **Duplicate-looking deliveries** | 10 (scope, ad, date) duplicates | Split A/B arms (pool them) or twin-case copies. Do not double count across cases. |
| D14 | **Secondary denominator ≠ outcome count** | e.g. returns over orders placed | Report the true numerator and denominator. Do not recompute from the outcomes. |
| D15 | **Distractor secondary metrics** | Peer `return_rate`, and an extra `rejected_eligible_area_claim_rate` when the request asks for an audit share (10 cases) | Use the request's metric name exactly. |
| D16 | **Renamed metrics between sample and scored sets** | e.g. `kit_request_rejection_rate` → `kit_eligibility_rejection_rate` | No hard-coded metric names. |
| D17 | **Format inconsistencies** | Age band `-` vs `–`. CTA casing. 2 NULL languages. 3 NULL copies. 18 NULL CTAs. Floats vs ints between files. | Normalize before comparing. NULL CTA means "no CTA label" (stated in ab_tests). |
| D18 | **Multi-path and empty media** | 8 empty `media_path` (text-only ads), multi-line paths (carousels) | Split on `\n`. Empty means text-only, not missing. |
| D19 | **Non-ASCII text** | Telugu, Marathi, Vietnamese, Spanish, emoji, curly quotes, en-dashes | UTF-8 everywhere. **The Windows console defaults to cp1252 and crashed on print during this analysis.** |
| D20 | **Boundary rates** | 23 scored cases have a secondary rate exactly at the limit, 29 within 0.5 pp | Inclusive comparisons. Avoid float error (compare with exact fractions or a small epsilon). |
| D21 | **Near-integer projections** | 135 × 220 ÷ 1024.2 = 28.998 → floor 28 | Use exact or decimal arithmetic. Floor happens after the multiplication. |
| D22 | **Outliers (volume)** | Impressions 2.9k–497k, spend 36–4188. No zero or negative values. CTR is normal (0.6–9.5%). | No true numeric corruption. Do not "clean" outliers. Rates and caps matter, not volume. |

---

## 9. Hidden traps and runtime edge cases

### 9.1 Reasoning traps (the grader is likely checking these)

1. **Question text overrides or extends the DB.** Shared caps (F12), contribution terms (F19), block prices, per-arm test costs, setup fees, review dates, minimum outcomes, audit formulas, worst-case cohorts (F21), crop permissions (case_638/639), "Boston is closed for this buy" (sample `case_04`), "Chicago has no spend room" and so on. **Facts in the question must be extracted and treated as constraints, with their dates.**
2. **The question names a dated fact with supersession.** "Published and effective on 2026-09-29 was $133. Published and effective on 2026-10-05 is $110." Use the latest one ≤ `as_of`.
3. **Volume leader ≠ best qualifying ad.** Most installs, most clicks or most scheduled posts do not decide the plan (F6, F15, sample `case_22`).
4. **The "stronger" past or reference report** is on an ineligible scope, is from 2025, measures clicks only, or comes from a peer. Explain why it is not a benchmark (F3, F10).
5. **Peer events can share the client's event name** (Dunkin' `first_fulfilled_attributed_app_order` = Starbucks, Meesho `first_paid_delivered_eligible_app_order` = Flipkart) but use a different offer, market or window (e.g. a 14-day interaction window). A matching name is not enough for comparability.
6. **A/B credit.** Credit a single element only when one thing changed. Check `changed_element` *and* the actual ad rows (copy, CTA, media) of both arms, because "export" comparisons warn about an extra CTA difference. Multi-change tests support the whole-ad result only (sample `case_32`).
7. **An A/B treatment can be pending.** A better treatment with a pending guardrail cannot be funded. The control may be (case_85).
8. **Language tests.** Check the ad copy language *and* the scope `language` and audience preference (case_640, case_642).
9. **A pending result inside the deadline is still pending today.** Base the allocation on `as_of` evidence only. Say what would change the plan.
10. **Creative placement rules** come from `ad_limits.reason` or the question ("the creative names the other market's parlour" means $0; "requires the football-season first-app-session explainer"). Matching may need the **media file name or the image content** (case_61, a tie at $8.14 CPO broken only by the creative rule).
11. **Twin cases.** The same text with different evidence (171 duplicate texts), and the same evidence with one different sentence (case_638 vs 639 crop allowed or not; case_642 vs 643 misroutes 0 vs 1; case_293 vs 442 extra 12% cap). **Never cache answers by question text.** Small wording changes flip the answer.
12. **Conditional account notes.** "Recommend a follow-up test for ad_46 only if the current cohort has a settled count of zero" (case_55).
13. **Fixed blocks and bundles.** Pick at most one block. No partial blocks. Projected outcomes are floored. A bundle may overlap standalone buys. The combined rate must pass using combined counts (F17, F20).
14. **`max_confirmed_outcomes` with fixed blocks** maximizes the projected count, not historical efficiency.
15. **Net value must be positive.** Otherwise leave the budget unallocated (F18).
16. **Budget 0** is possible (sample `case_34`). In that case: no allocation, but still a creative recommendation and a proposed test.

### 9.2 Engineering and runtime edge cases

| Edge case | Why it matters |
| --- | --- |
| LLM returns invalid JSON, single quotes, trailing commas or extra text | Breaks the CSV contract. Validate against a schema, retry or repair, and keep a deterministic fallback. |
| LLM changes the numbers it was given | Rationale contradicts the metrics. Compute numbers in code, let the LLM write prose, then cross-check. |
| LLM invents IDs (`report_id`, `ad-limit_N`) | The citation check fails. Validate every `source_id` against the DB and the case's own evidence. |
| Allocation sum > budget, caps exceeded, ineligible scope, rounding drift | Hard failures. Enforce with a final deterministic validator before writing. |
| Float formatting (`55.00000001`, `1e-05`) | Round money to cents (the samples use integers). Round rates to 2 decimals. |
| Windows CSV writer emits CRLF | The contract requires LF. Use `newline=""` + `lineterminator="\n"`. |
| Windows console cp1252 encoding | Crashes on Telugu, emoji or en-dash text. Force UTF-8 I/O. |
| Embedded newlines and quotes in JSON or rationale | CSV quoting must be correct. Keep JSON compact and single-line. |
| Rate limits, timeouts, partial runs over 500 cases | Need resumable per-case checkpoints and idempotent reruns. |
| Nondeterminism | Two runs can differ. Use temperature 0, cache LLM calls keyed by a hash of (prompt + evidence + model), and document it in the README. |
| Token blow-up | Some cases have many reports. Send a compact pre-computed evidence pack, not raw tables. |
| Media handling | Large mp4s, carousel paths, empty paths, missing codecs. Extract a few keyframes per video (cv2/moviepy) and cache the image descriptions per ad, since ads are reused across many cases. |
| Usage accounting | The usage report must match the final run. Log tokens per call from the API response, not estimates. |
| Secrets | API keys in `.env` only. Never in code.zip, traces, log.txt or the usage report. There is **no `.gitignore` in the repo yet**. |
| Trace size | 500 scored traces go in code.zip. Keep them compact (JSONL per case). |

---

## 10. Output contract details and format pitfalls

Source: [dataset/output_json.md](dataset/output_json.md), [problem_statement.md#required-output](problem_statement.md#required-output), [dataset/sample_output.csv](dataset/sample_output.csv).

| Column | Shape (from guide and samples) |
| --- | --- |
| `case_id` | string |
| `allocations_json` | `[{"ad_variant_id":"ad_12","scope":{"scope_id":"scope_110"},"allocation_usd":55}]`. Can be `[]`. The same scope can appear with several ads. |
| `unallocated_budget_usd` | number = budget − Σ allocations (rollout only) |
| `decision_metrics_json` | One object per (ad, scope) **that affects the decision**. The samples list every ad × scope with data, funded or not, plus `spend_usd` and `qualifying_outcomes`. `primary{name,value,unit,status}`. `secondary{name,value,unit,status,operator,limit,meets_limit}`. Status is one of `confirmed`, `pending`, `unavailable`, `partial_window`, `projected`. |
| `creative_recommendations_json` | `{ad_variant_id or null, element, proposed_change, reference?, reason?, source_id?}`. `[]` when not asked. |
| `comparisons_json` | Analyzed: `{status:"analyzed", comparison_id, arms[], varied[], held_fixed[], finding}`. Proposed: `{status:"proposed", comparison_id:null, arms[], varied[], held_fixed[], decision_rule, estimated_cost_usd?, available_for_test_usd?, fits_budget?, fits_deadline?}`. |
| `evidence_refs_json` | `{source_id, detail}`. The samples cite the case ID, scope IDs, outcome and secondary report IDs, delivery IDs, ad-limit IDs, ab-test IDs, video-segment IDs and ad IDs. |
| `rationale` | 2–4 plain sentences: what was funded, why, the guardrail, and what would change the plan. |

Rules: every `_json` cell is a JSON **array of objects**. `[]` means empty, `null` means pending or undefined, `0` means a measured zero. Percent values are on a 0–100 scale. The samples round to 2 decimals. Sample metric names: `cost_per_outcome` (USD), `max_confirmed_outcomes` (count), and the request's secondary name (percent).

---

## 11. Evaluator requirements

Source: [problem_statement.md#evaluationmd-inside-codezip](problem_statement.md#evaluationmd-inside-codezip).

The evaluator must review **every scored case** on three axes and write **one verdict per case**:

| Axis | Checks that can be deterministic | Checks that need judgment (LLM or rules) |
| --- | --- | --- |
| **Evidence** | Correct case scopes used. All cited IDs exist and belong to this case (or to an explicitly named peer or reference). No cited report has `reported_on > as_of`. The brief was retrieved. | Were the *relevant* records retrieved (e.g. the A/B test, the video segment, the limit)? |
| **Reasoning** | Recompute every primary and secondary value from the cited records. Statuses are consistent (pending ⇒ null). Test cost arithmetic and `fits_budget` are right. | Do the creative claims follow from the asset? Does the test design isolate the question? Is the finding faithful to both arms? |
| **Decision** | Eligible scopes only. Σ allocations + unallocated = budget. Every cap and ad limit respected. Funded pairs meet the secondary limit with confirmed data. No unsupported funding. Header, row count and JSON schema are valid. | Does the plan follow the objective (best qualifying pairs first)? Is the rationale consistent with the numbers? |

Useful extras: use the 37 samples as a regression suite (compare allocations exactly), run an independent "reference solver" for the deterministic part and diff it against the agent, and tag each failure with a trap category from [§8](#8-data-issues-outliers-and-quirks) and [§9](#9-hidden-traps-and-runtime-edge-cases).

---

## 12. Scope: mandatory, optional, out of scope, limits

**Mandatory**
- An agent with tools to retrieve the brief, query performance and inspect creatives. It produces a plan per request through its API.
- `output.csv` with 500 rows that meet the contract, generated by the code.
- An evaluator run over the full scored run, with 500 verdicts.
- A usage and cost report for that exact run.
- Scored agent traces, a README with one reproduce command, and the comparison and evaluator explanation.
- `log.txt` and `agent-trace.zip` in `chat_transcript.zip`.

**Optional (encouraged in the statement):** better retrieval, multimodal interpretation, budget and limit reconstruction, deterministic verification, batching, caching and token efficiency. Forecasts and uncertainty bounds only "when the request calls for them".

**Out of scope or forbidden**
- Hand-editing or post-processing `output.csv` to force a match.
- Using evidence after `as_of`.
- Funding ineligible scopes or exceeding caps.
- Treating a proposed test's cost as allocated money.
- Peer benchmarks without comparability.
- Committing secrets, `log.txt`, traces or submission files.

**Limits and constraints**
- Synthetic data. Small samples per arm. Statistical significance is not asked for. The decision rules are threshold-based.
- No official answer key for the scored set. Only the 37 worked samples.
- A pure regex or keyword solution is discouraged. The questions need semantic reading.
- Per-request LLM cost × 500 adds up. The usage report makes efficiency visible.
- Local environment: Python 3.12, pandas, cv2, moviepy, PIL, openai and google-generativeai SDKs installed. No `anthropic` SDK. No ffmpeg on PATH.

---

## 13. Considerations for the AI engine (input for plan.md)

This section lists considerations only. Model and stack decisions belong in `plan.md`.

**Where an LLM adds value**
- **Question understanding.** Turn the free-text question into a structured "constraint sheet": extra caps, values, block prices, gates, test prices, dates, closed markets, required creative cues, reference deliveries, and what outputs are asked for (test? creative? analyzed comparison?).
- **Note interpretation.** Classify `measurement_definition` and `ad_limits.reason` text (signed, provisional, superseded, future, creative rule, finance terms).
- **Multimodal checks.** Read the visible text or address in an image, describe the first seconds of a video, check carousel cards, check sound-off legibility.
- **Writing.** The A/B finding, the decision rule, the creative brief and the rationale, grounded in pre-computed numbers.

**Where deterministic code is safer**
- Cutoff filtering, snapshot selection, metric math, rate checks, floor and rounding, greedy allocation, cap enforcement, ID validation and CSV and JSON writing.

**Pipeline shape to evaluate in planning:** retrieve → deterministic evidence pack → LLM constraint extraction (structured JSON) → deterministic solver → LLM narrative and creative step (tool calls for media) → deterministic validator and repair → write the row and the trace.

**Model selection criteria** (check against the provider docs at planning time, not from memory): structured-output reliability, vision support (images and frames), context size for evidence packs, determinism controls, rate limits for 500+ cases, price per million tokens (it drives the usage report), and caching support. The `openai` and `google-generativeai` SDKs are installed locally. No Anthropic SDK is installed yet.

**Efficiency levers:** cache creative descriptions per `ad_id` (221 ads vs 500 cases), cache brief summaries per campaign (30), compact evidence packs, a cheaper model for extraction and a stronger one only for hard families, and batch processing.

---

## 14. Extra feature ideas (after the core works)

- **Reference solver and self-consistency.** Compute the plan twice (rules-only and agent) and flag disagreements for review in the evaluator.
- **Trap detector.** Per case, list the traps found (post-cutoff report, superseded limit, ineligible look-alike, distractor event) and show them in the trace and the evaluation verdict.
- **Sensitivity and "what would change the plan".** Compute the extra failures that would flip the guardrail (samples `case_08`, `case_28`), the headroom in percentage points (sample `case_21`), and the dollars a cap could absorb (samples `case_10`, `case_31`).
- **Uncertainty bounds** (Wilson intervals on rates, Poisson bounds on CPO) for requests that ask for forecasts.
- **Test power and sample-size estimates** for proposed A/B tests, with timing vs the deadline.
- **Creative library.** One-time multimodal captions per asset (keyframes with timestamps, visible text, CTA), reused across cases.
- **Interactive report.** An HTML dashboard per case: evidence graph, allocation waterfall, verdicts.
- **Regression harness.** Exact-match tests on the 37 samples, plus property tests (budget reconciliation, caps, cutoff).
- **Cost guardrails.** A token budget per case, early exit for pure-math families, and a usage report generated automatically from logged API usage.

---

## 15. Open questions and ambiguities

1. **Eligible scopes with NULL `max_spend_usd`** (73 scored cases). Uncapped, so limited by the budget or ad limits? Or "unknown, do not fund"? The samples never fund one. My lean: uncapped (e.g. case_38 would then put $145 on ad_67 at exactly 8.0% ≤ 8).
2. **`remaining_capacity` (units).** How to convert it to dollars when it binds before `max_spend_usd` (capacity × historical CPO?). In the samples it never binds.
3. **Order of filling when the budget binds.** Is it by primary metric (CPO) or "per dollar" for `net_value`? The samples support "best primary metric first".
4. **Which rows go into `decision_metrics_json`.** The samples include all ad × scope pairs, including ineligible ones. The guide says "each ad and placement that affects your decision". Including all of them looks safe.
5. **Peer comparability threshold.** The statement says "comparable goal, audience, measurement window". The data seems designed so that peers are almost never comparable.
6. **The "projected" status** for fixed-block and bundle projections. Its use is implied by the guide but not shown in the samples.
7. **Rounding conventions** for allocations (integers in the samples) when caps or budgets have cents (none observed in the scored set).

---

## 16. Appendix: worked examples from scored cases

These are derived by me from the data. They are not verified against an answer key.

| Case | Family | Key evidence | Derived decision |
| --- | --- | --- | --- |
| case_43 | F2 min sample | ad_41: final count 20 published on `as_of` (replaces "review still open"). CPO 4.15, returns 4/56 = 7.14%. ad_42: 11, CPO 7.54. | ad_41 @ scope_333 $160 (scope cap), $0 left. |
| case_82 | F12 shared cap | Shared cap $110 (question, 10-05). ad_135 limit 72 (signed 10-05; the 125 window starts 10-10 > as_of). ad_136 limit 53. CPO 5.09 vs 8.15. Failures 9.09% / 10.47% ≤ 12. | ad_135 $72, then ad_136 $38 (shared cap), $15 left. |
| case_62 | F5 limit timing | ad_135 Northeast limit $0 (10-06 supersedes 125). The next release 10-11 is after the deadline. ad_136 West Coast $62. | ad_136 @ scope_675 $62, $63 left. |
| case_37 | F6 deck | "Planning deck" credits ad_97 with 154 (actually ad_98's count). ad_98 CPO 6.79 vs ad_97 11.88. Both pass. | ad_98: Colorado $65, Texas $35, $30 left. |
| case_46 | F3 past report | delivery_1963 = clicks only, on **ineligible** look-alike scope_1081. ad_58 CPO 4.14 (10.42% ≤ 12). | ad_58 @ scope_1082 $135. Benchmark rejected. |
| case_59 | F18 net value | The signed review (120) is published 07-25 > as_of, so use 220. The 07-25 revision of contribution is not approved. ad_101: floor(21.09) = 21 × (9.20 − 0.55) − 135 = +46.65. ad_102: floor(28.998) = 28 × 5.75 − 135 = +26. | ad_101 @ scope_340 $135. |
| case_54 | F17 block | Signed review 108 replaces 228. Blocks $150 (ad_41) and $71 (ad_42). Projections floor(11.15) = 11 vs floor(7.62) = 7. | ad_41 block $150, $10 left. |
| case_76 | F16 audit floor | Gate = `approved_poster_share_of_qr_entries ≥ 88`. ad_21 90/108 = 83.3% fails. ad_23 97/110 = 88.2% passes. The 12-12 review is after the cutoff. | ad_23 @ scope_353 $135. |
| case_85 | F11 pending A/B | The treatment ad_174 uninstall review is pending at as_of. A report published 10-24 (8.85%) is a **future leak**. Control ad_97 9.47% ≤ 10. | ad_97 @ scope_213 $130. The edit cannot be applied yet. |
| case_91 | F14 test slot | ad_58 limit 83 (the 40 revision takes effect after as_of). ad_61 fails 14.75% in the East and passes 10% in the Pacific. Rollout 83 + 64 = 147, balance 27 < 2 × $24. | Rollout $147, test does not fit the budget. |
| case_640 | F22 language | Telugu ad_189 CPO 3.61 vs English 7.21. Both 9.09% ≤ 10. Scope language te-IN. Only the language changed. | ad_189 @ scope_1458 $120. Credit the translation. |
| case_642 / 643 | F21 worst case | Spanish ad_191 audit pending. Worst case (0 or 1 known + 2 unresolved) ÷ 100 = 2% (passes) or 3% (fails). | 642: fund ad_191 (CPO 4.03). 643: fall back to ad_107 (CPO 8.05, 0.99%). |
| case_61 | F8 placement | ad_63 and ad_64 tie at CPO 8.14. The placement requires the "football-season first-app-session explainer" (ad_64's asset). | ad_64 @ scope_1087 $140. |
| case_38 | F4 boundary | ad_67 cancellations 82/1025 = **8.00% ≤ 8** (passes), CPO 2.62. The scope cap is NULL. | ad_67 $145 if NULL cap = uncapped (open question 1). |

Measurement scripts used for this analysis were temporary scratch files and are not part of the repo.

---

## 17. Corrections verified by audit

Checked by `code/audit/verify.py`; full table in [code/audit/report.md](code/audit/report.md). Where this section disagrees with an earlier one, this section wins.

- **§5.5 media:** 121 jpg / 92 mp4 counts ads by their first path. Carousels add more files (148 jpg paths in total).
- **§5.10 A/B:** `changed_element` is free text, with no literal "Added an opening line" label. By catalog diff, 60 of 98 comparisons change only the opening line.
- **§8 D1:** 64 scored cases have an outcome or secondary row published after `as_of` on a delivery in their scopes (not 53).
- **§8 D20:** On eligible (ad, scope) rows with the latest visible confirmed secondary, 21 scored cases sit exactly at the limit and 25 are within 0.5 pp (not 23 / 29).
- **§15 Q3, fill order:** per-dollar efficiency, not total primary metric. Sample case_12 books the Midwest first ($5.39 vs $4.70 net value per dollar).
- **§15 Q4, decision metrics:** the samples list eligible pairs only (270 of 270 entries).
- **§15 Q7, rounding:** displayed values round to 2 decimals, half to even (5.125 renders as 5.12).
- **§7 families:** 20 scored cases match no family signature. They use the default policy and are listed in the report.
- **§16 case_61:** still pending. The engine picks ad_63 until the Phase 7 creative-rule tie-break exists.
