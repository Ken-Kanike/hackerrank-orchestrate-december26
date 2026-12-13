"""The published output contract (problem_statement.md, dataset/output_json.md).

``validate_record`` checks one row; ``validate_csv`` checks a written file:
header, case coverage, JSON shapes, allowed statuses, budget arithmetic and,
when a set of known IDs is given, that every cited ``source_id`` exists.
"""

from __future__ import annotations

import csv
import json
from collections.abc import Iterable
from decimal import Decimal
from pathlib import Path

HEADER = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]
JSON_COLUMNS = {
    "allocations_json": "allocations",
    "decision_metrics_json": "decision_metrics",
    "creative_recommendations_json": "creative_recommendations",
    "comparisons_json": "comparisons",
    "evidence_refs_json": "evidence_refs",
}
STATUSES = {"confirmed", "pending", "unavailable", "partial_window", "projected"}
OPERATORS = {"<=", ">="}


def _num(x: object) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _str_list(x: object) -> bool:
    return isinstance(x, list) and all(isinstance(s, str) and s for s in x)


def _metric(m: object, where: str, secondary: bool) -> list[str]:
    errs: list[str] = []
    if not isinstance(m, dict):
        return [f"{where}: not an object"]
    for k in ("name", "value", "unit", "status"):
        if k not in m:
            errs.append(f"{where}: missing {k}")
    if m.get("status") not in STATUSES:
        errs.append(f"{where}: status {m.get('status')!r} not allowed")
    if m.get("value") is not None and not _num(m.get("value")):
        errs.append(f"{where}: value must be a number or null")
    if secondary:
        if m.get("operator") not in OPERATORS:
            errs.append(f"{where}: operator {m.get('operator')!r}")
        if not _num(m.get("limit")):
            errs.append(f"{where}: limit must be a number")
        if m.get("meets_limit") not in (True, False, None):
            errs.append(f"{where}: meets_limit must be true, false or null")
        if m.get("value") is None and m.get("meets_limit") is not None and m.get("status") == "pending":
            errs.append(f"{where}: pending value cannot decide meets_limit")
    return errs


def validate_record(rec: dict, budget_usd: Decimal | None = None, known_ids: frozenset[str] | None = None) -> list[str]:
    """``rec`` holds Python objects: lists for the JSON columns, a number for the budget."""
    cid = rec.get("case_id", "?")
    errs: list[str] = []
    allocs = rec.get("allocations")
    if not isinstance(allocs, list):
        return [f"{cid}: allocations must be a list"]
    total = Decimal(0)
    seen = set()
    for i, a in enumerate(allocs):
        w = f"{cid}: allocations[{i}]"
        if not isinstance(a, dict) or not isinstance(a.get("ad_variant_id"), str):
            errs.append(f"{w}: ad_variant_id must be a string")
            continue
        sid = (a.get("scope") or {}).get("scope_id") if isinstance(a.get("scope"), dict) else None
        if not isinstance(sid, str):
            errs.append(f"{w}: scope.scope_id must be a string")
        amt = a.get("allocation_usd")
        if not _num(amt) or amt <= 0:
            errs.append(f"{w}: allocation_usd must be a positive number")
        else:
            total += Decimal(str(amt))
        key = (a.get("ad_variant_id"), sid)
        if key in seen:
            errs.append(f"{w}: duplicate allocation for {key}")
        seen.add(key)
    un = rec.get("unallocated_budget_usd")
    if not _num(un) or un < 0:
        errs.append(f"{cid}: unallocated_budget_usd must be a non-negative number")
    elif budget_usd is not None and total + Decimal(str(un)) != budget_usd:
        errs.append(f"{cid}: allocations {total} + unallocated {un} != budget {budget_usd}")
    for i, m in enumerate(rec.get("decision_metrics") or []):
        w = f"{cid}: decision_metrics[{i}]"
        if not isinstance(m.get("ad_variant_id"), str) or not isinstance((m.get("scope") or {}).get("scope_id"), str):
            errs.append(f"{w}: ad_variant_id and scope.scope_id required")
        errs += _metric(m.get("primary"), w + ".primary", False)
        errs += _metric(m.get("secondary"), w + ".secondary", True)
    for i, c in enumerate(rec.get("creative_recommendations") or []):
        w = f"{cid}: creative_recommendations[{i}]"
        if not (c.get("ad_variant_id") is None or isinstance(c.get("ad_variant_id"), str)):
            errs.append(f"{w}: ad_variant_id must be a string or null")
        for k in ("element", "proposed_change"):
            if not isinstance(c.get(k), str) or not c.get(k):
                errs.append(f"{w}: {k} required")
    for i, c in enumerate(rec.get("comparisons") or []):
        w = f"{cid}: comparisons[{i}]"
        st = c.get("status")
        if st not in ("analyzed", "proposed"):
            errs.append(f"{w}: status {st!r}")
        for k in ("arms", "varied", "held_fixed"):
            if not _str_list(c.get(k)):
                errs.append(f"{w}: {k} must be a list of strings")
        if st == "analyzed" and not (isinstance(c.get("comparison_id"), str) and c.get("finding")):
            errs.append(f"{w}: analyzed needs comparison_id and finding")
        if st == "proposed" and (c.get("comparison_id") is not None or not c.get("decision_rule")):
            errs.append(f"{w}: proposed needs a null comparison_id and a decision_rule")
        if "estimated_cost_usd" in c:
            for k in ("available_for_test_usd", "fits_budget"):
                if k not in c:
                    errs.append(f"{w}: priced test missing {k}")
    for i, e in enumerate(rec.get("evidence_refs") or []):
        w = f"{cid}: evidence_refs[{i}]"
        if not isinstance(e.get("source_id"), str) or not isinstance(e.get("detail"), str) or not e.get("detail"):
            errs.append(f"{w}: source_id and detail required")
        elif known_ids is not None and e["source_id"] not in known_ids:
            errs.append(f"{w}: unknown source_id {e['source_id']}")
    for k in JSON_COLUMNS.values():
        if not isinstance(rec.get(k), list):
            errs.append(f"{cid}: {k} must be a list")
    if not isinstance(rec.get("rationale"), str) or not rec["rationale"].strip():
        errs.append(f"{cid}: rationale required")
    return errs


def parse_row(row: dict[str, str]) -> dict:
    rec: dict = {"case_id": row["case_id"], "rationale": row["rationale"]}
    for col, key in JSON_COLUMNS.items():
        rec[key] = json.loads(row[col])
    un = row["unallocated_budget_usd"]
    rec["unallocated_budget_usd"] = json.loads(un) if un else None
    return rec


def validate_csv(
    path: Path,
    expected_case_ids: Iterable[str],
    budgets: dict[str, Decimal] | None = None,
    known_ids: frozenset[str] | None = None,
) -> list[str]:
    errs: list[str] = []
    raw = path.read_bytes()
    if b"\r\n" in raw:
        errs.append("file uses CRLF line endings; expected LF")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as e:
        return [f"not UTF-8: {e}"]
    reader = csv.DictReader(text.splitlines(keepends=True))
    if reader.fieldnames != HEADER:
        return [f"header {reader.fieldnames} != {HEADER}"]
    seen: list[str] = []
    for row in reader:
        try:
            rec = parse_row(row)
        except (json.JSONDecodeError, KeyError) as e:
            errs.append(f"{row.get('case_id')}: unparseable row ({e})")
            continue
        seen.append(rec["case_id"])
        errs += validate_record(rec, (budgets or {}).get(rec["case_id"]), known_ids)
    expected = list(expected_case_ids)
    if sorted(seen) != sorted(expected):
        missing = sorted(set(expected) - set(seen))
        extra = sorted(set(seen) - set(expected))
        dup = len(seen) - len(set(seen))
        errs.append(f"case coverage: {len(missing)} missing {missing[:5]}, {len(extra)} extra {extra[:5]}, {dup} duplicates")
    return errs
