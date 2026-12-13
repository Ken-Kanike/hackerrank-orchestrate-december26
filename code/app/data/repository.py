"""In-memory, read-only repository with lookup indexes (plan.md Phase 1.3).

Built once at startup and shared by every request. All lists are sorted by
date, then by natural ID order, so every output that reads them is stable.
"""

from __future__ import annotations

import time
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from .loaders import (
    DatasetError,
    index_media,
    load_ab_tests,
    load_ads,
    load_briefs,
    load_deliveries,
    load_limits,
    load_outcomes,
    load_requests,
    load_sample_outputs,
    load_scopes,
    load_secondaries,
    load_video_segments,
    read_output_header,
)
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
from .normalize import id_sort_key

PEER_KEY = "__peer__"


def _group(items: Iterable, key) -> dict:  # type: ignore[no-untyped-def]
    out: dict = defaultdict(list)
    for it in items:
        out[key(it)].append(it)
    return dict(out)


@dataclass
class Repository:
    dataset_dir: Path
    requests: dict[str, Request]
    scopes: dict[str, Scope]
    ads: dict[str, Ad]
    deliveries: dict[str, Delivery]
    outcomes: dict[str, OutcomeReport]
    secondaries: dict[str, SecondaryReport]
    limits: dict[str, AdLimit]
    ab_rows: list[ABTestRow]
    segments: dict[str, VideoSegment]
    briefs: dict[str, Brief]
    media: dict[str, MediaFile]
    sample_outputs: dict[str, SampleOutputRow]
    output_header: list[str]
    load_seconds: float = 0.0

    # indexes
    scopes_by_case: dict[str, list[Scope]] = field(default_factory=dict)
    deliveries_by_scope: dict[str, list[Delivery]] = field(default_factory=dict)
    deliveries_by_ad: dict[str, list[Delivery]] = field(default_factory=dict)
    outcomes_by_delivery: dict[str, list[OutcomeReport]] = field(default_factory=dict)
    secondaries_by_delivery: dict[str, list[SecondaryReport]] = field(default_factory=dict)
    limits_by_scope_ad: dict[tuple[str, str], list[AdLimit]] = field(default_factory=dict)
    limits_by_scope: dict[str, list[AdLimit]] = field(default_factory=dict)
    ab_by_comparison: dict[str, list[ABTestRow]] = field(default_factory=dict)
    ab_by_delivery: dict[str, list[ABTestRow]] = field(default_factory=dict)
    segments_by_delivery: dict[str, list[VideoSegment]] = field(default_factory=dict)
    ads_by_campaign: dict[str, list[Ad]] = field(default_factory=dict)
    all_ids: frozenset[str] = frozenset()

    # ------------------------------------------------------------------ build
    @classmethod
    def load(cls, dataset_dir: Path) -> Repository:
        t0 = time.perf_counter()
        dataset_dir = Path(dataset_dir)
        if not dataset_dir.is_dir():
            raise DatasetError(f"dataset directory not found: {dataset_dir}")
        scored = load_requests(dataset_dir, "marketing_requests.csv", "scored")
        samples = load_requests(dataset_dir, "sample_marketing_requests.csv", "sample")
        requests: dict[str, Request] = {}
        for r in [*scored, *samples]:
            if r.case_id in requests:
                raise DatasetError(f"duplicate case_id {r.case_id} across request files")
            requests[r.case_id] = r
        repo = cls(
            dataset_dir=dataset_dir,
            requests=requests,
            scopes={s.scope_id: s for s in load_scopes(dataset_dir)},
            ads={a.ad_id: a for a in load_ads(dataset_dir)},
            deliveries={d.delivery_id: d for d in load_deliveries(dataset_dir)},
            outcomes={o.report_id: o for o in load_outcomes(dataset_dir)},
            secondaries={s.report_id: s for s in load_secondaries(dataset_dir)},
            limits={lim.limit_id: lim for lim in load_limits(dataset_dir)},
            ab_rows=load_ab_tests(dataset_dir),
            segments={v.segment_report_id: v for v in load_video_segments(dataset_dir)},
            briefs={b.campaign_id: b for b in load_briefs(dataset_dir)},
            media={m.rel_path: m for m in index_media(dataset_dir)},
            sample_outputs={s.case_id: s for s in load_sample_outputs(dataset_dir)},
            output_header=read_output_header(dataset_dir),
        )
        repo._build_indexes()
        repo.load_seconds = time.perf_counter() - t0
        return repo

    def _build_indexes(self) -> None:
        def sort_ids(items, attr):  # type: ignore[no-untyped-def]
            return sorted(items, key=lambda x: id_sort_key(getattr(x, attr)))

        self.scopes_by_case = {
            k: sort_ids(v, "scope_id")
            for k, v in _group(self.scopes.values(), lambda s: s.case_id or PEER_KEY).items()
        }
        dsort = lambda ds: sorted(ds, key=lambda d: (d.delivery_date, id_sort_key(d.delivery_id)))  # noqa: E731
        self.deliveries_by_scope = {k: dsort(v) for k, v in _group(self.deliveries.values(), lambda d: d.scope_id).items()}
        self.deliveries_by_ad = {k: dsort(v) for k, v in _group(self.deliveries.values(), lambda d: d.ad_id).items()}
        rsort = lambda rs: sorted(rs, key=lambda r: (r.reported_on, id_sort_key(r.report_id)))  # noqa: E731
        self.outcomes_by_delivery = {
            k: rsort(v) for k, v in _group(self.outcomes.values(), lambda o: o.delivery_id).items()
        }
        self.secondaries_by_delivery = {
            k: rsort(v) for k, v in _group(self.secondaries.values(), lambda s: s.delivery_id).items()
        }
        lsort = lambda ls: sorted(ls, key=lambda x: (x.effective_on, x.reported_on, id_sort_key(x.limit_id)))  # noqa: E731
        self.limits_by_scope_ad = {
            k: lsort(v) for k, v in _group(self.limits.values(), lambda x: (x.scope_id, x.ad_id)).items()
        }
        self.limits_by_scope = {k: lsort(v) for k, v in _group(self.limits.values(), lambda x: x.scope_id).items()}
        absort = lambda rows: sorted(rows, key=lambda r: (id_sort_key(r.arm_id), id_sort_key(r.delivery_id)))  # noqa: E731
        self.ab_by_comparison = {
            k: absort(v) for k, v in _group(self.ab_rows, lambda r: r.comparison_id).items()
        }
        self.ab_by_delivery = {k: absort(v) for k, v in _group(self.ab_rows, lambda r: r.delivery_id).items()}
        self.segments_by_delivery = {
            k: sorted(v, key=lambda s: (s.segment_start_ms, id_sort_key(s.segment_report_id)))
            for k, v in _group(self.segments.values(), lambda s: s.delivery_id).items()
        }
        self.ads_by_campaign = {
            k: sort_ids(v, "ad_id") for k, v in _group(self.ads.values(), lambda a: a.campaign_id).items()
        }
        ids: set[str] = set(self.requests)
        ids.update(self.scopes, self.ads, self.deliveries, self.outcomes, self.secondaries, self.limits,
                   self.segments, self.ab_by_comparison)
        self.all_ids = frozenset(ids)

    # ---------------------------------------------------------------- lookups
    def request(self, case_id: str) -> Request:
        return self.requests[case_id]

    def case_ids(self, split: str | None = None) -> list[str]:
        ids = [c for c, r in self.requests.items() if split is None or r.split == split]
        return sorted(ids, key=id_sort_key)

    def scopes_for_case(self, case_id: str) -> list[Scope]:
        return self.scopes_by_case.get(case_id, [])

    def peer_scopes(self) -> list[Scope]:
        return self.scopes_by_case.get(PEER_KEY, [])

    def brief_for(self, campaign_id: str) -> Brief | None:
        return self.briefs.get(campaign_id)

    def deliveries_for_scope(self, scope_id: str) -> list[Delivery]:
        return self.deliveries_by_scope.get(scope_id, [])

    def outcomes_for(self, delivery_id: str) -> list[OutcomeReport]:
        return self.outcomes_by_delivery.get(delivery_id, [])

    def secondaries_for(self, delivery_id: str) -> list[SecondaryReport]:
        return self.secondaries_by_delivery.get(delivery_id, [])

    def limits_for(self, scope_id: str, ad_id: str) -> list[AdLimit]:
        return self.limits_by_scope_ad.get((scope_id, ad_id), [])

    def segments_for(self, delivery_id: str) -> list[VideoSegment]:
        return self.segments_by_delivery.get(delivery_id, [])

    def ab_rows_for_delivery(self, delivery_id: str) -> list[ABTestRow]:
        return self.ab_by_delivery.get(delivery_id, [])

    def media_file(self, rel_path: str) -> MediaFile | None:
        return self.media.get(rel_path)

    def counts(self) -> dict[str, int]:
        return {
            "scored_requests": sum(1 for r in self.requests.values() if r.split == "scored"),
            "sample_requests": sum(1 for r in self.requests.values() if r.split == "sample"),
            "sample_outputs": len(self.sample_outputs),
            "scopes": len(self.scopes),
            "peer_scopes": len(self.peer_scopes()),
            "ads": len(self.ads),
            "deliveries": len(self.deliveries),
            "outcome_reports": len(self.outcomes),
            "secondary_reports": len(self.secondaries),
            "ad_limits": len(self.limits),
            "ab_test_rows": len(self.ab_rows),
            "ab_comparisons": len(self.ab_by_comparison),
            "video_segments": len(self.segments),
            "briefs": len(self.briefs),
            "media_files": len(self.media),
        }

    # ------------------------------------------------------------- integrity
    def integrity_problems(self) -> list[str]:
        """Foreign-key and coverage checks. An empty list means the data is consistent."""
        probs: list[str] = []
        for s in self.scopes.values():
            if s.case_id is not None and s.case_id not in self.requests:
                probs.append(f"scope {s.scope_id}: unknown case {s.case_id}")
        for d in self.deliveries.values():
            if d.scope_id not in self.scopes:
                probs.append(f"delivery {d.delivery_id}: unknown scope {d.scope_id}")
            if d.ad_id not in self.ads:
                probs.append(f"delivery {d.delivery_id}: unknown ad {d.ad_id}")
        for coll, name in ((self.outcomes, "outcome"), (self.secondaries, "secondary"), (self.segments, "segment")):
            for rid, r in coll.items():
                if r.delivery_id not in self.deliveries:
                    probs.append(f"{name} {rid}: unknown delivery {r.delivery_id}")
        for lim in self.limits.values():
            if lim.scope_id not in self.scopes:
                probs.append(f"limit {lim.limit_id}: unknown scope {lim.scope_id}")
            if lim.ad_id not in self.ads:
                probs.append(f"limit {lim.limit_id}: unknown ad {lim.ad_id}")
        for r in self.ab_rows:
            if r.delivery_id not in self.deliveries:
                probs.append(f"ab {r.comparison_id}/{r.arm_id}: unknown delivery {r.delivery_id}")
        for r in self.requests.values():
            if r.campaign_id not in self.briefs:
                probs.append(f"request {r.case_id}: no brief for {r.campaign_id}")
            if not self.scopes_for_case(r.case_id):
                probs.append(f"request {r.case_id}: no scopes")
        for a in self.ads.values():
            for p in a.media_paths:
                if p not in self.media:
                    probs.append(f"ad {a.ad_id}: media file not found {p}")
        for cid in self.sample_outputs:
            if cid not in self.requests or self.requests[cid].split != "sample":
                probs.append(f"sample_output {cid}: no matching sample request")
        return probs
