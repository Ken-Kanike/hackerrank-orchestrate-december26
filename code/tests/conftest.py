"""Shared fixtures: one real repository load per test session (no mocks)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

CODE_DIR = Path(__file__).resolve().parents[1]
(CODE_DIR / ".cache").mkdir(exist_ok=True)  # parent of pytest --basetemp; stays inside the repo, gitignored
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from app.config import get_settings  # noqa: E402
from app.data.repository import Repository  # noqa: E402
from app.decision.facts import gather  # noqa: E402
from app.decision.policy import decide  # noqa: E402
from app.decision.regex_reader import read_question  # noqa: E402
from app.output.builders import build_record  # noqa: E402


@pytest.fixture(scope="session")
def repo() -> Repository:
    return Repository.load(get_settings().dataset_dir)


@pytest.fixture(scope="session")
def solved(repo: Repository):  # type: ignore[no-untyped-def]
    """Every case (scored and sample) through reader, facts, policy and builders."""
    out = {}
    for split in ("scored", "sample"):
        for cid in repo.case_ids(split):
            req = repo.request(cid)
            sheet = read_question(req)
            facts = gather(repo, cid, sheet)
            decision = decide(facts, sheet)
            out[cid] = (req, sheet, facts, decision, build_record(facts, sheet, decision))
    return out


@pytest.fixture(autouse=True)
def _isolated_verdict_store(tmp_path, monkeypatch):
    """Tests never write into the committed verdict store."""
    from app.creative import library

    monkeypatch.setattr(library, "STORE", tmp_path / "verdicts.json")
    monkeypatch.setattr(library, "_store", None)
