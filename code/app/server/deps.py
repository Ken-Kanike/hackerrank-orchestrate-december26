"""Shared request helpers."""

from __future__ import annotations

import re

from fastapi import Request

from app.data.repository import Repository
from app.runs.manager import RunManager

from .errors import ApiError

CASE_RE = re.compile(r"^case_\d+$")


def repo(request: Request) -> Repository:
    return request.app.state.repo


def manager(request: Request) -> RunManager:
    return request.app.state.manager


def check_case(repository: Repository, case_id: str) -> str:
    if not CASE_RE.match(case_id):
        raise ApiError(422, "invalid_case_id", "case_id must look like case_<number>")
    if case_id not in repository.requests:
        raise ApiError(404, "case_not_found", f"unknown case {case_id}")
    return case_id
