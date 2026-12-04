"""Review plan: a markdown guide whose table rows `| id | label | value | do | reason |` carry decisions.

`do` is confirm / reject / edit → <new value> / skip / merged / "—". A later row for the same id
overrides an earlier one. A row is only applied when its value matches the ledger fact's value.
Questions are not auto-answered (the guides number them inconsistently); they stay interactive.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from steuerkit.ledger import Fact, Ledger
from steuerkit.review import _is_numeric

ID_RE = re.compile(r"[DSU]\d{3,}")
ACTIONS = ("confirm", "reject", "edit", "skip", "merged")
NUM_RE = re.compile(r"[-+−]?\d[\d,]*(?:\.\d+)?|[-+−]?\.\d+")
UNIT_RE = re.compile(r"\s+[A-Za-z]{2,5}$")


@dataclass
class PlanRow:
    id: str
    label: str
    value: str
    action: str  # one of ACTIONS, or "none" for "—"
    new_value: str | None
    line: int


@dataclass
class PlanResult:
    rows: dict[str, PlanRow] = field(default_factory=dict)  # last row per id wins
    overridden: list[tuple[str, int, int]] = field(default_factory=list)  # id, earlier line, later line
    unparsed: list[str] = field(default_factory=list)  # "line N: id (do cell)"


def _cells(line: str) -> list[str]:
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [c.strip().replace("\\|", "|") for c in parts[1:-1]] if line.strip().endswith("|") else []


def parse_plan(text: str) -> PlanResult:
    res = PlanResult()
    for n, line in enumerate(text.splitlines(), 1):
        if not line.lstrip().startswith("|"):
            continue
        c = _cells(line)
        if len(c) < 4 or not ID_RE.fullmatch(c[0]):
            continue
        do = c[3]
        m = re.match(r"(confirm|reject|skip|merged|edit)\b", do.lower())
        new = None
        if m:
            action = m.group(1)
            if action == "edit":
                em = re.match(r"edit\s*(?:→|->|=>|to)\s*(.+)", do, re.I)
                if not em:
                    res.unparsed.append(f"line {n}: {c[0]} ({do})")
                    continue
                new = em.group(1).strip().strip("`")
        elif do in ("—", "-", "–", ""):
            action = "none"
        else:
            res.unparsed.append(f"line {n}: {c[0]} ({do})")
            continue
        if c[0] in res.rows:
            res.overridden.append((c[0], res.rows[c[0]].line, n))
        res.rows[c[0]] = PlanRow(c[0], c[1], c[2], action, new, n)
    return res


def _plan_number(s: str) -> float | None:
    t = UNIT_RE.sub("", s.strip().strip("`"))
    return float(t.replace(",", "").replace("−", "-")) if NUM_RE.fullmatch(t) else None


def _norm(s: object) -> str:
    return re.sub(r"\s+", " ", str(s if s is not None else "")).strip().casefold()


def value_matches(f: Fact, plan_value: str) -> bool:
    if _is_numeric(f.unit):
        want, have = _plan_number(plan_value), f.value
        try:
            have = float(have)
        except (TypeError, ValueError):
            return False
        return want is not None and abs(want - have) <= 0.01
    pv = plan_value.strip().strip("`")
    if re.fullmatch(r"\([^()]*\)", pv):  # "(ID, masked)": the guide hides the value, nothing to compare
        return True
    a, b = _norm(pv).rstrip("….").strip(), _norm(f.value)
    # guides truncate long text, so a plan value that is the start of the ledger value counts
    return bool(a) and (a == b or (len(a) >= 8 and b.startswith(a)))


@dataclass
class PlanReport:
    apply: list[tuple[Fact, PlanRow, object]] = field(default_factory=list)  # fact, row, parsed new value
    mismatches: list[str] = field(default_factory=list)
    unknown: list[str] = field(default_factory=list)
    already: list[str] = field(default_factory=list)  # ids whose fact is no longer proposed
    user_facts: list[str] = field(default_factory=list)
    no_row: list[Fact] = field(default_factory=list)  # proposed ledger facts without a plan row
    plan: PlanResult = field(default_factory=PlanResult)


def evaluate(ledger: Ledger, plan: PlanResult) -> PlanReport:
    rep = PlanReport(plan=plan)
    for row in plan.rows.values():
        f = ledger.get(row.id)
        if f is None:
            if row.action != "none":  # "—" rows are notes such as "no longer in the ledger"
                rep.unknown.append(row.id)
        elif f.origin == "user":
            rep.user_facts.append(row.id)
        elif not value_matches(f, row.value):
            rep.mismatches.append(f"{row.id}: plan says {row.value!r}, ledger has {f.display_value()!r}")
        elif f.status != "proposed":
            rep.already.append(row.id)
        elif row.action == "edit":
            new: object = row.new_value
            if _is_numeric(f.unit):
                new = _plan_number(row.new_value or "")
                if new is None:
                    rep.mismatches.append(f"{row.id}: cannot read new value {row.new_value!r}")
                    continue
            rep.apply.append((f, row, new))
        else:
            rep.apply.append((f, row, None))
    rep.no_row = [f for f in ledger.proposed() if f.origin != "user" and f.id not in plan.rows]
    return rep


def _ids(items: list[str], limit: int = 40) -> str:
    s = ", ".join(items[:limit])
    return s + (f" … (+{len(items) - limit})" if len(items) > limit else "")


def summarise(rep: PlanReport, out: Callable[[str], None]) -> int:
    """Print the compact summary and return how many decisions would change a fact."""
    counts: dict[str, int] = {}
    for _, row, _ in rep.apply:
        counts[row.action] = counts.get(row.action, 0) + 1
    out("Plan: " + ", ".join(f"{k} {counts.get(k, 0)}" for k in ACTIONS + ("none",)) +
        f"  ({len(rep.plan.rows)} ids; {len(rep.plan.overridden)} overridden by a later row)")
    edits = [(f, new) for f, row, new in rep.apply if row.action == "edit"]
    if edits:
        out(f"Edits ({len(edits)}):")
        for f, new in edits:
            out(f"  {f.id}  {f.display_value()} -> {new}")
    if rep.mismatches:
        out(f"NOT applied, value differs from the ledger ({len(rep.mismatches)}):")
        for m in rep.mismatches:
            out("  " + m)
    if rep.unknown:
        out(f"NOT applied, id not in the ledger ({len(rep.unknown)}): {_ids(rep.unknown)}")
    if rep.user_facts:
        out(f"Left alone, your own facts: {_ids(rep.user_facts)}")
    if rep.plan.unparsed:
        out(f"Unreadable rows ignored ({len(rep.plan.unparsed)}): {_ids(rep.plan.unparsed)}")
    if rep.already:
        out(f"Already decided in the ledger, left as is ({len(rep.already)})")
    if rep.no_row:
        out(f"Proposed facts with no plan row, still for interactive review ({len(rep.no_row)}): "
            f"{_ids([f.id for f in rep.no_row])}")
    return sum(1 for _, row, _ in rep.apply if row.action in ("confirm", "reject", "edit"))


def apply_report(rep: PlanReport) -> int:
    n = 0
    for f, row, new in rep.apply:
        if row.action == "confirm":
            f.status = "confirmed"
        elif row.action == "reject":
            f.status = "rejected"
        elif row.action == "edit":
            f.value = new
            f.notes = f"{f.notes + ' — ' if f.notes else ''}value edited per plan"
            f.status = "confirmed"
        else:
            continue
        n += 1
    return n


def run_plan(ledger: Ledger, plan_path: Path, save: Callable[[], None], *,
             inp: Callable[[str], str] = input, out: Callable[[str], None] = print) -> int:
    rep = evaluate(ledger, parse_plan(Path(plan_path).read_text(encoding="utf-8")))
    n = summarise(rep, out)
    if n == 0:
        out("Nothing to apply from the plan.")
        return 0
    if inp(f"Apply these {n} decisions? [y/N] ").strip().lower() != "y":
        out("Plan not applied.")
        return 0
    apply_report(rep)
    save()
    out(f"Applied {n} decisions.")
    return n
