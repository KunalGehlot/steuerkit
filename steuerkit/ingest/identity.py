"""Stable identity for what ingest finds, so ids and cached model answers survive re-ingests.

A bank booking is identified by its content (date, signed amount, currency, counterparty and
purpose text, statement file name), never by its position among the other files or by a batch it
was classified in. A document fact is identified by the file's hash plus field, label, value and
date. Identical twins (two bookings on the same day for the same amount and text) get an
occurrence index, in the order they appear in their file.
"""
from __future__ import annotations

import hashlib
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


def norm_text(s: Any) -> str:
    return " ".join(str(s or "").split()).casefold()


def _norm_value(v: Any) -> str:
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float)):
        return f"{float(v) + 0.0:.2f}"
    return norm_text(v)


def _digest(*parts: str) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(p.encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()[:16]


def txn_base(t: Any) -> str:
    return _digest("txn", t.date.isoformat() if t.date else "", f"{round(t.amount, 2) + 0.0:.2f}",
                   (t.currency or "").upper(), norm_text(t.counterparty), norm_text(t.purpose),
                   norm_text(Path(t.file).stem))


def doc_fact_base(file_hash: str, field: str, label: str, value: Any, date: str | None) -> str:
    return _digest("doc", file_hash, norm_text(field), norm_text(label), _norm_value(value), date or "")


def with_occurrences(bases: Iterable[str]) -> list[str]:
    """base fingerprints -> unique fingerprints: the n-th identical base gets suffix `.n`."""
    seen: dict[str, int] = defaultdict(int)
    out = []
    for b in bases:
        out.append(f"{b}.{seen[b]}")
        seen[b] += 1
    return out


def assign_txn_fingerprints(txns: list[Any]) -> None:
    """Set `fp` on every transaction (in list order = file order). Already-set lists are left alone."""
    if txns and all(getattr(t, "fp", "") for t in txns):
        return
    by_file: dict[str, list[Any]] = defaultdict(list)
    for t in txns:
        by_file[t.file].append(t)
    for group in by_file.values():
        for t, fp in zip(group, with_occurrences(txn_base(t) for t in group), strict=True):
            t.fp = fp
