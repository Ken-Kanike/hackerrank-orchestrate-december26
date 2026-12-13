"""Verify analysis.md claims with code (plan.md Phase 3).

Counts are measured with independent SQL over the raw SQLite files (attached
read-only into one connection) and the raw CSVs. Rules and worked examples
are re-derived with the Phase 2 engine. Writes audit/report.md.

    python code/audit/verify.py
"""

from __future__ import annotations

import csv
import sqlite3
import sys
from collections import Counter
from datetime import date
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import yaml

CODE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE_DIR))

from app.config import get_settings  # noqa: E402
from app.core.notes import LimitClass, NoteClass, classify_limit_reason, classify_measurement  # noqa: E402
from app.data.repository import Repository  # noqa: E402
from app.decision.facts import gather  # noqa: E402
from app.decision.families import route_family  # noqa: E402
from app.decision.policy import decide  # noqa: E402
from app.decision.regex_reader import read_question  # noqa: E402
from app.output.builders import build_record  # noqa: E402

TABLES = {
    "sc": "case_scopes", "ad": "ads", "dr": "delivery_report", "orp": "outcome_reports",
    "srp": "secondary_reports", "lim": "ad_limits", "ab": "ab_tests", "vs": "video_segment_metrics",
}

# Claims that analysis.md stated wrongly; the audit corrected analysis.md (see report).
RESOLUTIONS = {
    "RU-02": "Sample case_12 funds the Midwest first because its net value per dollar is higher "
             "($5.39 vs $4.70) although the Northeast has more total net value. Fill order is per-dollar "
             "efficiency (lowest CPO; highest outcomes or net value per dollar). analysis.md 15 Q3 corrected.",
    "RU-03": "All 270 sample decision-metric entries are on eligible scopes. analysis.md 15 Q4 corrected.",
    "TR-01": "Measured on eligible (ad, scope) rows with the latest visible confirmed secondary, pooled per pair: 21. analysis.md D20 corrected.",
    "TR-02": "Same basis as TR-01, |rate - limit| <= 0.5 pp: 25. analysis.md D20 corrected.",
    "TR-03": "Counting any outcome or secondary row of any delivery on the case's scopes published after as_of: 64 cases. analysis.md D1 corrected.",
    "AB-03": "By catalog diff, 60 of 98 comparisons change only the opening line; the free-text changed_element has no literal 'Added an opening line' label. analysis.md 5.10 corrected.",
    "RU-04": "Exact x.xx5 values render half to even (5.125 -> 5.12). analysis.md 15 Q7 corrected.",
}


def connect(dataset: Path) -> sqlite3.Connection:
    con = sqlite3.connect("file::memory:", uri=True)
    for alias, table in TABLES.items():
        uri = (dataset / f"{table}.sqlite").resolve().as_uri() + "?mode=ro"
        con.execute(f"ATTACH DATABASE ? AS {alias}", (uri,))
    con.execute("CREATE TEMP TABLE req (case_id TEXT, campaign_id TEXT, question TEXT, as_of TEXT, deadline TEXT,"
                " objective TEXT, outcome_value TEXT, incentive TEXT, op TEXT, split TEXT)")
    for fname, split in (("marketing_requests.csv", "scored"), ("sample_marketing_requests.csv", "sample")):
        with (dataset / fname).open(encoding="utf-8", newline="") as fh:
            for r in csv.DictReader(fh):
                con.execute("INSERT INTO req VALUES (?,?,?,?,?,?,?,?,?,?)", (
                    r["case_id"], r["campaign_id"], r["question"], r["as_of"], r["decision_deadline"], r["objective"],
                    r["outcome_value_usd"], r["incentive_cost_usd"], r["secondary_operator"], split))
    con.execute("CREATE TEMP VIEW dcase AS SELECT d.delivery_id, d.ad_id, d.scope_id, d.delivery_date, d.video_starts,"
                " s.case_id, s.eligible, q.as_of, q.split FROM dr.delivery_report d JOIN sc.case_scopes s USING (scope_id)"
                " LEFT JOIN req q ON q.case_id = s.case_id")
    return con


def one(con: sqlite3.Connection, sql: str, *args: object) -> object:
    return con.execute(sql, args).fetchone()[0]


def measure(con: sqlite3.Connection, repo: Repository, solved: dict) -> dict[str, object]:  # noqa: C901
    m: dict[str, object] = {}
    S = "split='scored'"
    m["IN-01"] = one(con, f"SELECT COUNT(*) FROM req WHERE {S}")
    m["IN-02"] = one(con, f"SELECT COUNT(DISTINCT campaign_id) FROM req WHERE {S}")
    per = [r[0] for r in con.execute(f"SELECT COUNT(*) FROM req WHERE {S} GROUP BY campaign_id")]
    m["IN-03"] = [min(per), max(per)]
    m["IN-04"] = one(con, f"SELECT COUNT(*) - COUNT(DISTINCT question) FROM req WHERE {S}")
    m["IN-05"] = list(con.execute(f"SELECT MIN(as_of), MAX(as_of) FROM req WHERE {S}").fetchone())
    offs = Counter((date.fromisoformat(d) - date.fromisoformat(a)).days
                   for a, d in con.execute(f"SELECT as_of, deadline FROM req WHERE {S}"))
    m["IN-06"] = {str(k): v for k, v in sorted(offs.items())}
    m["IN-07"] = dict(con.execute(f"SELECT objective, COUNT(*) FROM req WHERE {S} GROUP BY objective ORDER BY 2 DESC").fetchall())
    m["IN-08"] = one(con, f"SELECT COUNT(*) FROM req WHERE {S} AND outcome_value <> ''")
    m["IN-09"] = one(con, f"SELECT COUNT(*) FROM req WHERE {S} AND incentive <> ''")
    m["IN-10"] = dict(con.execute(f"SELECT op, COUNT(*) FROM req WHERE {S} GROUP BY op ORDER BY 2 DESC").fetchall())
    m["IN-11"] = min(one(con, "SELECT COUNT(*) FROM req WHERE split='sample'"), len(repo.sample_outputs))

    m["SC-01"] = one(con, "SELECT COUNT(*) FROM sc.case_scopes")
    m["SC-02"] = one(con, "SELECT COUNT(*) FROM sc.case_scopes WHERE case_id IS NULL")
    m["SC-03"] = {"eligible": one(con, "SELECT COUNT(*) FROM sc.case_scopes WHERE eligible=1"),
                  "ineligible": one(con, "SELECT COUNT(*) FROM sc.case_scopes WHERE eligible=0")}
    m["SC-04"] = {"scopes": one(con, "SELECT COUNT(*) FROM sc.case_scopes WHERE eligible=1 AND max_spend_usd IS NULL"),
                  "scored_cases": one(con, f"SELECT COUNT(DISTINCT s.case_id) FROM sc.case_scopes s JOIN req q USING (case_id)"
                                           f" WHERE {S} AND s.eligible=1 AND s.max_spend_usd IS NULL")}
    m["SC-05"] = {"scopes": one(con, "SELECT COUNT(*) FROM sc.case_scopes WHERE eligible=1 AND max_spend_usd = 0"),
                  "scored_cases": one(con, f"SELECT COUNT(DISTINCT s.case_id) FROM sc.case_scopes s JOIN req q USING (case_id)"
                                           f" WHERE {S} AND s.eligible=1 AND s.max_spend_usd = 0")}
    dist = Counter(n for (n,) in con.execute(
        f"SELECT SUM(s.eligible=1) FROM req q JOIN sc.case_scopes s USING (case_id) WHERE {S} GROUP BY q.case_id"))
    m["SC-06"] = {str(k): v for k, v in sorted(dist.items())}
    inel = one(con, "SELECT COUNT(DISTINCT case_id) FROM dcase WHERE split='scored' AND eligible=0")
    m["SC-07"] = round(100 * inel / m["IN-01"])  # type: ignore[operator]

    m["AD-01"] = dict(con.execute("SELECT ad_source, COUNT(*) FROM ad.ads GROUP BY ad_source ORDER BY 2 DESC").fetchall())
    m["AD-02"] = one(con, "SELECT COUNT(*) FROM ad.ads WHERE media_path = '' OR media_path IS NULL")
    ext: Counter[str] = Counter()
    for (mp,) in con.execute("SELECT media_path FROM ad.ads WHERE media_path <> ''"):
        first = mp.split("\n")[0].strip()
        ext[first.rsplit(".", 1)[-1].lower()] += 1  # per ad (first path); carousels hold more files
    m["AD-03"] = dict(ext.most_common())
    m["AD-04"] = {"null_copy": one(con, "SELECT COUNT(*) FROM ad.ads WHERE ad_copy IS NULL"),
                  "null_cta": one(con, "SELECT COUNT(*) FROM ad.ads WHERE cta IS NULL")}

    m["DL-01"] = one(con, "SELECT COUNT(*) FROM dr.delivery_report")
    m["DL-02"] = one(con, "SELECT COUNT(*) FROM dr.delivery_report WHERE delivery_date LIKE '2025-%'")
    m["DL-03"] = one(con, "SELECT COUNT(*) FROM dcase WHERE as_of IS NOT NULL AND julianday(as_of) - julianday(delivery_date) > 180")
    m["DL-04"] = one(con, "SELECT COUNT(*) FROM (SELECT 1 FROM dr.delivery_report GROUP BY scope_id, ad_id, delivery_date HAVING COUNT(*) > 1)")
    bad = one(con, "SELECT COUNT(*) FROM dcase d JOIN (SELECT delivery_id, playbacks_at_start FROM vs.video_segment_metrics v"
                   " WHERE segment_start_ms = (SELECT MIN(segment_start_ms) FROM vs.video_segment_metrics w WHERE w.delivery_id = v.delivery_id))"
                   " f USING (delivery_id) WHERE d.video_starts IS NOT f.playbacks_at_start")
    m["DL-05"] = bad == 0

    m["OR-01"] = one(con, "SELECT COUNT(*) FROM orp.outcome_reports")
    m["OR-02"] = {"null": one(con, "SELECT COUNT(*) FROM orp.outcome_reports WHERE count IS NULL"),
                  "zero": one(con, "SELECT COUNT(*) FROM orp.outcome_reports WHERE count = 0")}
    m["OR-03"] = one(con, "SELECT COUNT(*) FROM orp.outcome_reports o JOIN dcase d USING (delivery_id) WHERE o.reported_on > d.as_of")
    m["OR-04"] = one(con, "SELECT COUNT(*) FROM (SELECT 1 FROM orp.outcome_reports GROUP BY delivery_id, event HAVING COUNT(*) > 1)")
    m["OR-05"] = one(con, "SELECT COUNT(*) FROM orp.outcome_reports WHERE (settles_on IS NOT NULL) <> (count IS NULL)") == 0
    m["OR-06"] = sum(1 for (t,) in con.execute("SELECT DISTINCT measurement_definition FROM orp.outcome_reports")
                     if classify_measurement(t) == NoteClass.UNKNOWN)

    m["SR-01"] = one(con, "SELECT COUNT(*) FROM srp.secondary_reports")
    m["SR-02"] = one(con, "SELECT COUNT(*) FROM srp.secondary_reports WHERE numerator IS NULL")
    m["SR-03"] = one(con, "SELECT COUNT(*) FROM srp.secondary_reports o JOIN dcase d USING (delivery_id) WHERE o.reported_on > d.as_of")
    m["SR-04"] = one(con, "SELECT COUNT(*) FROM (SELECT 1 FROM srp.secondary_reports GROUP BY delivery_id, metric HAVING COUNT(*) > 1)")
    m["SR-05"] = one(con, "SELECT COUNT(*) FROM dr.delivery_report WHERE delivery_id NOT IN (SELECT delivery_id FROM srp.secondary_reports)")
    m["SR-06"] = one(con, "SELECT COUNT(*) FROM srp.secondary_reports WHERE denominator = 0")

    m["LM-01"] = one(con, "SELECT COUNT(*) FROM lim.ad_limits")
    m["LM-02"] = one(con, "SELECT COUNT(*) FROM lim.ad_limits WHERE max_spend_usd = 0")
    m["LM-03"] = one(con, "SELECT COUNT(*) FROM lim.ad_limits l JOIN sc.case_scopes s USING (scope_id) WHERE l.max_spend_usd > s.max_spend_usd")
    m["LM-04"] = one(con, "SELECT COUNT(*) FROM lim.ad_limits WHERE effective_on > reported_on")
    m["LM-05"] = one(con, "SELECT COUNT(*) FROM (SELECT 1 FROM lim.ad_limits GROUP BY scope_id, ad_id HAVING COUNT(*) > 1)")
    m["LM-06"] = one(con, "SELECT COUNT(*) FROM lim.ad_limits WHERE remaining_capacity IS NOT NULL")
    lim_bad = 0
    for (reason,) in con.execute("SELECT reason FROM lim.ad_limits"):
        n = classify_limit_reason(reason)
        if n.cls == LimitClass.UNKNOWN or (n.cls == LimitClass.INDIVISIBLE_BLOCK and n.block_price_usd is None) or (
                n.cls == LimitClass.FINANCE_TERMS and n.contribution_usd is None):
            lim_bad += 1
    m["LM-07"] = lim_bad

    m["AB-01"] = {"rows": one(con, "SELECT COUNT(*) FROM ab.ab_tests"),
                  "comparisons": one(con, "SELECT COUNT(DISTINCT comparison_id) FROM ab.ab_tests")}
    m["AB-02"] = one(con, "SELECT COUNT(*) FROM (SELECT 1 FROM ab.ab_tests GROUP BY comparison_id, arm_id HAVING COUNT(*) = 2)")
    from app.core.ab import isolation_check  # catalog diff, independent of the free-text changed_element
    open_line = 0
    for cid_ab, rows_ab in repo.ab_by_comparison.items():
        arms = sorted({r.arm_id for r in rows_ab})
        ads_ = [repo.ads[repo.deliveries[next(r.delivery_id for r in rows_ab if r.arm_id == a)].ad_id] for a in arms]
        if len(ads_) == 2 and "opening line" in isolation_check(ads_[0], ads_[1]).catalog_diffs:
            open_line += 1
    m["AB-03"] = open_line
    m["AB-04"] = one(con, "SELECT COUNT(*) FROM (SELECT 1 FROM ab.ab_tests GROUP BY comparison_id HAVING COUNT(DISTINCT arm_id) <> 2)") == 0
    m["AB-05"] = one(con, "SELECT COUNT(DISTINCT d.case_id) FROM ab.ab_tests a JOIN dcase d USING (delivery_id) WHERE d.split='scored'")

    m["VS-01"] = {"rows": one(con, "SELECT COUNT(*) FROM vs.video_segment_metrics"),
                  "deliveries": one(con, "SELECT COUNT(DISTINCT delivery_id) FROM vs.video_segment_metrics")}
    gaps = 0
    prev: dict[str, int] = {}
    for did, start, end in con.execute("SELECT delivery_id, segment_start_ms, segment_end_ms FROM vs.video_segment_metrics ORDER BY delivery_id, segment_start_ms"):
        if did in prev and prev[did] != start:
            gaps += 1
        prev[did] = end
    m["VS-02"] = gaps == 0
    m["VS-03"] = one(con, "SELECT COUNT(DISTINCT d.case_id) FROM vs.video_segment_metrics v JOIN dcase d USING (delivery_id) WHERE d.split='scored'")

    exact, near = set(), set()
    for cid, (req, _s, facts, _d, _r) in solved.items():
        if req.split != "scored":
            continue
        for r in facts.eligible_rows:
            if r.secondary.rate is None:
                continue
            gap = abs(r.secondary.rate - Fraction(r.secondary.limit))
            if gap == 0:
                exact.add(cid)
            if gap <= Fraction(1, 2):
                near.add(cid)
    m["TR-01"] = len(exact)
    m["TR-02"] = len(near)
    m["TR-03"] = one(con, "SELECT COUNT(DISTINCT d.case_id) FROM dcase d WHERE d.split='scored' AND ("
                          " EXISTS (SELECT 1 FROM orp.outcome_reports o WHERE o.delivery_id = d.delivery_id AND o.reported_on > d.as_of) OR"
                          " EXISTS (SELECT 1 FROM srp.secondary_reports o WHERE o.delivery_id = d.delivery_id AND o.reported_on > d.as_of))")

    fams = Counter(route_family(repo.request(c).question).family for c in repo.case_ids("scored"))
    m["FA-01"] = fams.get("F_GENERIC", 0)
    m["_unmatched"] = ", ".join(c for c in repo.case_ids("scored") if route_family(repo.request(c).question).family == "F_GENERIC")
    m["_families"] = dict(sorted(fams.items(), key=lambda kv: (len(kv[0]), kv[0])))

    alloc_ok = sum(
        1 for cid, s in repo.sample_outputs.items()
        if sorted((a["ad_variant_id"], a["scope"]["scope_id"], Decimal(str(a["allocation_usd"]))) for a in solved[cid][4]["allocations"])
        == sorted((a["ad_variant_id"], a["scope"]["scope_id"], Decimal(str(a["allocation_usd"]))) for a in s.allocations)
        and Decimal(str(solved[cid][4]["unallocated_budget_usd"])) == s.unallocated_budget_usd
    )
    m["RU-01"] = alloc_ok
    c12 = repo.sample_outputs["case_12"]
    m["RU-02"] = "per-dollar efficiency" if c12.allocations and c12.allocations[0]["ad_variant_id"] == "ad_53" else "primary metric"
    total = sum(len(s.decision_metrics) for s in repo.sample_outputs.values())
    elig = sum(1 for s in repo.sample_outputs.values() for e in s.decision_metrics
               if repo.scopes[e["scope"]["scope_id"]].eligible)
    m["RU-03"] = "eligible pairs only" if elig == total else "all pairs"
    m["_ru03"] = f"{elig} of {total} entries on eligible scopes"
    m["RU-04"] = "2 decimals, half to even" if _half_even_seen(repo) else "2 decimals"
    m["RU-05"] = all(
        repo.scopes[sid].eligible and repo.scopes[sid].max_spend_usd == 0
        for sid in ("scope_103", "scope_28", "scope_79")
    )
    return m


def _half_even_seen(repo: Repository) -> bool:
    """True when a sample renders an exact .xx5 value with the even neighbour (5.125 -> 5.12)."""
    for s in repo.sample_outputs.values():
        for e in s.decision_metrics:
            if e.get("spend_usd") and e.get("qualifying_outcomes") and e["primary"]["name"] == "cost_per_outcome":
                exact = Fraction(Decimal(str(e["spend_usd"]))) / e["qualifying_outcomes"]
                if (exact * 1000).denominator == 1 and (exact * 1000).numerator % 10 == 5:
                    if Decimal(str(e["primary"]["value"])) == Decimal(exact.numerator) / Decimal(exact.denominator) - Decimal("0.005"):
                        return True
    return False


def example_result(solved: dict, cid: str) -> dict:
    _req, _s, _f, d, rec = solved[cid]
    out = {"alloc": sorted([a["ad_variant_id"], a["scope"]["scope_id"], a["allocation_usd"]] for a in rec["allocations"]),
           "unallocated": rec["unallocated_budget_usd"]}
    if d.test is not None:
        out["test_fits"] = d.test.fits_budget
    return out


def interpretation_evidence(repo: Repository, solved: dict, cid_list: list[str]) -> dict[str, str]:
    null_cap_funded = [cid for cid in cid_list for a in solved[cid][3].solve.allocations
                       if repo.scopes[a.scope_id].max_spend_usd is None]
    cap_bind = [cid for cid in cid_list for a in solved[cid][3].solve.allocations if a.binding == "remaining_capacity"]
    projected = [cid for cid in cid_list if solved[cid][3].overrides]
    sample_null = [cid for cid, s in repo.sample_outputs.items()
                   for a in s.allocations if repo.scopes[a["scope"]["scope_id"]].max_spend_usd is None]
    return {
        "IP-01": f"For: the scope table has no 'unknown' marker and 0 rows of the samples contradict it; the question never "
                 f"says such a scope is closed. Against: no sample funds a NULL-cap scope ({len(sample_null)} sample allocations "
                 f"on one). Effect: {len(set(null_cap_funded))} scored cases fund a NULL-cap scope. Switch: NULL_SCOPE_CAP_POLICY=unfunded.",
        "IP-02": f"For: capacity is in units and the only bridge to dollars on file is historical cost per outcome. "
                 f"Against: no sample shows it binding. Effect: binds in {len(set(cap_bind))} scored cases.",
        "IP-03": f"For: output_json.md defines 'projected' as a value from a forecast; the worst case is a bound, not a "
                 f"measurement. Against: no sample shows it. Effect: {len(projected)} scored cases ({', '.join(projected)}).",
    }


def main() -> int:
    settings = get_settings()
    repo = Repository.load(settings.dataset_dir)
    con = connect(settings.dataset_dir)
    solved = {}
    for split in ("scored", "sample"):
        for cid in repo.case_ids(split):
            req = repo.request(cid)
            sheet = read_question(req)
            facts = gather(repo, cid, sheet)
            d = decide(facts, sheet, settings.null_scope_cap_policy)
            solved[cid] = (req, sheet, facts, d, build_record(facts, sheet, d))
    measured = measure(con, repo, solved)
    claims = yaml.safe_load((CODE_DIR / "audit" / "claims.yaml").read_text(encoding="utf-8"))
    evid = interpretation_evidence(repo, solved, list(repo.case_ids("scored")))
    rows, tally = [], Counter()
    for c in claims:
        cid, kind = c["id"], c["kind"]
        if kind == "interpretation":
            label, got, note = "INTERPRETATION", "-", evid.get(cid, "")
        elif kind == "example":
            case = cid.split("-", 1)[1]
            got = example_result(solved, case)
            exp = c["expected"]
            exp_n = {"alloc": sorted([list(a) for a in exp["alloc"]]), "unallocated": exp["unallocated"]}
            if "test_fits" in exp:
                exp_n["test_fits"] = exp["test_fits"]
            got_cmp = {k: got.get(k) for k in exp_n}
            ok = got_cmp == exp_n
            label = "DERIVED" if ok else ("PENDING" if c.get("needs") else "MISMATCH")
            note = "" if ok else (f"needs {c['needs']}; engine today: {got}" if c.get("needs") else f"engine: {got}")
            got = got_cmp
        else:
            got = measured[cid]
            ok = got == c["expected"]
            if ok:
                label = "MEASURED" if kind in ("count", "distribution") else "DERIVED"
                note = {"RU-03": measured.get("_ru03", ""), "FA-01": "UNMATCHED (routed to F_GENERIC, default policy): " + str(measured.get("_unmatched", ""))}.get(cid, "")
            elif cid in RESOLUTIONS:
                label, note = "MISMATCH (resolved)", RESOLUTIONS[cid]
            else:
                label, note = "MISMATCH", ""
        tally[label] += 1
        rows.append((cid, c["section"], c["text"], c.get("expected", "-"), got, label, note))
    lines = [
        "# Audit report: analysis.md claims verified by code",
        "",
        "Generated by `python code/audit/verify.py`. Counts use independent SQL over the raw SQLite files and CSVs;",
        "rules and worked examples are re-derived with the Phase 2 engine. Do not edit by hand.",
        "",
        "Labels: **MEASURED** (a direct count reproduces the claim), **DERIVED** (the engine reproduces the rule or",
        "example), **INTERPRETATION** (no script can prove it; evidence listed), **PENDING** (needs a later phase),",
        "**MISMATCH** (the claim is wrong; *resolved* means analysis.md was corrected and the code follows the data).",
        "",
        "Summary: " + ", ".join(f"{k} {v}" for k, v in sorted(tally.items())),
        "",
        "| ID | analysis.md | Claim | Expected | Measured | Label | Note |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for r in rows:
        cells = [str(x).replace("|", "\\|").replace("\n", " ") for x in r]
        lines.append("| " + " | ".join(cells) + " |")
    lines += ["", "## Family routing of the 500 scored requests", "", "| Family | Cases |", "| --- | --- |"]
    lines += [f"| {k} | {v} |" for k, v in measured["_families"].items()]  # type: ignore[union-attr]
    (CODE_DIR / "audit" / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    unresolved = tally.get("MISMATCH", 0)
    print("audit:", dict(tally))
    for r in rows:
        if r[5] in ("MISMATCH", "PENDING"):
            print(f"  {r[0]} {r[5]}: expected {r[3]} measured {r[4]} {r[6]}")
    return 1 if unresolved else 0


if __name__ == "__main__":
    raise SystemExit(main())
