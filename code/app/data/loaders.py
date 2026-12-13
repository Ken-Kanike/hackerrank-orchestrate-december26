"""Read-only loaders for every dataset input (plan.md Phase 1.1).

SQLite files are opened with ``mode=ro&immutable=1`` so nothing can write to
them. Every file, table and column is checked; a missing one stops startup
with a message that names it.
"""

from __future__ import annotations

import csv
import json
import re
import sqlite3
from pathlib import Path

from .models import (
    ABTestRow,
    Ad,
    AdLimit,
    Brief,
    Delivery,
    MediaFile,
    OutcomeReport,
    Request,
    SampleOutputRow,
    Scope,
    SecondaryReport,
    VideoSegment,
)
from .normalize import (
    first_line,
    normalize_age_band,
    normalize_cta,
    parse_date,
    parse_optional_date,
    split_media_paths,
    to_decimal,
    to_optional_decimal,
    to_optional_int,
)


class DatasetError(RuntimeError):
    """The dataset is missing a file, table or column, or holds a bad value."""


# file -> (table, required columns)
SQLITE_SCHEMA: dict[str, tuple[str, tuple[str, ...]]] = {
    "case_scopes.sqlite": (
        "case_scopes",
        ("scope_id", "case_id", "country", "region", "audience", "platform", "channel", "device", "os",
         "language", "age_band", "eligible", "max_spend_usd"),
    ),
    "ads.sqlite": ("ads", ("ad_id", "campaign_id", "ad_copy", "cta", "media_path", "ad_source", "brand")),
    "delivery_report.sqlite": (
        "delivery_report",
        ("delivery_id", "scope_id", "delivery_date", "impressions", "clicks", "interactions", "video_starts",
         "spend_usd", "ad_id"),
    ),
    "outcome_reports.sqlite": (
        "outcome_reports",
        ("report_id", "delivery_id", "event", "stage", "count", "reported_on", "settles_on",
         "measurement_definition"),
    ),
    "secondary_reports.sqlite": (
        "secondary_reports",
        ("report_id", "delivery_id", "metric", "numerator", "denominator", "window_days", "reported_on",
         "settles_on"),
    ),
    "ad_limits.sqlite": (
        "ad_limits",
        ("limit_id", "scope_id", "ad_id", "max_spend_usd", "remaining_capacity", "effective_on", "reported_on",
         "reason"),
    ),
    "ab_tests.sqlite": (
        "ab_tests",
        ("comparison_id", "arm_id", "delivery_id", "assignment_method", "changed_element", "held_fixed",
         "reported_on"),
    ),
    "video_segment_metrics.sqlite": (
        "video_segment_metrics",
        ("segment_report_id", "delivery_id", "segment_start_ms", "segment_end_ms", "playbacks_at_start",
         "playbacks_at_end", "cta_clicks", "reported_on"),
    ),
}

REQUEST_COLUMNS = (
    "case_id", "campaign_id", "question", "as_of", "decision_deadline", "budget_usd", "objective",
    "success_event", "outcome_value_usd", "incentive_cost_usd", "secondary_metric", "secondary_operator",
    "secondary_limit_pct",
)
OUTPUT_COLUMNS = (
    "case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
    "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale",
)


def _require_file(path: Path) -> Path:
    if not path.is_file():
        raise DatasetError(f"missing dataset file: {path.name} (looked in {path.parent})")
    return path


def read_sqlite_table(dataset_dir: Path, filename: str) -> list[dict[str, object]]:
    table, columns = SQLITE_SCHEMA[filename]
    path = _require_file(dataset_dir / filename)
    uri = f"{path.resolve().as_uri()}?mode=ro&immutable=1"
    conn = sqlite3.connect(uri, uri=True)
    try:
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if table not in names:
            raise DatasetError(f"{filename}: missing table {table!r}")
        present = [r[1] for r in conn.execute(f'PRAGMA table_info("{table}")')]
        missing = [c for c in columns if c not in present]
        if missing:
            raise DatasetError(f"{filename}.{table}: missing columns {missing}")
        col_sql = ", ".join(f'"{c}"' for c in columns)
        rows = conn.execute(f'SELECT {col_sql} FROM "{table}"').fetchall()  # noqa: S608 - fixed identifiers
    finally:
        conn.close()
    return [dict(zip(columns, r, strict=True)) for r in rows]


def _wrap(fn, source: str, row_id: object):  # type: ignore[no-untyped-def]
    try:
        return fn()
    except (ValueError, TypeError, KeyError) as exc:
        raise DatasetError(f"{source}: bad row {row_id!r}: {exc}") from exc


def load_scopes(dataset_dir: Path) -> list[Scope]:
    out = []
    for r in read_sqlite_table(dataset_dir, "case_scopes.sqlite"):
        def build(r=r) -> Scope:
            elig = r["eligible"]
            return Scope(
                scope_id=str(r["scope_id"]),
                case_id=r["case_id"],  # type: ignore[arg-type]
                country=str(r["country"]),
                region=r["region"],  # type: ignore[arg-type]
                audience=str(r["audience"]),
                platform=str(r["platform"]),
                channel=str(r["channel"]),
                device=r["device"],  # type: ignore[arg-type]
                os=r["os"],  # type: ignore[arg-type]
                language=r["language"],  # type: ignore[arg-type]
                age_band=r["age_band"],  # type: ignore[arg-type]
                age_band_norm=normalize_age_band(r["age_band"]),  # type: ignore[arg-type]
                eligible=None if elig is None else bool(elig),
                max_spend_usd=to_optional_decimal(r["max_spend_usd"], field="max_spend_usd"),
            )
        out.append(_wrap(build, "case_scopes", r.get("scope_id")))
    return out


def load_ads(dataset_dir: Path) -> list[Ad]:
    out = []
    for r in read_sqlite_table(dataset_dir, "ads.sqlite"):
        def build(r=r) -> Ad:
            copy = r["ad_copy"]
            return Ad(
                ad_id=str(r["ad_id"]),
                campaign_id=str(r["campaign_id"]),
                ad_copy=copy,  # type: ignore[arg-type]
                first_line=first_line(copy),  # type: ignore[arg-type]
                cta=r["cta"],  # type: ignore[arg-type]
                cta_norm=normalize_cta(r["cta"]),  # type: ignore[arg-type]
                media_paths=split_media_paths(r["media_path"]),  # type: ignore[arg-type]
                ad_source=str(r["ad_source"]),
                brand=str(r["brand"]),
            )
        out.append(_wrap(build, "ads", r.get("ad_id")))
    return out


def load_deliveries(dataset_dir: Path) -> list[Delivery]:
    out = []
    for r in read_sqlite_table(dataset_dir, "delivery_report.sqlite"):
        def build(r=r) -> Delivery:
            return Delivery(
                delivery_id=str(r["delivery_id"]),
                scope_id=str(r["scope_id"]),
                ad_id=str(r["ad_id"]),
                delivery_date=parse_date(r["delivery_date"], field="delivery_date"),
                impressions=int(r["impressions"]),  # type: ignore[arg-type]
                clicks=int(r["clicks"]),  # type: ignore[arg-type]
                interactions=to_optional_int(r["interactions"], field="interactions"),
                video_starts=to_optional_int(r["video_starts"], field="video_starts"),
                spend_usd=to_decimal(r["spend_usd"], field="spend_usd"),
            )
        out.append(_wrap(build, "delivery_report", r.get("delivery_id")))
    return out


def load_outcomes(dataset_dir: Path) -> list[OutcomeReport]:
    out = []
    for r in read_sqlite_table(dataset_dir, "outcome_reports.sqlite"):
        def build(r=r) -> OutcomeReport:
            return OutcomeReport(
                report_id=str(r["report_id"]),
                delivery_id=str(r["delivery_id"]),
                event=str(r["event"]),
                stage=str(r["stage"]),
                count=to_optional_int(r["count"], field="count"),
                reported_on=parse_date(r["reported_on"], field="reported_on"),
                settles_on=parse_optional_date(r["settles_on"], field="settles_on"),
                measurement_definition=r["measurement_definition"],  # type: ignore[arg-type]
            )
        out.append(_wrap(build, "outcome_reports", r.get("report_id")))
    return out


def load_secondaries(dataset_dir: Path) -> list[SecondaryReport]:
    out = []
    for r in read_sqlite_table(dataset_dir, "secondary_reports.sqlite"):
        def build(r=r) -> SecondaryReport:
            return SecondaryReport(
                report_id=str(r["report_id"]),
                delivery_id=str(r["delivery_id"]),
                metric=str(r["metric"]),
                numerator=to_optional_int(r["numerator"], field="numerator"),
                denominator=to_optional_int(r["denominator"], field="denominator"),
                window_days=int(r["window_days"]),  # type: ignore[arg-type]
                reported_on=parse_date(r["reported_on"], field="reported_on"),
                settles_on=parse_optional_date(r["settles_on"], field="settles_on"),
            )
        out.append(_wrap(build, "secondary_reports", r.get("report_id")))
    return out


def load_limits(dataset_dir: Path) -> list[AdLimit]:
    out = []
    for r in read_sqlite_table(dataset_dir, "ad_limits.sqlite"):
        def build(r=r) -> AdLimit:
            return AdLimit(
                limit_id=str(r["limit_id"]),
                scope_id=str(r["scope_id"]),
                ad_id=str(r["ad_id"]),
                max_spend_usd=to_optional_decimal(r["max_spend_usd"], field="max_spend_usd"),
                remaining_capacity=to_optional_int(r["remaining_capacity"], field="remaining_capacity"),
                effective_on=parse_date(r["effective_on"], field="effective_on"),
                reported_on=parse_date(r["reported_on"], field="reported_on"),
                reason=str(r["reason"]),
            )
        out.append(_wrap(build, "ad_limits", r.get("limit_id")))
    return out


def load_ab_tests(dataset_dir: Path) -> list[ABTestRow]:
    out = []
    for r in read_sqlite_table(dataset_dir, "ab_tests.sqlite"):
        def build(r=r) -> ABTestRow:
            return ABTestRow(
                comparison_id=str(r["comparison_id"]),
                arm_id=str(r["arm_id"]),
                delivery_id=str(r["delivery_id"]),
                assignment_method=str(r["assignment_method"]),
                changed_element=str(r["changed_element"]),
                held_fixed=str(r["held_fixed"]),
                reported_on=parse_date(r["reported_on"], field="reported_on"),
            )
        out.append(_wrap(build, "ab_tests", (r.get("comparison_id"), r.get("arm_id"))))
    return out


def load_video_segments(dataset_dir: Path) -> list[VideoSegment]:
    out = []
    for r in read_sqlite_table(dataset_dir, "video_segment_metrics.sqlite"):
        def build(r=r) -> VideoSegment:
            return VideoSegment(
                segment_report_id=str(r["segment_report_id"]),
                delivery_id=str(r["delivery_id"]),
                segment_start_ms=int(r["segment_start_ms"]),  # type: ignore[arg-type]
                segment_end_ms=int(r["segment_end_ms"]),  # type: ignore[arg-type]
                playbacks_at_start=int(r["playbacks_at_start"]),  # type: ignore[arg-type]
                playbacks_at_end=int(r["playbacks_at_end"]),  # type: ignore[arg-type]
                cta_clicks=to_optional_int(r["cta_clicks"], field="cta_clicks"),
                reported_on=parse_date(r["reported_on"], field="reported_on"),
            )
        out.append(_wrap(build, "video_segment_metrics", r.get("segment_report_id")))
    return out


def _read_csv(path: Path, required: tuple[str, ...]) -> list[dict[str, str]]:
    _require_file(path)
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        header = reader.fieldnames or []
        missing = [c for c in required if c not in header]
        if missing:
            raise DatasetError(f"{path.name}: missing columns {missing}")
        return list(reader)


def load_requests(dataset_dir: Path, filename: str, split: str) -> list[Request]:
    out = []
    for r in _read_csv(dataset_dir / filename, REQUEST_COLUMNS):
        def build(r=r) -> Request:
            op = r["secondary_operator"].strip()
            if op not in ("<=", ">="):
                raise ValueError(f"unknown secondary_operator {op!r}")
            return Request(
                case_id=r["case_id"].strip(),
                campaign_id=r["campaign_id"].strip(),
                question=r["question"],
                as_of=parse_date(r["as_of"], field="as_of"),
                decision_deadline=parse_date(r["decision_deadline"], field="decision_deadline"),
                budget_usd=to_decimal(r["budget_usd"], field="budget_usd"),
                objective=r["objective"].strip(),
                success_event=r["success_event"].strip(),
                outcome_value_usd=to_optional_decimal(r["outcome_value_usd"], field="outcome_value_usd"),
                incentive_cost_usd=to_optional_decimal(r["incentive_cost_usd"], field="incentive_cost_usd"),
                secondary_metric=r["secondary_metric"].strip(),
                secondary_operator=op,
                secondary_limit_pct=to_decimal(r["secondary_limit_pct"], field="secondary_limit_pct"),
                split=split,  # type: ignore[arg-type]
            )
        out.append(_wrap(build, filename, r.get("case_id")))
    return out


def load_sample_outputs(dataset_dir: Path) -> list[SampleOutputRow]:
    """Worked sample plans. Used only for regression checks, never for scored answers."""
    out = []
    for r in _read_csv(dataset_dir / "sample_output.csv", OUTPUT_COLUMNS):
        def build(r=r) -> SampleOutputRow:
            return SampleOutputRow(
                case_id=r["case_id"],
                allocations=json.loads(r["allocations_json"]),
                unallocated_budget_usd=to_decimal(r["unallocated_budget_usd"]),
                decision_metrics=json.loads(r["decision_metrics_json"]),
                creative_recommendations=json.loads(r["creative_recommendations_json"]),
                comparisons=json.loads(r["comparisons_json"]),
                evidence_refs=json.loads(r["evidence_refs_json"]),
                rationale=r["rationale"],
            )
        out.append(_wrap(build, "sample_output.csv", r.get("case_id")))
    return out


def read_output_header(dataset_dir: Path) -> list[str]:
    path = _require_file(dataset_dir / "output.csv")
    with path.open(encoding="utf-8", newline="") as fh:
        return next(csv.reader(fh))


_CAMPAIGN_LINE = re.compile(r"\*\*Campaign ID\*\*\s*`(campaign_\d+)`")
_ZERO_BLANK = re.compile(r"\bzero\b[^.]*leave the ratio blank", re.IGNORECASE)


def parse_brief(path: Path) -> Brief:
    text = path.read_text(encoding="utf-8")
    m = _CAMPAIGN_LINE.search(text)
    if not m:
        raise DatasetError(f"campaign brief {path.name}: no 'Campaign ID' line")
    title = next((ln[2:].strip() for ln in text.splitlines() if ln.startswith("# ")), path.stem)
    sections: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for ln in text.splitlines():
        if ln.startswith("## "):
            if current is not None:
                sections[current] = "\n".join(buf).strip()
            current, buf = ln[3:].strip(), []
        elif current is not None:
            buf.append(ln)
    if current is not None:
        sections[current] = "\n".join(buf).strip()
    return Brief(
        campaign_id=m.group(1),
        slug=path.stem,
        title=title,
        text=text,
        sections=sections,
        zero_outcome_ratio_blank=bool(_ZERO_BLANK.search(text)),
    )


def load_briefs(dataset_dir: Path) -> list[Brief]:
    folder = dataset_dir / "campaign_briefs"
    if not folder.is_dir():
        raise DatasetError(f"missing dataset folder: campaign_briefs (looked in {dataset_dir})")
    briefs = [parse_brief(p) for p in sorted(folder.glob("*.md"))]
    if not briefs:
        raise DatasetError("campaign_briefs: no .md files")
    return briefs


_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
_VIDEO_EXT = {".mp4", ".mov", ".webm", ".m4v"}


def index_media(dataset_dir: Path) -> list[MediaFile]:
    """Index media files by relative path and size. Bytes are never read here."""
    root = dataset_dir / "media"
    if not root.is_dir():
        raise DatasetError(f"missing dataset folder: media (looked in {dataset_dir})")
    out = []
    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        ext = p.suffix.lower()
        kind = "image" if ext in _IMAGE_EXT else "video" if ext in _VIDEO_EXT else "other"
        out.append(MediaFile(rel_path=p.relative_to(dataset_dir).as_posix(), size_bytes=p.stat().st_size, kind=kind))
    return out
