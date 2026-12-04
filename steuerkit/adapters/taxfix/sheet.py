"""Taxfix entry sheet: the return in the order of the Taxfix app's screens, for typing by hand or with the phone runner.

Writes `<out>/taxfix/entry-sheet.md` (and `estimate.md`). The section order and the field rules follow
`templates/taxfix-entry.md` (About you, Job with one payslip entry per wage-tax certificate, Income, Self-employed,
Education, Expenses, Personal details). Taxfix changes its screens, so the sheet names topics, not exact screen
texts. Entering the values with `scripts/phone.py` goes through its guardrails one command at a time.

This module imports nothing from the device layer: rendering a sheet never touches a phone.
"""
from __future__ import annotations

import math
import re
from pathlib import Path

from steuerkit.estimate import Estimate, compare_filing, estimate, render_markdown
from steuerkit.model import Employment, TaxReturn
from steuerkit.numbers import format_de as typed_amount

from ..base import (
    DESCRIPTIONS,
    ESTIMATE_NOTE,
    NOT_ADVICE,
    LineValue,
    format_amount_de,
    format_de,
    open_items,
    ref,
    values_from_return,
)

FIELD_RULES = [
    "- **Free text: at most 30 characters.** A longer text has crashed the app before. Prefer plain ASCII if an "
    "umlaut misbehaves.",
    "- **Whole-euro fields drop the cents** (they do not round): type the whole euro, rounded **down**. Where a "
    "field is known to take whole euros, this sheet gives the exact value and the value to type.",
    "- Payslip lines, capital-income lines, self-employed receipts and expenses take cents.",
    "- Amounts are written as you type them: decimal comma, no thousands separator (e.g. `663,30`).",
    "- **After each typed value, read it back on screen** (`scripts/phone.py screen` when you use the phone "
    "runner) and retype it if it did not stick.",
    "- Taxfix carries answers over from the previous year: untick or change anything this sheet does not list.",
    "- Never tap submit, plan, pay or subscribe from a script. Stop at the result screen; you decide there.",
]

# (certificate field, line of the wage-tax certificate as Taxfix shows it)
PAYSLIP = (
    ("tax_class", "Tax class"),
    ("gross_wage", "Z3 gross wage"),
    ("wage_tax", "Z4 wage tax"),
    ("soli", "Z5 solidarity surcharge"),
    ("church_tax", "Z6 church tax"),
    ("wage_replacement", "Wage replacement on the certificate (e.g. Kurzarbeitergeld)"),
    ("tax_free_commute_benefits", "Z17 / Z18 employer commute benefits"),
    ("pension_employer", "Z22a employer pension share"),
    ("pension_employee", "Z23a employee pension share"),
    ("health_employee", "Z25 health insurance (employee)"),
    ("care_employee", "Z26 care insurance (employee)"),
    ("unemployment_employee", "Z27 unemployment insurance (employee)"),
)
# concepts Taxfix asks for in whole euros (per templates/taxfix-entry.md)
_WHOLE_EURO = {"n.training", "n.travel"}


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _short(text: str, limit: int = 30) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _typed(value: float | int | str, unit: str) -> str:
    """A value as typed into Taxfix: amounts without a thousands separator ('52000,00'), the rest as usual."""
    if unit == "EUR" and isinstance(value, (int, float)):
        return typed_amount(value)
    return format_de(value, unit)


def _rows(ret: TaxReturn, values: list[LineValue], concepts: set[str] | None = None,
          prefixes: tuple[str, ...] = ()) -> list[str]:
    names = {p.id: p.name for p in ret.persons}
    out = []
    for lv in values:
        if not ((concepts and lv.concept in concepts) or (prefixes and lv.concept.startswith(prefixes))):
            continue
        who = " / ".join(x for x in (names.get(lv.person or "", ""), lv.instance) if x) or "—"
        value = _typed(lv.value, lv.unit)
        if lv.concept in _WHOLE_EURO and isinstance(lv.value, (int, float)):
            value += f" (type {math.floor(lv.value)})"
        out.append(f"| {_cell(DESCRIPTIONS[lv.concept])} | {value} | {_cell(who)} | {_cell(ref(lv, ret.year))} | "
                   f"{_cell(lv.note)} |")
    return out


def _table(rows: list[str]) -> list[str]:
    if not rows:
        return ["Nothing to enter: answer No / None of these.", ""]
    return ["| Field | Value | Person | Official form (cross-reference) | Note |", "|---|---:|---|---|---|",
            *rows, ""]


def _payslips(ret: TaxReturn) -> list[str]:
    out = []
    for p in ret.persons:
        if not p.employments:
            continue
        certs: list[Employment] = p.employments
        out += [f"#### {p.name}: {len(certs)} certificate(s), one payslip entry each (\"Enter manually\")", "",
                "| Line | " + " | ".join(f"Certificate {k + 1} ({_cell(_short(c.employer) or 'employer')})"
                                         for k, c in enumerate(certs)) + " |",
                "|---|" + "---:|" * len(certs)]
        for field, label in PAYSLIP:
            vals = [getattr(c, field) for c in certs]
            if not any(vals):
                continue
            cells = [("6" if c.tax_class == 6 else str(c.tax_class or "—")) if field == "tax_class" else typed_amount(v)
                     for c, v in zip(certs, vals, strict=True)]
            out.append(f"| {label} | " + " | ".join(cells) + " |")
        out += ["| all other lines | " + " | ".join("0" for _ in certs) + " |", "",
                "A tax class 6 certificate is its own entry with class 6. \"Another annual payslip?\": Yes after "
                "all but the last; the periods must not overlap. Check the period on each certificate.", ""]
    return out


def sheet(ret: TaxReturn, est: Estimate) -> str:
    year = ret.year
    values = values_from_return(ret)
    concepts = {lv.concept for lv in values}
    extra = open_items(ret)
    activities = ["Employed"] if any(p.employments for p in ret.persons) else []
    if any(p.businesses for p in ret.persons):
        activities.append("Freelance / self-employed")
    if "n.training" in concepts or "sa.first_education" in concepts:
        activities.append("Studied / in training")
    out = [f"# Taxfix entry sheet — tax year {year}", "",
           "> **Please read first.**", ">",
           "> - Taxfix is a product of Taxfix SE. Taxfix, ELSTER and Mein ELSTER are names or trademarks of their "
           "respective owners; steuerkit is not affiliated with, endorsed or sponsored by them.",
           "> - **Taxfix changes its screens; check each one.** The order below follows the screens as they were "
           "seen when this template was written. It does not claim to match the current app exactly.",
           f"> - **{NOT_ADVICE}**", "",
           "Type the values by hand, or step by step with the guarded phone runner `scripts/phone.py` (see the "
           "README, \"Driving the phone\"): one command at a time, every tap and typed value checked by its "
           "guardrails, and submitting and paying stay with you.", "",
           "## Field rules (every screen)", "", *FIELD_RULES, "",
           "## 1. About you", "",
           "| Screen | Answer |", "|---|---|",
           f"| Tax year | {year} |",
           f"| Married / partnership, filing jointly | {'Yes' if ret.filing == 'joint' else 'No'} |",
           f"| Main activities | {', '.join(activities) or 'check'} |",
           f"| Children | {len(ret.children) if ret.children else 'No'} |",
           f"| Other income (renting own property) | {'Yes' if any(p.rentals for p in ret.persons) else 'No'} |",
           "", "## 2. Job", ""]
    if any(p.employments for p in ret.persons):
        out += ["### 2.1 Annual payslips (wage-tax certificates)", "", *_payslips(ret)]
    out += ["### 2.2 Commute", "",
            *_table(_rows(ret, values, {"n.commute_days", "n.commute_km", "n.commute_public_transport_cost"})),
            "Distance: the shortest road route, not the app's default. Enter the total days yourself. Employer "
            "commute benefits are on the payslip (Z17 / Z18) above; do not enter them again.", "",
            "### 2.3 Work from home", "", *_table(_rows(ret, values, {"n.homeoffice_days"})),
            "### 2.4 Work items, union, trips and other work costs", "",
            *_table(_rows(ret, values, {"n.work_equipment", "n.union_fees", "n.travel", "n.other",
                                        "n.double_household", "n.employer_reimbursed"})),
            "Descriptions you type: at most 30 characters each.", "",
            "### 2.5 Insurance you paid yourself", "",
            "The contributions on the wage-tax certificate are in the payslip table above; do not enter them "
            "again. Only what your insurer or provider certifies:", "",
            *_table(_rows(ret, values, {"va.private_health", "va.other_insurance", "va.ruerup", "av.riester"})),
            "## 3. Income", "",
            "### 3.1 Wage-replacement benefits not on a wage-tax certificate", "",
            *_table(_rows(ret, values, {"est1a.wage_replacement"})),
            "### 3.2 Capital income (enter as printed on each bank certificate)", "",
            *_table(_rows(ret, values, prefixes=("kap.",)))]
    if any(p.rentals for p in ret.persons):
        out += ["### 3.3 Renting", "", *_table(_rows(ret, values, prefixes=("v.",)))]
    if any(p.businesses for p in ret.persons):
        out += ["## 4. Self-employed", "", *_table(_rows(ret, values, prefixes=("euer.",)))]
        for item in extra:
            if item.form in ("Anlage S", "Anlage G"):
                out.append(f"- {item.instance}: profit {_typed(item.value, item.unit)} ({item.form}; "
                           "Taxfix computes it from receipts and expenses). Description: at most 30 characters.")
        out.append("")
    if "n.training" in concepts or "sa.first_education" in concepts:
        out += ["## 5. Education", "",
                "Costs of a second degree or training after a first one are entered here, not under Job.", "",
                *_table(_rows(ret, values, {"n.training", "sa.first_education"})),
                "Miscellaneous education costs are whole-euro fields: type the value rounded down.", ""]
    expenses = ("sa.donations", "sa.party_donations", "sa.church_tax", "hh.", "agb.")
    out += ["## 6. Expenses", "", *_table(_rows(ret, values, prefixes=expenses))]
    if ret.children:
        out += ["## 7. Children", "", *_table(_rows(ret, values, prefixes=("kind.",)))]
    open_rest = [i for i in extra if i.form not in ("Anlage S", "Anlage G")]
    if open_rest:
        out += ["## Also check", ""]
        for item in open_rest:
            who = item.instance or ""
            out.append(f"- {item.label}: {_typed(item.value, item.unit)}" + (f" ({who})" if who else "")
                       + (f". {item.note}" if item.note else ""))
        out.append("")
    out += ["## Personal details (you type these yourself)", "",
            "Steuer-ID, Steuernummer, IBAN, address and birth dates are not in this sheet. Type or confirm them "
            "yourself; the phone runner's guardrails refuse to type into such fields or to type identifier-shaped "
            "values.", "",
            "## Stop", "",
            "Stop on the result screen and compare it with the estimate:", "",
            "| Estimate | |", "|---|---:|",
            f"| Festzusetzende Einkommensteuer | {format_amount_de(est.income_tax)} € |",
            f"| Balance (+ refund / − payment) | {format_amount_de(est.balance)} € |", "",
            "Taxfix rounds some lines and does not know losses of other years. You decide about submitting and "
            "paying.", "", "---", "", ESTIMATE_NOTE, ""]
    n = 0
    for k, line in enumerate(out):  # sections that do not apply are left out; number the rest in order
        m = re.match(r"## \d+\. ", line)
        if m:
            n += 1
            out[k] = f"## {n}. {line[m.end():]}"
    return "\n".join(out)


class TaxfixSheetAdapter:
    name = "taxfix"
    title = "Taxfix (entry sheet in screen order)"

    def render(self, ret: TaxReturn, out_dir: Path, *, est: Estimate | None = None,
               comparison: dict | None = None) -> list[Path]:
        folder = Path(out_dir) / self.name
        folder.mkdir(parents=True, exist_ok=True)
        est = est if est is not None else estimate(ret)
        if comparison is None and ret.filing == "joint":
            comparison = compare_filing(ret)
        path = folder / "entry-sheet.md"
        path.write_text(sheet(ret, est), encoding="utf-8")
        est_path = folder / "estimate.md"
        est_path.write_text(render_markdown(est, comparison), encoding="utf-8")
        return [path, est_path]
