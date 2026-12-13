"""Evaluator (problem statement: evidence retrieval, comparisons, limits). One verdict per scored case.

    python code/evaluation/main.py [--output output.csv] [--run-id run_...]

The checks read the raw SQLite files and CSVs with their own SQL and
arithmetic. They do not import the decision engine, so a mistake there shows
up here. Verdicts: PASS, WARN (needs a human look), FAIL.
Writes evaluation.md and usage_report.md next to this file.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sqlite3
import sys
from collections import Counter
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
DATA = ROOT / "dataset"
sys.path.insert(0, str(HERE.parent))

from app.ai.usage import summarize  # noqa: E402  (ledger arithmetic only)

TABLES = ("case_scopes", "ads", "delivery_report", "outcome_reports", "secondary_reports", "ad_limits", "ab_tests",
          "video_segment_metrics")
HEADER = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
          "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]
_ID = re.compile(r"\b[a-z]+(?:-[a-z]+)?_\d+\b")


def _media(row: sqlite3.Row) -> list[str]:
    for name in row.keys():  # noqa: SIM118 - sqlite3.Row has no __contains__ for names
        if "media" in name.lower():
            return [row[name]]
    return [""]


class Data:
    def __init__(self) -> None:
        self.con = sqlite3.connect("file::memory:", uri=True)
        self.con.row_factory = sqlite3.Row
        for i, t in enumerate(TABLES):
            self.con.execute(f"ATTACH DATABASE ? AS d{i}", ((DATA / f"{t}.sqlite").resolve().as_uri() + "?mode=ro",))
        store = HERE.parent / "app" / "creative" / "verdicts.json"
        self.verdicts = list(json.loads(store.read_text(encoding="utf-8"))["rules"].values()) if store.is_file() else []
        self.requests: dict[str, dict] = {}
        for name in ("marketing_requests.csv", "sample_marketing_requests.csv"):
            with (DATA / name).open(encoding="utf-8", newline="") as fh:
                self.requests.update({r["case_id"]: r for r in csv.DictReader(fh)})
        self.ids: set[str] = set(self.requests)
        for sql in ("SELECT scope_id FROM case_scopes", "SELECT ad_id FROM ads", "SELECT delivery_id FROM delivery_report",
                    "SELECT report_id FROM outcome_reports", "SELECT report_id FROM secondary_reports",
                    "SELECT limit_id FROM ad_limits", "SELECT comparison_id FROM ab_tests",
                    "SELECT segment_report_id FROM video_segment_metrics"):
            self.ids |= {r[0] for r in self.con.execute(sql)}

    def q(self, sql: str, *args: object) -> list[sqlite3.Row]:
        return self.con.execute(sql, args).fetchall()

    def latest(self, table: str, delivery: str, column: str, value: str, as_of: str) -> sqlite3.Row | None:
        rows = self.q(f"SELECT * FROM {table} WHERE delivery_id=? AND {column}=? AND reported_on<=? "  # noqa: S608 - fixed table/column names, values are parameters
                      "ORDER BY reported_on DESC, rowid DESC", delivery, value, as_of)
        # A dashboard export or placeholder is not a signed count.
        if table == "outcome_reports":
            rows = [r for r in rows if "dashboard" not in (r["measurement_definition"] or "").lower()] or rows
        return rows[0] if rows else None

    def played_ms(self, scope: str, ad: str) -> int | None:
        row = self.q("SELECT MIN(v.segment_start_ms), MAX(v.segment_end_ms) FROM video_segment_metrics v "
                     "JOIN delivery_report d ON d.delivery_id=v.delivery_id WHERE d.scope_id=? AND d.ad_id=?", scope, ad)
        return None if not row or row[0][0] is None else row[0][1] - row[0][0]

    def artwork(self, ad: str, reason: str, played_ms: int | None = None) -> str:
        """"yes", "no" or "unclear" for a signed creative rule: from the catalog, else the stored two-model check."""
        low = reason.lower()
        longest = re.search(r"maximum (\d+)-second", low)
        if longest and played_ms and played_ms > 1000 * int(longest.group(1)):
            return "no"
        media = [r[0] or "" for r in self.q("SELECT * FROM ads WHERE ad_id=?", ad) for r in [_media(r)]]
        files = [m for m in re.split(r"[;|,\n]", media[0] if media else "") if m.strip()]
        if "caption-only" in low or "no attached image or video" in low:
            return "no" if files else "yes"
        if not files and re.search(r"video|artwork|picture|card must|in the cut", low):
            return "no"
        if "exactly one image" in low and (len(files) != 1 or files[0].strip().lower().endswith(".mp4")):
            return "no"
        if "stand-alone tile cannot" in low and len(files) < 2:
            return "no"
        for v in self.verdicts:
            if v["ad_id"] == ad and v.get("note") == reason:
                return v["complies"]
        return "unclear"

    def signed_rule(self, scope: str, ad: str, as_of: str) -> str | None:
        rows = self.q("SELECT reason FROM ad_limits WHERE scope_id=? AND ad_id=? AND reported_on<=? AND effective_on<=? "
                      "ORDER BY effective_on DESC, reported_on DESC LIMIT 1", scope, ad, as_of, as_of)
        if rows and re.search(r"approved package uses|cleared render|artwork|creative|\bcard\b|\btile\b|image|render|gallery|caption-only|in the video|in the cut",
                              rows[0][0], re.I):
            return rows[0][0]
        return None

    def pair(self, req: dict, scope: str, ad: str) -> dict:
        """Spend, outcomes and secondary counts of one (ad, scope) at the cutoff (None = pending or missing)."""
        ds = self.q("SELECT delivery_id, spend_usd FROM delivery_report WHERE scope_id=? AND ad_id=?", scope, ad)
        outs = [self.latest("outcome_reports", d["delivery_id"], "event", req["success_event"], req["as_of"]) for d in ds]
        secs = [self.latest("secondary_reports", d["delivery_id"], "metric", req["secondary_metric"], req["as_of"]) for d in ds]
        ok_o = bool(ds) and all(o is not None and o["count"] is not None for o in outs)
        ok_s = bool(ds) and all(s is not None and s["numerator"] is not None for s in secs)
        num = sum(s["numerator"] for s in secs) if ok_s else None
        den = sum(s["denominator"] for s in secs) if ok_s else None
        return {"deliveries": len(ds), "spend": sum((Decimal(str(d["spend_usd"])) for d in ds), Decimal(0)),
                "outcomes": sum(o["count"] for o in outs) if ok_o else None, "num": num, "den": den}

    def limit_cap(self, scope: str, ad: str, as_of: str) -> Decimal | None:
        rows = self.q("SELECT max_spend_usd, reason FROM ad_limits WHERE scope_id=? AND ad_id=? AND reported_on<=? AND "
                      "effective_on<=? ORDER BY effective_on DESC, reported_on DESC, rowid DESC", scope, ad, as_of, as_of)
        for r in rows:
            if "not approved" not in r["reason"].lower() or r["reason"].startswith("Signed trafficking handoff"):
                return None if r["max_spend_usd"] is None else Decimal(str(r["max_spend_usd"]))
        return None


def meets(num: int, den: int, op: str, limit: str) -> bool:
    rate = Fraction(100 * num, den)
    return rate <= Fraction(Decimal(limit)) if op == "<=" else rate >= Fraction(Decimal(limit))


def near(a: object, b: Fraction) -> bool:
    return a is not None and abs(Fraction(Decimal(str(a))) - b) <= Fraction(1, 100)


def check_case(data: Data, row: dict) -> tuple[str, list[str], list[str]]:
    """(verdict, failures, warnings) for one output row."""
    cid = row["case_id"]
    fails: list[str] = []
    warns: list[str] = []
    req = data.requests[cid]
    q, as_of, budget = req["question"], req["as_of"], Decimal(req["budget_usd"])
    try:
        allocs = json.loads(row["allocations_json"])
        metrics = json.loads(row["decision_metrics_json"])
        creative = json.loads(row["creative_recommendations_json"])
        comps = json.loads(row["comparisons_json"])
        refs = json.loads(row["evidence_refs_json"])
        unallocated = Decimal(row["unallocated_budget_usd"])
    except (json.JSONDecodeError, ArithmeticError) as e:
        return "FAIL", [f"unparseable row: {e}"], []
    scopes = {s["scope_id"]: s for s in data.q("SELECT * FROM case_scopes WHERE case_id=?", cid)}
    deliveries = [d for s in scopes for d in data.q("SELECT * FROM delivery_report WHERE scope_id=?", s)]
    named = set(_ID.findall(q))

    # ---- client limits
    total = sum((Decimal(str(a["allocation_usd"])) for a in allocs), Decimal(0))
    if total + unallocated != budget:
        fails.append(f"allocations {total} + unallocated {unallocated} != budget {budget}")
    per_scope: Counter = Counter()
    modeled = bool(re.search(r"fixed booking options|complete block|full-budget alternatives", q))
    for a in allocs:
        sid, ad, amt = a["scope"]["scope_id"], a["ad_variant_id"], Decimal(str(a["allocation_usd"]))
        tag = f"{ad}@{sid}"
        s = scopes.get(sid)
        if s is None or not s["eligible"]:
            fails.append(f"{tag}: scope is not bookable for this case")
            continue
        per_scope[sid] += amt
        cap = data.limit_cap(sid, ad, as_of)
        if cap is not None and amt > cap and not modeled:
            fails.append(f"{tag}: {amt} above the current ad limit {cap}")
        p = data.pair(req, sid, ad)
        if not p["outcomes"]:
            fails.append(f"{tag}: funded without a settled, non-zero outcome count")
        worst = "worst-case" in q
        if p["num"] is None or not p["den"]:
            (warns if worst else fails).append(f"{tag}: secondary not settled" + (" (worst case stated in the question)" if worst else ""))
        elif not meets(p["num"], p["den"], req["secondary_operator"], req["secondary_limit_pct"]):
            (warns if modeled else fails).append(f"{tag}: secondary {100 * p['num'] / p['den']:.2f}% misses the limit")
    for sid, amt in per_scope.items():
        cap = scopes[sid]["max_spend_usd"]
        if cap is not None and amt > Decimal(str(cap)):
            fails.append(f"{sid}: {amt} above the scope cap {cap}")

    for a in allocs:
        sid, ad = a["scope"]["scope_id"], a["ad_variant_id"]
        rule = data.signed_rule(sid, ad, as_of)
        if rule:
            said = data.artwork(ad, rule, data.played_ms(sid, ad))
            if said == "no":
                fails.append(f"{ad}@{sid}: funded although the creative breaks its signed rule")
            elif said != "yes":
                warns.append(f"{ad} is funded under a signed artwork rule that no check has settled")

    # ---- unused money while a qualifying placement still has room
    if unallocated >= 1 and not modeled and not re.search(r"shared cap|Require|audited|pending", q):
        for sid, s in scopes.items():
            if not s["eligible"]:
                continue
            room = None if s["max_spend_usd"] is None else Decimal(str(s["max_spend_usd"])) - per_scope[sid]
            for ad in sorted({d["ad_id"] for d in deliveries if d["scope_id"] == sid}):
                p, cap = data.pair(req, sid, ad), data.limit_cap(sid, ad, as_of)
                rule = data.signed_rule(sid, ad, as_of)
                if rule and data.artwork(ad, rule, data.played_ms(sid, ad)) != "yes":
                    continue  # not fundable: the creative breaks or has not cleared its rule
                if not p["outcomes"] or p["num"] is None or not p["den"]:
                    continue
                if not meets(p["num"], p["den"], req["secondary_operator"], req["secondary_limit_pct"]):
                    continue
                used = sum(Decimal(str(a["allocation_usd"])) for a in allocs if a["ad_variant_id"] == ad and a["scope"]["scope_id"] == sid)
                avail = [x for x in (room, None if cap is None else cap - used, unallocated) if x is not None]
                if avail and min(avail) >= 1:
                    warns.append(f"{ad}@{sid} qualifies and has room {min(avail)} but {unallocated} is left unallocated")

    # ---- evidence retrieval
    cited = {r["source_id"] for r in refs}
    for r in refs:
        if r["source_id"] not in data.ids:
            fails.append(f"cites unknown record {r['source_id']}")
        elif not r.get("detail"):
            fails.append(f"{r['source_id']}: empty detail")
    for sid in cited:
        for table, col in (("outcome_reports", "report_id"), ("secondary_reports", "report_id"), ("ad_limits", "limit_id")):
            hit = data.q(f"SELECT reported_on FROM {table} WHERE {col}=?", sid)  # noqa: S608 - fixed table/column names, values are parameters
            if hit and hit[0][0] > as_of:
                fails.append(f"cites {sid} reported {hit[0][0]}, after the cutoff {as_of}")
    own = {d["delivery_id"] for d in deliveries} | named
    for sid in cited:
        if sid.startswith(("outcome-report_", "secondary-report_")):
            table = "outcome_reports" if sid.startswith("outcome") else "secondary_reports"
            hit = data.q(f"SELECT delivery_id FROM {table} WHERE report_id=?", sid)  # noqa: S608 - fixed table/column names, values are parameters
            if hit and hit[0][0] not in own:
                fails.append(f"cites {sid} from a delivery outside this case")
    if cid not in cited:
        warns.append("the request itself is not cited")

    # ---- metrics recomputed
    for m in metrics:
        sid, ad = m["scope"]["scope_id"], m["ad_variant_id"]
        if sid not in scopes:
            fails.append(f"metric for {sid}, not a scope of this case")
            continue
        p = data.pair(req, sid, ad)
        sec = m["secondary"]
        if sec["status"] == "confirmed":
            if p["num"] is None or not near(sec["value"], Fraction(100 * p["num"], p["den"])):
                fails.append(f"{ad}@{sid}: secondary value {sec['value']} does not match the reports")
        elif sec["value"] is not None and sec["status"] != "projected":
            fails.append(f"{ad}@{sid}: secondary has a value with status {sec['status']}")
        prim = m["primary"]
        if prim["status"] == "confirmed" and prim["name"] == "cost_per_outcome":
            if not p["outcomes"] or not near(prim["value"], Fraction(p["spend"]) / p["outcomes"]):
                fails.append(f"{ad}@{sid}: cost per outcome {prim['value']} does not match")
        if prim["status"] == "confirmed" and prim["name"] == "max_confirmed_outcomes" and prim["value"] != p["outcomes"]:
            fails.append(f"{ad}@{sid}: outcome count {prim['value']} does not match {p['outcomes']}")

    # ---- comparisons support their claims
    for c in comps:
        if c["status"] == "analyzed":
            arms = data.q("SELECT * FROM ab_tests WHERE comparison_id=?", c["comparison_id"])
            if not arms:
                fails.append(f"unknown comparison {c['comparison_id']}")
                continue
            if sorted(c["arms"]) != sorted({a["arm_id"] for a in arms}):
                fails.append(f"{c['comparison_id']}: arm ids do not match the record")
            if any(a["reported_on"] > as_of for a in arms):
                fails.append(f"{c['comparison_id']}: reported after the cutoff")
        elif c.get("comparison_id") is not None or not c.get("decision_rule"):
            fails.append("proposed test needs a null id and a decision rule")
        if "estimated_cost_usd" in c and c["fits_budget"] != (c["estimated_cost_usd"] <= c["available_for_test_usd"]):
            fails.append("fits_budget contradicts the stated cost and balance")
    if re.search(r"A/B report|completed (?:comparison|test)|finished test", q) and not any(c["status"] == "analyzed" for c in comps):
        warns.append("asks about a completed test but none is analyzed")
    if re.search(r"propose|follow-up test|A/B test", q, re.I) and not any(c["status"] == "proposed" for c in comps):
        warns.append("seems to ask for a test but none is proposed")

    # ---- creative and prose
    for c in creative:
        if c.get("source_id") and c["source_id"] not in cited:
            fails.append(f"creative source {c['source_id']} is not in evidence_refs")
    if re.search(r"timestamp|image detail|line of copy|creative edit|keep visible|what (?:should|to) (?:stay|change)", q, re.I) and not creative:
        warns.append("asks for creative advice but none is given")
    stray = [i for i in _ID.findall(row["rationale"]) if i not in data.ids]
    if stray:
        fails.append(f"rationale names unknown ids {stray}")
    for a in allocs:
        if a["ad_variant_id"] not in row["rationale"]:
            warns.append(f"rationale does not mention funded {a['ad_variant_id']}")
    return ("FAIL" if fails else "WARN" if warns else "PASS"), fails, warns


def reason(row: dict) -> str:
    """What the checks covered for this row, in one line."""
    allocs, comps = json.loads(row["allocations_json"]), json.loads(row["comparisons_json"])
    spent = sum((Decimal(str(a["allocation_usd"])) for a in allocs), Decimal(0))
    done = sum(c["status"] == "analyzed" for c in comps)
    return (f"{len(allocs)} funded (USD {spent}), USD {Decimal(row['unallocated_budget_usd'])} held; "
            f"{len(json.loads(row['decision_metrics_json']))} metric rows recomputed; {done} test(s) analyzed, "
            f"{len(comps) - done} proposed; {len(json.loads(row['evidence_refs_json']))} sources verified")


def steps(case_id: str) -> str:
    """The relevant steps from the agent's trace: question family, allocation method, gates, any step not ok."""
    path = HERE.parent / "traces" / f"{case_id}.jsonl"
    if not path.is_file():
        return "no trace"
    nodes = {e["node"]: e for e in map(json.loads, path.read_text(encoding="utf-8").splitlines()) if e["type"] == "node"}
    family = (nodes.get("family_router", {}).get("output") or {}).get("family", "?")
    policy = nodes.get("policy", {}).get("output") or {}
    bad = [f"{n}:{e['status']}" for n, e in nodes.items() if e["status"] != "ok"]
    return (f"{family}, {policy.get('mode', '?')}, {len(policy.get('gates') or {})} placements gated, "
            f"{len(nodes) - len(bad)}/{len(nodes)} steps ok" + (f" ({', '.join(bad)})" if bad else ""))


def usage_report(run_id: str | None, requests: int) -> str:
    ledger = HERE.parent / ".cache" / "usage.jsonl"
    rows = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines()] if ledger.is_file() else []
    chain, step = [], run_id
    while step:  # a resumed run reuses rows from earlier runs; count their calls too
        chain.append(step)
        meta = HERE.parent / "runs" / step / "run.json"
        step = json.loads(meta.read_text(encoding="utf-8")).get("resumed_from") if meta.is_file() else None
    build = summarize([r for r in rows if not r.get("run_id") and r.get("role") == "vision" and not r.get("cached")])
    rows = [r for r in rows if r.get("run_id") in chain]
    s = summarize(rows)
    lines = ["# Token usage and cost", "", f"Run that produced output.csv: `{run_id}`" + (f" (with rows reused from {', '.join(chain[1:])})" if chain[1:] else "") + ".", ""]
    tokens = s["input_tokens"] + s["output_tokens"]
    lines += [f"- Requests in the run: {requests}",
              f"- Model calls: {s['calls']} ({s['cache_hits']} answers served from the disk cache)",
              f"- Input tokens: {s['input_tokens']}; output tokens: {s['output_tokens']}; total: {tokens}",
              f"- Average tokens per request: {tokens / requests:.2f}",
              f"- Estimated total cost: USD {s['cost_usd']:.4f}; per request: USD {s['cost_usd'] / requests:.6f}", ""]
    if not rows:
        lines += ["This run made **no model calls** (LLM_MODE=off): 0 input tokens, 0 output tokens, USD 0."]
    else:
        lines += ["Per model, at list prices"
                  + (" (some models have no listed price and are not included):" if s["has_unpriced_models"] else ":"), "",
                  "| Model | Provider | Calls | Cache hits | Input | Output | USD |", "| --- | --- | --- | --- | --- | --- | --- |"]
        lines += [f"| {m} | {v['provider']} | {v['calls']} | {v['cache_hits']} | {v['input_tokens']} | {v['output_tokens']} | "
                  f"{v['cost_usd']:.4f} |" for m, v in s["by_model"].items()]
        lines += ["", "Cached answers cost nothing on reruns; a cold-cache run costs the totals of the first run."]
    lines += ["", "## One-time artwork checks", "",
              "Signed artwork rules were judged once by vision models and stored in `app/creative/verdicts.json`; runs reuse them. "
              f"That preparation, including reruns during development, made {build['calls']} calls: {build['input_tokens']} "
              f"input tokens, {build['output_tokens']} output tokens, USD {build['cost_usd']:.4f} at list prices"
              + (" (unpriced models not included)." if build["has_unpriced_models"] else ".") + " The calls ran on free-tier keys."]
    return "\n".join(lines) + "\n"


def latest_run_id() -> str | None:
    runs = sorted((HERE.parent / "runs").glob("run_*/run.json"), key=lambda p: p.parent.name, reverse=True)
    for p in runs:
        done = p.parent / "results.jsonl"
        complete = done.is_file() and len(done.read_text(encoding="utf-8").splitlines()) >= 500
        if complete and json.loads(p.read_text(encoding="utf-8")).get("split") == "scored":
            return p.parent.name
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", default=str(ROOT / "output.csv"))
    ap.add_argument("--run-id", default=None, help="run that produced the output (default: latest scored run)")
    args = ap.parse_args()
    data = Data()
    with open(args.output, encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames != HEADER:
            print(f"wrong header: {reader.fieldnames}", file=sys.stderr)
            return 2
        rows = list(reader)
    with (DATA / "marketing_requests.csv").open(encoding="utf-8", newline="") as fh:
        expected = [r["case_id"] for r in csv.DictReader(fh)]
    seen = [r["case_id"] for r in rows]
    if sorted(seen) != sorted(expected):
        print(f"case coverage mismatch: {len(seen)} rows, {len(expected)} expected", file=sys.stderr)
        return 2
    results = [(r["case_id"], *check_case(data, r)) for r in rows]
    tally = Counter(v for _, v, _, _ in results)
    kinds = Counter(re.sub(r"\S*_\d+\S*|\d+(?:\.\d+)?%?", "#", m) for _, _, f, w in results for m in f + w)
    run_id = args.run_id or latest_run_id()
    lines = ["# Evaluation: one verdict per scored case", "",
             "Generated by `python code/evaluation/main.py`. Checks use independent SQL over the raw data: client limits",
             "(eligibility, scope cap, ad limit, budget, secondary limit), evidence (exists, visible at the cutoff, from this",
             "case), recomputed metrics, comparison support, creative citations.", "",
             f"**{tally['PASS']} PASS, {tally['WARN']} WARN, {tally['FAIL']} FAIL** of {len(results)}. Run: `{run_id}`.", "",
             "## Recurring findings", "", "| Count | Finding |", "| --- | --- |"]
    lines += [f"| {n} | {k.replace('|', '/')} |" for k, n in kinds.most_common(20)]
    by_id = {r["case_id"]: r for r in rows}
    lines += ["", "## Verdicts", "",
              "Agent steps, in order: load request and brief, route the question family, read constraints (rules and model),",
              "gather evidence at the cutoff, check creatives, apply gates and allocate, build comparisons, creative advice,",
              "evidence and rationale, validate. Full trace per case: `traces/<case_id>.jsonl`.", "",
              "A PASS means every check above held. WARN and FAIL name the finding.", "",
              "| Case | Verdict | Reason | Agent steps |", "| --- | --- | --- | --- |"]
    lines += [f"| {c} | {v} | {(('; '.join(f + w) + '. ') if f or w else '') + reason(by_id[c])} | {steps(c)} |".replace("\n", " ")
              for c, v, f, w in results]
    (HERE / "evaluation.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (HERE / "usage_report.md").write_text(usage_report(run_id, len(rows)), encoding="utf-8", newline="\n")
    print(f"evaluation: {dict(tally)}")
    for k, n in kinds.most_common(10):
        print(f"  {n:4d}  {k}")
    for c, v, f, _w in results:
        if v == "FAIL":
            print(f"  FAIL {c}: {'; '.join(f)[:200]}")
            tally["shown"] += 1
            if tally["shown"] >= 12:
                break
    return 1 if tally["FAIL"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
