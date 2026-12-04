"""One entry sheet for commercial tax software: the values by topic, in plain language.

Writes `<out>/generic/entry-sheet.md`. Commercial frontends ask in their own order and words, so the sheet is
grouped by topic rather than by form, and every value carries the official Anlage / Zeile / Kennzahl as a
cross-reference (from `steuerkit.forms`), which such software usually shows somewhere.
"""
from __future__ import annotations

from pathlib import Path

from steuerkit.estimate import Estimate, compare_filing, estimate, render_markdown
from steuerkit.model import TaxReturn

from .base import (
    DESCRIPTIONS,
    ESTIMATE_NOTE,
    NOT_ADVICE,
    LineValue,
    check_no_identifiers,
    format_amount_de,
    format_de,
    open_items,
    ref,
    values_from_return,
    write_package_files,
)

# Topic of every concept prefix / concept, in the order of the sheet.
TOPICS = ("Job", "Pendeln", "Homeoffice", "Versicherungen", "Kinder", "Kapitalerträge",
          "Haushaltsnahe Dienstleistungen", "Spenden", "Krankheitskosten", "Selbständige Arbeit", "Vermietung",
          "Weitere Angaben")
TOPIC_INTRO = {
    "Job": "Wage-tax certificate(s) and work expenses",
    "Pendeln": "Commuting to your first place of work",
    "Homeoffice": "Days worked from home",
    "Versicherungen": "Insurance and pension contributions",
    "Kinder": "Children",
    "Kapitalerträge": "Capital income (bank tax certificates)",
    "Haushaltsnahe Dienstleistungen": "Household services, minijobs and craftsmen",
    "Spenden": "Donations",
    "Krankheitskosten": "Illness, care, disability and other extraordinary costs",
    "Selbständige Arbeit": "Self-employment / business",
    "Vermietung": "Letting property",
    "Weitere Angaben": "Other details",
}
_BY_CONCEPT = {
    "n.commute_days": "Pendeln", "n.commute_km": "Pendeln", "n.commute_km_car": "Pendeln",
    "n.commute_km_public_transport": "Pendeln", "n.commute_public_transport_cost": "Pendeln",
    "n.tax_free_commute_benefits": "Pendeln", "n.homeoffice_days": "Homeoffice",
    "est1a.wage_replacement": "Job", "est1a.filing": "Weitere Angaben", "agb.disability_degree": "Krankheitskosten",
    "sa.donations": "Spenden", "sa.party_donations": "Spenden", "sa.church_tax_paid": "Weitere Angaben",
    "sa.church_tax_refunded": "Weitere Angaben", "sa.first_education": "Weitere Angaben",
}
_BY_PREFIX = {"n": "Job", "va": "Versicherungen", "av": "Versicherungen", "kind": "Kinder", "kap": "Kapitalerträge",
              "hh": "Haushaltsnahe Dienstleistungen", "agb": "Krankheitskosten", "euer": "Selbständige Arbeit",
              "v": "Vermietung", "sa": "Weitere Angaben", "est1a": "Weitere Angaben"}
_OPEN_TOPIC = {"Anlage S": "Selbständige Arbeit", "Anlage G": "Selbständige Arbeit", "Anlage Kind": "Kinder",
               "Anlage Außergewöhnliche Belastungen": "Krankheitskosten"}

FRONTENDS = ("WISO Steuer (Buhl Data Service GmbH), CHECK24 Steuer (Verbraucherportal Deutschland GmbH) and "
             "SteuerGo (forium GmbH)")
CHECKED_ON = "2026-12-04"


def topic(concept: str) -> str:
    return _BY_CONCEPT.get(concept) or _BY_PREFIX[concept.split(".", 1)[0]]


def _cell(text: object) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


def _who(ret: TaxReturn, person: str | None, instance: str) -> str:
    names = {p.id: p.name for p in ret.persons}
    return " / ".join(x for x in (names.get(person or "", ""), instance) if x) or "—"


def _note(ret: TaxReturn, lv: LineValue) -> str:
    if lv.concept == "sa.church_tax_paid" and lv.source != "special.church_tax_paid":
        rest = ret.special.church_tax_paid
        return (lv.note + ". If the software fills the church tax from your wage-tax certificate itself, "
                + (f"enter only the rest ({format_amount_de(rest)} €)" if rest else "enter nothing more here")
                + ", so it is not counted twice")
    return lv.note


def sheet(ret: TaxReturn, est: Estimate, values: list[LineValue]) -> str:
    year = ret.year
    out = [f"# Entry sheet for tax software — Einkommensteuer {year}", "",
           "> **Please read first.**", ">",
           f"> - For commercial tax software such as {FRONTENDS}. This sheet was **not tested against any of "
           "them**. They ask in their own order and words, may group or split fields differently and may compute "
           "differently; find each value by its meaning, and use the official Anlage / Zeile / Kennzahl to "
           f"cross-check where the software shows it. None of them documents a file import for this data (as "
           f"checked on {CHECKED_ON}), so you type the values yourself.",
           "> - WISO, CHECK24, SteuerGo, ELSTER and Mein ELSTER are names or trademarks of their respective owners. "
           "steuerkit is not affiliated with, endorsed or sponsored by them.",
           f"> - **{NOT_ADVICE}**", "",
           "Identifiers (Steuer-ID, Steuernummer, IBAN), names, birth dates and addresses are not in this sheet: "
           "type them yourself from your own documents. Amounts are in euros, German format.", ""]
    groups: dict[str, list[str]] = {t: [] for t in TOPICS}
    for lv in values:
        groups[topic(lv.concept)].append(
            f"| {_cell(DESCRIPTIONS[lv.concept])} | {format_de(lv.value, lv.unit)} | "
            f"{_cell(_who(ret, lv.person, lv.instance))} | {_cell(ref(lv, year))} | {_cell(_note(ret, lv))} |")
    for item in open_items(ret):
        t = _OPEN_TOPIC.get(item.form, "Weitere Angaben")
        where = item.form if item.form == "—" else f"{item.form}: no verified line for {year}"
        groups[t].append(f"| {_cell(item.label)} | {format_de(item.value, item.unit)} | "
                         f"{_cell(_who(ret, item.person, item.instance))} | {_cell(where)} | {_cell(item.note)} |")
    for t in TOPICS:
        if not groups[t]:
            continue
        out += [f"## {t}", "", TOPIC_INTRO[t] + ".", "",
                "| What | Value | Person | Official form (cross-reference) | Note |", "|---|---:|---|---|---|"]
        out += groups[t] + [""]
    out += ["## Compare with the software's result", "",
            "| Estimate | |", "|---|---:|",
            f"| Festzusetzende Einkommensteuer | {format_amount_de(est.income_tax)} € |",
            f"| Solidaritätszuschlag | {format_amount_de(est.soli)} € |",
            f"| Kirchensteuer | {format_amount_de(est.church_tax)} € |",
            f"| Balance (+ refund / − payment) | {format_amount_de(est.balance)} € |", "",
            "The software rounds and simplifies in its own way; a difference is a reason to look again. "
            "The full estimate is in `estimate.md` next to this sheet. "
            "You submit the return yourself, in the software, after checking it.", "",
            "---", "", ESTIMATE_NOTE, ""]
    return "\n".join(out)


class GenericAdapter:
    name = "generic"
    title = "Commercial tax software (generic entry sheet)"

    def render(self, ret: TaxReturn, out_dir: Path, *, est: Estimate | None = None,
               comparison: dict | None = None) -> list[Path]:
        check_no_identifiers(ret)
        folder = Path(out_dir) / self.name
        est = est if est is not None else estimate(ret)
        if comparison is None and ret.filing == "joint":
            comparison = compare_filing(ret)
        texts = {"entry-sheet.md": sheet(ret, est, values_from_return(ret)),
                 "estimate.md": render_markdown(est, comparison)}
        return write_package_files(folder, texts, ret)
