"""Human review: only facts you confirm here count. Confirmed facts feed the return (intake), the estimate and
the filing packages for any frontend (Mein ELSTER, generic, Taxfix)."""
from __future__ import annotations

from pathlib import Path
from typing import Callable

from steuerkit.ingest.catalog import CATEGORIES
from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.numbers import is_currency, parse_number
from steuerkit.questions import (ANSWERS_FILE, group_questions, load_answers, record, resolve_from_file,
                                strip_prefix)

NUMERIC_UNITS = {"km", "days"}  # plus every currency code, see _is_numeric


def _is_numeric(unit: str | None) -> bool:
    return unit in NUMERIC_UNITS or is_currency(unit)


def not_eur(f: Fact) -> str:
    """Visible warning for money in another currency, else empty."""
    cur = f.foreign_currency()
    return f"{cur}, NOT EUR: convert before use" if cur else ""


def _md_escape(s: object) -> str:
    return str(s if s is not None else "").replace("|", "\\|").replace("\n", " ")


def write_review_md(ledger: Ledger, path: Path) -> None:
    lines = [f"# Tax ledger {ledger.tax_year}", "",
             "Status: **proposed** = waiting for your review, "
             "**confirmed** = reviewed by you, used for the entry sheet, "
             "**merged** = bank booking matched to a receipt, **rejected** = ignored.", ""]
    for cat, label in CATEGORIES.items():
        facts = [f for f in ledger.facts if f.category == cat]
        if not facts:
            continue
        lines += [f"## {label}", "", "| ID | Status | Field | Value | Date | Source | Conf. | Notes |",
                  "|---|---|---|---|---|---|---|---|"]
        for f in facts:
            src = "; ".join(s.short() for s in f.sources) or f.origin
            quote = f.sources[0].quote if f.sources and f.sources[0].quote else ""
            note = " ".join(x for x in [f"**{not_eur(f)}**" if not_eur(f) else "", f.notes or "",
                                        f"“{quote}”" if quote else "",
                                        "receipt needed" if f.needs_receipt else ""] if x)
            lines.append(f"| {f.id} | {f.status} | {_md_escape(f.label)} | {_md_escape(f.display_value())} | "
                         f"{f.date or ''} | {_md_escape(src)} | {f.confidence:.2f} | {_md_escape(note)} |")
        lines.append("")
    if ledger.open_questions:
        lines += ["## Open questions", ""] + [f"- {q}" for q in ledger.open_questions] + [""]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _show(f: Fact, out: Callable[[str], None]) -> None:
    out("")
    out(f"{f.id}  [{CATEGORIES.get(f.category, f.category)}]  {f.label}")
    out(f"   value: {f.display_value()}" + (f"   date: {f.date}" if f.date else ""))
    if not_eur(f):
        out(f"   !! {not_eur(f)}")
    for s in f.sources:
        q = f'  “{s.quote}”' if s.quote else ""
        out(f"   source: {s.short()}{q}")
    meta = [f"origin={f.origin}", f"confidence={f.confidence:.2f}"]
    if f.needs_receipt:
        meta.append("RECEIPT NEEDED")
    out("   " + "  ".join(meta))
    if f.notes:
        out(f"   notes: {f.notes}")


def interactive_review(
    ledger: Ledger,
    save: Callable[[], None],
    *,
    inp: Callable[[str], str] = input,
    out: Callable[[str], None] = print,
    bulk_threshold: float = 0.9,
    answers_path: Path | None = None,
) -> None:
    resolved = resolve_from_file(ledger, load_answers(answers_path)) if answers_path else 0
    if resolved:
        out(f"{resolved} questions resolved from {ANSWERS_FILE}")
        save()
    proposed = ledger.proposed()
    if not proposed and not ledger.open_questions:
        out("Nothing to review.")
        return

    bulk = [f for f in proposed if f.origin == "document" and f.confidence >= bulk_threshold and not f.needs_receipt
            and not f.foreign_currency()]
    if bulk:
        out(f"\n{len(bulk)} document facts were read with confidence ≥ {bulk_threshold}:")
        for f in bulk:
            out("  " + f.one_line())
        if inp(f"Confirm all {len(bulk)} as shown? [y/N] ").strip().lower() == "y":
            for f in bulk:
                f.status = "confirmed"
            save()

    remaining = ledger.proposed()
    if remaining:
        out(f"\n{len(remaining)} fact(s) to decide one by one. Bank-statement items are only deductible "
            "if they were really for work/the listed purpose — reject anything private.")
    for f in remaining:
        _show(f, out)
        while True:
            ans = inp("   [y] confirm  [n] reject  [e] edit value  [s] skip  [q] save & quit > ").strip().lower()
            if ans == "y":
                f.status = "confirmed"
                break
            if ans == "n":
                f.status = "rejected"
                break
            if ans == "s":
                break
            if ans == "q":
                save()
                return
            if ans == "e":
                raw = inp("   new value: ").strip()
                if _is_numeric(f.unit):
                    num = parse_number(raw)
                    if num is None:
                        out("   not a number, try again")
                        continue
                    f.value = num
                else:
                    f.value = raw
                f.notes = f"{f.notes + ' — ' if f.notes else ''}value edited in review"
                f.status = "confirmed"
                break
        save()

    groups = group_questions(ledger.open_questions)
    if groups:
        out(f"\n{len(ledger.open_questions)} open question(s) in {len(groups)} group(s). "
            "Answer what you can (blank = skip).")
    for group in groups:
        head = group[0] if len(group) == 1 else strip_prefix(group[0])
        extra = f"\n  (also asked {len(group)} times, e.g. {', '.join(g.split(':')[0] for g in group[:3])})" \
            if len(group) > 1 else ""
        ans = inp(f"\n? {head}{extra}\n  answer: ").strip()
        if not ans:
            continue
        ledger.add(Fact(category="other", field="answer", label=head, value=ans, unit="text",
                        tax_year=ledger.tax_year, sources=[Source(file="review")], origin="user",
                        confidence=1.0, status="confirmed"))
        for q in group:
            record(ledger, q, ans, "answered", "review")
        ledger.open_questions = [q for q in ledger.open_questions if q not in group]
        save()
    save()
    c = len(ledger.confirmed())
    out(f"\nDone. {c} confirmed fact(s) ready for the entry sheet; {len(ledger.proposed())} still proposed.")
