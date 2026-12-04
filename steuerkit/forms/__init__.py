"""Official form lines (Zeilen and Kennzahlen) of the German income-tax return.

Each entry in ``steuerkit/forms/data/<year>.json`` maps one canonical concept of the
steuerkit model to the line of the official Vordruck where it is entered, with the printed
Kennzahl (Kz), the label as printed on the form, the source PDF and its page, and how the
line was checked (see ``data/SOURCES.md``). Mein ELSTER uses the same Anlagen, Zeilen and
Kennzahlen as the printed Vordrucke.

A Kennzahl is unique only per form and line. Some concepts have more than one line in a
year: person A/B columns (``person``), or alternative rows such as Steuerklasse 6 or the two
Homeoffice variants (``variant``).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from functools import lru_cache
from importlib import resources

__all__ = [
    "CANONICAL_CONCEPTS",
    "FormLine",
    "NoFormData",
    "concepts",
    "forms",
    "lines",
    "lookup",
    "years",
]

CANONICAL_CONCEPTS: frozenset[str] = frozenset(
    {
        # Hauptvordruck ESt 1 A
        "est1a.wage_replacement",
        "est1a.filing",
        # Anlage N (and N-Doppelte Haushaltsführung)
        "n.tax_class",
        "n.gross_wage",
        "n.wage_tax",
        "n.soli",
        "n.church_tax",
        "n.wage_replacement_certificate",
        "n.commute_days",
        "n.commute_km",
        "n.commute_km_car",
        "n.commute_km_public_transport",
        "n.commute_public_transport_cost",
        "n.tax_free_commute_benefits",
        "n.homeoffice_days",
        "n.work_equipment",
        "n.training",
        "n.union_fees",
        "n.travel",
        "n.other",
        "n.employer_reimbursed",
        "n.double_household",
        # Anlage Vorsorgeaufwand
        "va.pension_employee",
        "va.pension_employer",
        "va.health_employee",
        "va.health_without_sick_pay",
        "va.care_employee",
        "va.unemployment_employee",
        "va.private_health",
        "va.employer_health_subsidy",
        "va.other_insurance",
        "va.ruerup",
        # Anlage Sonderausgaben
        "sa.church_tax_paid",
        "sa.church_tax_refunded",
        "sa.donations",
        "sa.party_donations",
        "sa.first_education",
        # Anlage Haushaltsnahe Aufwendungen
        "hh.minijob",
        "hh.services",
        "hh.craftsmen",
        # Anlage Außergewöhnliche Belastungen
        "agb.disability_degree",
        "agb.illness_costs",
        "agb.care_costs",
        "agb.other",
        "agb.reimbursed",
        # Anlage Kind
        "kind.childcare",
        "kind.school_fees",
        # Anlage KAP
        "kap.income_with_withholding",
        "kap.share_gains",
        "kap.losses_other",
        "kap.losses_shares",
        "kap.sparer_used",
        "kap.withheld_kest",
        "kap.withheld_soli",
        "kap.withheld_church",
        "kap.foreign_income",
        "kap.foreign_tax_paid",
        "kap.guenstigerpruefung",
        "kap.review_withholding",
        "kap.church_tax_not_withheld",
        # Anlage EÜR
        "euer.receipts",
        "euer.expenses",
        "euer.profit",
        # Anlage V
        "v.rent_income",
        "v.allocations",
        "v.expenses",
        "v.result",
        # Anlage AV
        "av.riester",
    }
)

_YEAR_FILE = re.compile(r"^(\d{4})\.json$")


@dataclass(frozen=True)
class FormLine:
    """One line of an official form that a canonical concept is entered in."""

    year: int
    concept: str
    form: str
    form_code: str
    line: int
    kz: str | None
    person: str | None
    variant: str | None
    label_de: str
    source_url: str
    page: int | None
    retrieved: str
    checked: str


class NoFormData(LookupError):
    """No official form data is available for the requested year."""


def _data():
    return resources.files(__name__).joinpath("data")


@lru_cache(maxsize=1)
def _years() -> tuple[int, ...]:
    found = (_YEAR_FILE.match(entry.name) for entry in _data().iterdir())
    return tuple(sorted(int(m.group(1)) for m in found if m))


def years() -> list[int]:
    """Years that have form-line data, ascending."""
    return list(_years())


@lru_cache(maxsize=None)
def _load(year: int) -> tuple[FormLine, ...]:
    if year not in _years():
        raise NoFormData(
            f"{year}: no official forms in steuerkit/forms/data "
            f"(the {year} forms are not published yet)"
        )
    raw = json.loads(_data().joinpath(f"{year}.json").read_text(encoding="utf-8"))
    return tuple(FormLine(year=year, **row) for row in raw)


def lines(year: int, form_code: str | None = None) -> list[FormLine]:
    """All mapped lines of ``year`` in form order, optionally of one form only."""
    rows = _load(year)
    if form_code is not None:
        rows = tuple(r for r in rows if r.form_code == form_code)
    return list(rows)


def lookup(
    concept: str,
    year: int,
    *,
    person: str | None = None,
    variant: str | None = None,
) -> list[FormLine]:
    """Lines where ``concept`` is entered in ``year``.

    Returns ``[]`` if the concept has no line that year. Raises :class:`NoFormData` only if
    the year has no form data at all. ``person`` and ``variant`` narrow the result when given.
    """
    out = [r for r in _load(year) if r.concept == concept]
    if person is not None:
        out = [r for r in out if r.person == person]
    if variant is not None:
        out = [r for r in out if r.variant == variant]
    return out


@lru_cache(maxsize=1)
def _forms() -> dict[str, list[dict]]:
    return json.loads(_data().joinpath("forms.json").read_text(encoding="utf-8"))


def forms(year: int) -> list[dict]:
    """The official forms of ``year``: title, form_code, source URL, version, sha256."""
    _load(year)
    return [dict(f) for f in _forms().get(str(year), [])]


def concepts() -> set[str]:
    """Canonical concepts that have at least one mapped line in any year."""
    return {r.concept for y in _years() for r in _load(y)}
