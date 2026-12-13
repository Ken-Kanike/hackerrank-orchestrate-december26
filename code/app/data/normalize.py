"""Normalization helpers for raw dataset values (plan.md Phase 1.2).

Rules: dates parse strictly; money becomes ``Decimal`` from its string form;
counts stay ``int``; ``None`` stays ``None``; raw text is kept and normalized
copies are added next to it (never replacing the original).
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

_DASHES = str.maketrans({"–": "-", "—": "-", "−": "-"})
_ID_RE = re.compile(r"^(?P<prefix>[a-z\-]+)_(?P<num>\d+)$")


class DataFormatError(ValueError):
    """A dataset value does not match the expected format."""


def parse_date(value: object, *, field: str = "date") -> date:
    if isinstance(value, date):
        return value
    if not isinstance(value, str) or not value.strip():
        raise DataFormatError(f"{field}: expected ISO date, got {value!r}")
    try:
        return date.fromisoformat(value.strip())
    except ValueError as exc:
        raise DataFormatError(f"{field}: bad ISO date {value!r}") from exc


def parse_optional_date(value: object, *, field: str = "date") -> date | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return parse_date(value, field=field)


def to_decimal(value: object, *, field: str = "number") -> Decimal:
    if isinstance(value, Decimal):
        return value
    if isinstance(value, bool):
        raise DataFormatError(f"{field}: boolean is not a number")
    if isinstance(value, int | float):
        return Decimal(str(value))
    if isinstance(value, str) and value.strip():
        try:
            return Decimal(value.strip())
        except InvalidOperation as exc:
            raise DataFormatError(f"{field}: bad number {value!r}") from exc
    raise DataFormatError(f"{field}: expected number, got {value!r}")


def to_optional_decimal(value: object, *, field: str = "number") -> Decimal | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    return to_decimal(value, field=field)


def to_optional_int(value: object, *, field: str = "count") -> int | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if isinstance(value, bool):
        raise DataFormatError(f"{field}: boolean is not a count")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"-?\d+", value.strip()):
        return int(value.strip())
    raise DataFormatError(f"{field}: expected integer, got {value!r}")


def normalize_age_band(raw: str | None) -> str | None:
    """Replace en-dash and em-dash with a hyphen (analysis.md D17)."""
    if raw is None:
        return None
    return raw.translate(_DASHES).strip()


def normalize_cta(raw: str | None) -> str | None:
    """Case-insensitive CTA key. ``None`` means the ad has no CTA label."""
    if raw is None:
        return None
    return " ".join(raw.split()).casefold()


def split_media_paths(raw: str | None) -> tuple[str, ...]:
    """Split a multi-line media cell. Empty means a text-only ad (D18)."""
    if not raw:
        return ()
    return tuple(p.strip() for p in raw.replace("\r", "\n").split("\n") if p.strip())


def first_line(raw: str | None) -> str | None:
    if raw is None:
        return None
    for line in raw.split("\n"):
        if line.strip():
            return line.strip()
    return ""


def id_sort_key(identifier: str) -> tuple[str, int, str]:
    """Natural order for IDs such as ``delivery_2`` < ``delivery_10``."""
    m = _ID_RE.match(identifier or "")
    if not m:
        return (identifier or "", -1, identifier or "")
    return (m.group("prefix"), int(m.group("num")), identifier)
