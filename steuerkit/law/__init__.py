"""Sourced statutory data for German income tax (EStG, SolZG, Kirchensteuer).

Every value comes from ``steuerkit/law/data`` and carries its legal basis, source URL,
retrieval date and a verbatim quote (see ``data/SOURCES.md``). Nothing is filled in from
defaults: a key/year without a sourced entry raises :class:`NotVerified`.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources
from typing import Any

__all__ = [
    "AmbiguousParam",
    "NotVerified",
    "Param",
    "all_params",
    "cite",
    "has",
    "param",
    "value",
    "years",
]


@dataclass(frozen=True)
class Param:
    key: str
    year: int
    value: Any
    unit: str
    basis: str
    source_url: str
    retrieved: str
    quote: str
    notes: str = ""
    kind: str = "value"
    corroborating_sources: tuple[tuple[str, str], ...] = ()  # (url, verbatim quote)
    effective_from: str = ""  # ISO date when a value changes within a year, else ""


class NotVerified(LookupError):
    """No sourced value exists for this key and year."""

    def __init__(self, key: str, year: int):
        self.key = key
        self.year = year
        super().__init__(
            f"{key} is not verified for {year} (no sourced value in steuerkit/law/data)"
        )


class AmbiguousParam(LookupError):
    """The key has more than one value within the year; pass ``on=`` to choose."""


_REQUIRED = ("key", "year", "value", "unit", "basis", "source_url", "retrieved", "quote")


def _read_json(name: str) -> Any:
    text = resources.files(__name__).joinpath("data", name).read_text(encoding="utf-8")
    return json.loads(text)


def _to_param(entry: dict[str, Any]) -> Param:
    missing = [f for f in _REQUIRED if f not in entry]
    if missing:
        raise ValueError(f"params.json entry {entry.get('key')!r}/{entry.get('year')!r} lacks {missing}")
    corroborating = tuple(
        (str(c["url"]), str(c["quote"])) for c in entry.get("corroborating_sources") or ()
    )
    return Param(
        key=str(entry["key"]),
        year=int(entry["year"]),
        value=entry["value"],
        unit=str(entry["unit"]),
        basis=str(entry["basis"]),
        source_url=str(entry["source_url"]),
        retrieved=str(entry["retrieved"]),
        quote=str(entry["quote"]),
        notes=str(entry.get("notes") or ""),
        kind=str(entry.get("kind") or "value"),
        corroborating_sources=corroborating,
        effective_from=str(entry.get("effective_from") or ""),
    )


@lru_cache(maxsize=1)
def _index() -> dict[tuple[str, int], tuple[Param, ...]]:
    """(key, year) -> entries ordered by effective_from (one entry unless a value
    changes within the year)."""
    grouped: dict[tuple[str, int], list[Param]] = {}
    for entry in _read_json("params.json"):
        p = _to_param(entry)
        if p.effective_from:
            dt.date.fromisoformat(p.effective_from)  # must be an ISO date
        same = grouped.setdefault((p.key, p.year), [])
        if any(q.effective_from == p.effective_from for q in same):
            suffix = f" (effective_from {p.effective_from})" if p.effective_from else ""
            raise ValueError(f"duplicate params.json entry for {p.key}/{p.year}{suffix}")
        same.append(p)
    return {k: tuple(sorted(v, key=lambda q: q.effective_from)) for k, v in grouped.items()}


@lru_cache(maxsize=1)
def _tariff_table() -> dict[int, dict[str, Any]]:
    return {int(y): d for y, d in _read_json("tariff.json")["years"].items()}


def _tariff(year: int) -> dict[str, Any]:
    """The § 32a EStG tariff record for ``year`` (raises NotVerified if absent)."""
    try:
        return _tariff_table()[int(year)]
    except KeyError:
        raise NotVerified("income_tax_tariff", year) from None


def _as_date(on: dt.date | str) -> str:
    return (on if isinstance(on, dt.date) else dt.date.fromisoformat(str(on))).isoformat()


def param(key: str, year: int, *, on: dt.date | str | None = None) -> Param:
    """The sourced entry for ``key`` in ``year``.

    A few values change within a year (they carry ``effective_from``, e.g. the
    Umzugskosten Pauschalen). For those pass ``on`` (a date or ISO string) to get the
    entry in force on that day; without ``on`` such a key raises :class:`AmbiguousParam`.
    """
    entries = _index().get((key, int(year)))
    if not entries:
        raise NotVerified(key, year)
    if on is None:
        if len(entries) == 1:
            return entries[0]
        starts = ", ".join(p.effective_from for p in entries)
        raise AmbiguousParam(
            f"{key} has {len(entries)} values in {year} (effective from {starts}); pass on=<date>"
        )
    day = _as_date(on)
    in_force = [p for p in entries if (p.effective_from or f"{int(year)}-01-01") <= day]
    if not in_force:
        raise NotVerified(key, year)
    return in_force[-1]


def value(key: str, year: int, *, on: dt.date | str | None = None) -> Any:
    return param(key, year, on=on).value


def has(key: str, year: int) -> bool:
    return (key, int(year)) in _index()


def years() -> list[int]:
    """Years with sourced § 32a tariff data."""
    return sorted(_tariff_table())


def cite(key: str, year: int, *, on: dt.date | str | None = None) -> str:
    p = param(key, year, on=on)
    return f"{p.basis} — {p.source_url}"


def all_params() -> list[Param]:
    return [p for k in sorted(_index()) for p in _index()[k]]
