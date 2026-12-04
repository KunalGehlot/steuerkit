"""The ledger: every fact found for a tax year, with where it came from and whether you confirmed it.

Only facts with status == "confirmed" count: they feed the entry sheet and the advice. Proposed facts
wait for your review. A re-run of ingest keeps every decision, so rejected facts stay rejected.
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from steuerkit.numbers import is_currency

Origin = Literal["document", "statement", "user"]
Status = Literal["proposed", "confirmed", "rejected", "merged"]


class Source(BaseModel):
    file: str
    page: int | None = None
    locator: str | None = None  # "Zeile 3", "row 57", "Position 2"
    quote: str | None = None  # short verbatim snippet from the source

    def short(self) -> str:
        parts = [Path(self.file).name]
        if self.page:
            parts.append(f"p{self.page}")
        if self.locator:
            parts.append(self.locator)
        return " ".join(parts)


class Fact(BaseModel):
    id: str = ""
    category: str = "other"
    field: str = "other"
    label: str = ""
    value: Any = None
    unit: str | None = None  # EUR, km, days, date, text, bool
    date: str | None = None  # ISO date of the expense/payment, if any
    period: str | None = None  # e.g. "2025-10-01..2025-12-31"
    tax_year: int | None = None
    sources: list[Source] = Field(default_factory=list)
    origin: Origin = "document"
    confidence: float = 1.0
    status: Status = "proposed"
    needs_receipt: bool = False
    notes: str | None = None
    linked: list[str] = Field(default_factory=list)  # ids that corroborate or duplicate this fact
    fingerprint: str | None = None  # stable identity of the booking/document fact it came from (ingest.identity)

    def display_value(self) -> str:
        v = self.value
        if isinstance(v, float):
            v = f"{v:.2f}"
        unit = f" {self.unit}" if self.unit and self.unit not in ("text", "bool", "date") else ""
        return f"{v}{unit}"

    def foreign_currency(self) -> str | None:
        """The ISO code when this fact is money in a currency other than EUR, else None."""
        return self.unit if is_currency(self.unit) and self.unit != "EUR" else None

    def one_line(self) -> str:
        src = "; ".join(s.short() for s in self.sources[:2]) or self.origin
        extra = f" | {self.date}" if self.date else ""
        return f"{self.id} {self.category}.{self.field} = {self.display_value()} ({self.label}){extra} [{src}]"


class AnsweredQuestion(BaseModel):
    q: str
    a: str = ""
    status: Literal["answered", "skip"] = "answered"
    source: str = "review"  # "review" or "question-answers.yaml"


class Ledger(BaseModel):
    tax_year: int
    facts: list[Fact] = Field(default_factory=list)
    open_questions: list[str] = Field(default_factory=list)
    answered_questions: list[AnsweredQuestion] = Field(default_factory=list)
    # fingerprint -> id ever issued to it (an id never moves to another booking and is never reused),
    # and the highest number issued per prefix
    issued_ids: dict[str, str] = Field(default_factory=dict)
    id_high: dict[str, int] = Field(default_factory=dict)

    # ---- persistence ----
    @classmethod
    def load(cls, path: str | Path) -> "Ledger":
        return cls.model_validate_json(Path(path).read_text(encoding="utf-8"))

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(self.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(path)

    # ---- queries ----
    def get(self, fact_id: str) -> Fact | None:
        for f in self.facts:
            if f.id == fact_id:
                return f
        return None

    def confirmed(self) -> list[Fact]:
        return [f for f in self.facts if f.status == "confirmed"]

    def proposed(self) -> list[Fact]:
        return [f for f in self.facts if f.status == "proposed"]

    # ---- mutation ----
    @staticmethod
    def _split_id(fact_id: str) -> tuple[str, int] | None:
        m = re.fullmatch(r"([A-Z]+)(\d+)", fact_id)
        return (m.group(1), int(m.group(2))) if m else None

    def next_id(self, prefix: str) -> str:
        nums = [n for f in self.facts if (p := self._split_id(f.id)) and p[0] == prefix for n in [p[1]]]
        nums.append(self.id_high.get(prefix, 0))
        return f"{prefix}{max(nums) + 1:03d}"

    def register(self, fact: Fact) -> None:
        """Remember the fact's id (and fingerprint -> id) so it is never reissued to anything else."""
        if (p := self._split_id(fact.id)):
            self.id_high[p[0]] = max(self.id_high.get(p[0], 0), p[1])
        if fact.fingerprint and fact.id:
            self.issued_ids[fact.fingerprint] = fact.id

    def inherit_ids(self, other: "Ledger") -> None:
        """Take over another ledger's id history (from the previous ingest)."""
        for f in other.facts:
            other.register(f)
        self.issued_ids.update(other.issued_ids)
        for k, v in other.id_high.items():
            self.id_high[k] = max(self.id_high.get(k, 0), v)

    def adopt(self, fact: Fact) -> Fact:
        """Append a fact that already has its id (kept from an earlier run)."""
        self.register(fact)
        self.facts.append(fact)
        return fact

    def add(self, fact: Fact) -> Fact:
        if not fact.id:
            prefix = {"document": "D", "statement": "S", "user": "U"}[fact.origin]
            known = self.issued_ids.get(fact.fingerprint or "")
            # a fingerprint that comes back gets its old id; otherwise the next free number
            fact.id = known if known and self.get(known) is None else self.next_id(prefix)
        return self.adopt(fact)

    def to_json(self) -> str:
        return json.dumps(self.model_dump(), indent=2, ensure_ascii=False, default=str)
