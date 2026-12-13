"""Phase 1: data layer against the real dataset."""

from __future__ import annotations

import shutil
import sqlite3
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.data.loaders import DatasetError
from app.data.normalize import (
    id_sort_key,
    normalize_age_band,
    normalize_cta,
    parse_date,
    split_media_paths,
    to_decimal,
    to_optional_int,
)
from app.data.repository import Repository

pytestmark = pytest.mark.unit


def test_row_counts(repo: Repository) -> None:
    c = repo.counts()
    assert c["scored_requests"] == 500 if "scored_requests" in c else len(repo.case_ids("scored")) == 500
    assert len(repo.case_ids("scored")) == 500
    assert len(repo.case_ids("sample")) == 37
    assert len(repo.sample_outputs) == 37
    assert len(repo.scopes) == 1239
    assert len(repo.ads) == 221
    assert len(repo.deliveries) == 2155
    assert len(repo.outcomes) == 4571
    assert len(repo.secondaries) == 2193
    assert len(repo.limits) == 792
    assert len(repo.ab_rows) == 210
    assert len(repo.ab_by_comparison) == 98
    assert len(repo.segments) == 594
    assert len(repo.briefs) == 30
    assert len(repo.media) == 88


def test_integrity(repo: Repository) -> None:
    assert repo.integrity_problems() == []


def test_load_time(repo: Repository) -> None:
    assert repo.load_seconds < 2.0


def test_header_matches_contract(repo: Repository) -> None:
    from app.output.contract import HEADER

    assert repo.output_header == HEADER


def test_peer_scopes_have_no_case(repo: Repository) -> None:
    peers = repo.peer_scopes()
    assert len(peers) == 45
    assert all(s.is_peer for s in peers)


def test_every_case_has_scopes_and_brief(repo: Repository) -> None:
    for cid in repo.case_ids("scored"):
        req = repo.request(cid)
        assert repo.scopes_for_case(cid), cid
        assert repo.brief_for(req.campaign_id) is not None, cid


def test_deliveries_sorted_by_date(repo: Repository) -> None:
    for ds in repo.deliveries_by_scope.values():
        keys = [(d.delivery_date, id_sort_key(d.delivery_id)) for d in ds]
        assert keys == sorted(keys)


def test_normalizers() -> None:
    assert parse_date("2026-05-26") == date(2026, 5, 26)
    assert to_decimal("1024.2") == Decimal("1024.2")
    assert to_decimal(0.1) == Decimal("0.1")
    assert to_optional_int(None) is None
    assert to_optional_int(0) == 0
    assert normalize_age_band("25–34") == "25-34"
    assert normalize_cta("  Order Now ") == normalize_cta("order now")
    assert split_media_paths(None) == ()
    assert split_media_paths("") == ()
    assert split_media_paths("media/a.png\nmedia/b.mp4") == ("media/a.png", "media/b.mp4")
    assert sorted(["ad_10", "ad_2", "ad_1"], key=id_sort_key) == ["ad_1", "ad_2", "ad_10"]


def _copy_tables(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True)
    for p in src.iterdir():
        if p.is_file():
            shutil.copy2(p, dst / p.name)
    shutil.copytree(src / "campaign_briefs", dst / "campaign_briefs")
    (dst / "media").mkdir()


def test_fail_fast_missing_column(repo: Repository, tmp_path: Path) -> None:
    broken = tmp_path / "dataset"
    _copy_tables(repo.dataset_dir, broken)
    with sqlite3.connect(broken / "ad_limits.sqlite") as con:
        con.execute("ALTER TABLE ad_limits DROP COLUMN reason")
    with pytest.raises(DatasetError, match="missing columns"):
        Repository.load(broken)


def test_fail_fast_missing_file(repo: Repository, tmp_path: Path) -> None:
    broken = tmp_path / "dataset"
    _copy_tables(repo.dataset_dir, broken)
    (broken / "outcome_reports.sqlite").unlink()
    with pytest.raises(DatasetError, match="missing dataset file"):
        Repository.load(broken)


def test_missing_dataset_dir(tmp_path: Path) -> None:
    with pytest.raises(DatasetError):
        Repository.load(tmp_path / "nope")
