"""Write output rows: UTF-8, LF, compact JSON cells, atomic replace."""

from __future__ import annotations

import csv
import io
import json
import os
from collections.abc import Iterable
from pathlib import Path

from .contract import HEADER, JSON_COLUMNS


def dumps(obj: object) -> str:
    return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def record_to_row(rec: dict) -> list[str]:
    out = []
    for col in HEADER:
        if col in JSON_COLUMNS:
            out.append(dumps(rec[JSON_COLUMNS[col]]))
        elif col == "unallocated_budget_usd":
            out.append(dumps(rec["unallocated_budget_usd"]))
        else:
            out.append(str(rec[col]))
    return out


def render_csv(records: Iterable[dict]) -> str:
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n", quoting=csv.QUOTE_MINIMAL)
    w.writerow(HEADER)
    for rec in records:
        w.writerow(record_to_row(rec))
    return buf.getvalue()


def write_csv(path: Path, records: Iterable[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as fh:
        fh.write(render_csv(records))
    os.replace(tmp, path)
    return path
