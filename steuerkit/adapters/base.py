"""What every filing adapter shares: the model -> canonical-concept mapping, line lookup, formatting, registry.

`values_from_return(ret)` turns a `TaxReturn` into `LineValue`s, one per value to enter, each tagged with a
canonical concept of `steuerkit.forms`, the person (A/B) it belongs to and the model path it came from. The
mapping lives in one place, the table in `values_from_return`; adapters only decide how to present it. Which
official line (Zeile, Kennzahl) a value goes on comes from `steuerkit.forms` only (`form_lines`): when a year
has no verified line for a concept the value is still listed, as "not mapped".

Values that have no canonical concept at all (e.g. the profit on Anlage S/G, whose lines cannot be verified
because those forms exist only electronically) come from `open_items(ret)`.

Adapters are looked up lazily by name in `ADAPTERS`, so this module imports none of them.
"""
from __future__ import annotations

import importlib
import math
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from steuerkit import forms
from steuerkit.forms import FormLine, NoFormData
from steuerkit.model import Person, TaxReturn

if TYPE_CHECKING:
    from steuerkit.estimate import Estimate

__all__ = [
    "ADAPTERS", "Adapter", "DESCRIPTIONS", "FORM_NAMES", "LineValue", "OpenItem", "alternative_lines",
    "form_lines", "form_name", "format_de", "format_amount_de", "get_adapter", "line_ref", "open_items",
    "placed", "ref", "render_all", "values_from_return",
]

# Units of a LineValue. Amounts are euros; the others are entered as whole numbers or as a choice.
EUR, DAYS, KM, GDB, CLASS, FLAG, CHOICE = "EUR", "days", "km", "GdB", "class", "flag", "choice"
INTEGER_UNITS = frozenset({DAYS, KM, GDB, CLASS, "months", "Pflegegrad"})


@dataclass(frozen=True)
class LineValue:
    """One value to enter, tagged with a canonical concept (`steuerkit.forms.CANONICAL_CONCEPTS`).

    `person` is "A"/"B" for a value of one person, None for the whole return. `instance` names which copy of a
    form that is filed more than once the value belongs to ("Kind 2", "Betrieb 1: …", "Objekt 1: …"); it is
    empty for Anlage N (one per person) and the forms filed once. `alternatives` lists other variants of the
    same concept whose line may fit instead (or share the amount); `note` says which applies when.
    """

    concept: str
    person: str | None
    value: float | int | str
    unit: str
    source: str
    variant: str | None = None
    note: str = ""
    instance: str = ""
    alternatives: tuple[str | None, ...] = ()


@dataclass(frozen=True)
class OpenItem:
    """A value with no canonical concept: listed for the user with the form it belongs to, never with a line."""

    form: str
    label: str
    value: float | int | str
    unit: str
    source: str
    person: str | None = None
    instance: str = ""
    note: str = ""


# Form name per concept prefix, for values whose concept has no line in the year (so no FormLine to read it from).
FORM_NAMES: dict[str, str] = {
    "est1a": "Hauptvordruck ESt 1 A",
    "n": "Anlage N",
    "va": "Anlage Vorsorgeaufwand",
    "sa": "Anlage Sonderausgaben",
    "hh": "Anlage Haushaltsnahe Aufwendungen",
    "agb": "Anlage Außergewöhnliche Belastungen",
    "kind": "Anlage Kind",
    "kap": "Anlage KAP",
    "euer": "Anlage EÜR",
    "v": "Anlage V",
    "av": "Anlage AV",
}
_FORM_NAME_OVERRIDES = {"n.double_household": "Anlage N-Doppelte Haushaltsführung (Anlage N until 2022)"}

# Plain-language description of every canonical concept (English, with the German term where it helps).
DESCRIPTIONS: dict[str, str] = {
    "est1a.wage_replacement": "Wage-replacement benefits not on a wage-tax certificate (Elterngeld, "
                              "Arbeitslosengeld, Krankengeld, Mutterschaftsgeld …)",
    "est1a.filing": "Type of assessment (Veranlagungsart) for a married couple",
    "n.tax_class": "Tax class (Steuerklasse) on the wage-tax certificate",
    "n.gross_wage": "Gross wage (Bruttoarbeitslohn)",
    "n.wage_tax": "Wage tax withheld (Lohnsteuer)",
    "n.soli": "Solidarity surcharge withheld (Solidaritätszuschlag)",
    "n.church_tax": "Church tax withheld (Kirchensteuer)",
    "n.wage_replacement_certificate": "Wage replacement on the wage-tax certificate (e.g. Kurzarbeitergeld)",
    "n.commute_days": "Days you travelled to your first place of work",
    "n.commute_km": "One-way distance to the first place of work (full km)",
    "n.commute_public_transport_cost": "Public-transport costs for the commute",
    "n.tax_free_commute_benefits": "Employer benefits for the commute (tax-free or flat-taxed)",
    "n.homeoffice_days": "Days worked from home (Homeoffice-Tagespauschale)",
    "n.work_equipment": "Work equipment (Arbeitsmittel)",
    "n.training": "Further training / second education (Fortbildungskosten)",
    "n.union_fees": "Union and professional association fees",
    "n.travel": "Business trips (Reisekosten)",
    "n.other": "Other work expenses (weitere Werbungskosten)",
    "n.employer_reimbursed": "Tax-free reimbursements by the employer",
    "n.double_household": "Second household for work (doppelte Haushaltsführung)",
    "va.pension_employee": "Statutory pension insurance, employee share",
    "va.pension_employer": "Statutory pension insurance, employer share",
    "va.health_employee": "Statutory health insurance, employee contributions",
    "va.care_employee": "Long-term care insurance, employee contributions",
    "va.unemployment_employee": "Unemployment insurance, employee contributions",
    "va.private_health": "Private health and care insurance (basic cover)",
    "va.other_insurance": "Other insurance (liability, accident, term life …)",
    "va.ruerup": "Basisrente (Rürup) contributions",
    "sa.church_tax_paid": "Church tax paid in the year (beyond withholding)",
    "sa.church_tax_refunded": "Church tax refunded in the year",
    "sa.donations": "Donations and membership fees to charities",
    "sa.party_donations": "Donations to political parties",
    "sa.first_education": "Costs of your first education or first degree",
    "hh.minijob": "Minijob in your household",
    "hh.services": "Household services (haushaltsnahe Dienstleistungen)",
    "hh.craftsmen": "Craftsmen's labour costs (Handwerkerleistungen)",
    "agb.disability_degree": "Degree of disability (Grad der Behinderung)",
    "agb.illness_costs": "Illness costs you paid yourself",
    "agb.care_costs": "Care costs (Pflegekosten)",
    "agb.other": "Other extraordinary costs",
    "agb.reimbursed": "Reimbursements for extraordinary costs (insurance and others)",
    "kind.childcare": "Childcare costs (Kinderbetreuungskosten)",
    "kind.school_fees": "School fees (Schulgeld)",
    "kap.income_with_withholding": "Capital income per bank tax certificate",
    "kap.share_gains": "of which gains from selling shares",
    "kap.losses_other": "Losses not from shares, per certificate",
    "kap.losses_shares": "Losses from selling shares, per certificate",
    "kap.sparer_used": "Saver's allowance already used by the banks (Sparer-Pauschbetrag)",
    "kap.withheld_kest": "Capital-gains tax withheld (Kapitalertragsteuer)",
    "kap.withheld_soli": "Solidarity surcharge withheld on capital income",
    "kap.withheld_church": "Church tax withheld on capital income",
    "kap.foreign_income": "Capital income without German withholding (foreign)",
    "kap.foreign_tax_paid": "Creditable foreign tax",
    "kap.guenstigerpruefung": "Ask for capital income to be taxed at the personal rate if lower (Günstigerprüfung)",
    "euer.receipts": "Business receipts (Betriebseinnahmen)",
    "euer.expenses": "Business expenses (Betriebsausgaben)",
    "euer.profit": "Profit or loss (Gewinn/Verlust)",
    "v.rent_income": "Rent received (without service charges)",
    "v.allocations": "Service charges paid by the tenant (Umlagen)",
    "v.expenses": "Expenses for the property (Werbungskosten)",
    "v.result": "Result of the property (income or loss)",
    "av.riester": "Riester contributions",
}

_NOTE_HOMEOFFICE = ("Use the line that fits: days with another workplace available, or the line for days when no "
                    "other workplace was permanently available. Enter the days on one line only.")
_NOTE_COMMUTE_BENEFITS = ("Use the line that matches your wage-tax certificate: tax-free benefits (Nr. 17) or "
                          "flat-taxed benefits (Nr. 18). Split the amount if both are printed.")
_NOTE_PRIVATE_HEALTH = ("The form has one line for the basic health insurance and one for the compulsory care "
                        "insurance: split this amount as shown on your insurer's certificate.")
_NOTE_EMPLOYER_REIMBURSED = ("The form asks for tax-free reimbursements next to the cost they cover (business "
                             "trips, meals, second household); reimbursements of other costs reduce those costs.")
_NOTE_DONATIONS = "Donations to recipients in another EU/EEA state go on their own line."
_NOTE_RENT = "Rent for rooms other than flats (e.g. commercial units) goes on its own line."


# ---------------------------------------------------------------------------------------------- the mapping

def _variants(concept: str, year: int) -> set[str | None] | None:
    """Variants of `concept` that have a line in `year`; None when the year has no form data at all."""
    try:
        return {r.variant for r in forms.lookup(concept, year)}
    except NoFormData:
        return None


def _pick(concept: str, year: int, preferred: str | None,
          others: tuple[str | None, ...]) -> tuple[str | None, tuple[str | None, ...]]:
    """The variant to use for `concept` in `year` and the alternatives that exist that year.

    A year that has only the base line (e.g. Homeoffice in 2022) gets the base line and no alternatives; a year
    without any line keeps the preferred variant (the value is then listed as not mapped).
    """
    have = _variants(concept, year)
    if not have:
        return preferred, others
    if preferred in have:
        return preferred, tuple(o for o in others if o in have)
    if None in have:
        return None, ()
    return preferred, tuple(o for o in others if o in have)


def _num(x: float) -> float | int:
    return int(x) if float(x).is_integer() else round(float(x), 2)


def _sum(items: list[tuple[str, float]]) -> tuple[float, str]:
    """Total of (path, amount) pairs and the source string naming the non-zero parts."""
    parts = [(p, a) for p, a in items if a]
    return sum(a for _, a in parts), " + ".join(p for p, _ in parts)


def _person_values(ret: TaxReturn, i: int, p: Person) -> list[LineValue]:
    year, pid, base = ret.year, p.id, f"persons[{i}]"
    out: list[LineValue] = []

    def add(concept: str, value: float, source: str, unit: str = EUR, **kw) -> None:
        if value:
            out.append(LineValue(concept, pid, _num(value) if unit != FLAG else value, unit, source, **kw))

    # Anlage N, one per employee: certificates in tax class 1-5 summed into the base line, class 6 into its own.
    regular = [(j, e) for j, e in enumerate(p.employments) if e.tax_class != 6]
    class6 = [(j, e) for j, e in enumerate(p.employments) if e.tax_class == 6]
    if regular and regular[0][1].tax_class:
        add("n.tax_class", regular[0][1].tax_class, f"{base}.employments[{regular[0][0]}].tax_class", CLASS,
            note="" if len(regular) == 1 else "tax class of the first certificate; check it against the others")
    for group, variant in ((regular, None), (class6, "tax_class_6")):
        for field, concept in (("gross_wage", "n.gross_wage"), ("wage_tax", "n.wage_tax"), ("soli", "n.soli"),
                               ("church_tax", "n.church_tax")):
            total, src = _sum([(f"{base}.employments[{j}].{field}", getattr(e, field)) for j, e in group])
            add(concept, total, src, variant=variant,
                note="sum of several certificates" if len([1 for _, e in group if getattr(e, field)]) > 1 else "")
    total, src = _sum([(f"{base}.employments[{j}].wage_replacement", e.wage_replacement)
                       for j, e in enumerate(p.employments)])
    add("n.wage_replacement_certificate", total, src)
    total, src = _sum([(f"{base}.employments[{j}].tax_free_commute_benefits", e.tax_free_commute_benefits)
                       for j, e in enumerate(p.employments)])
    variant, alts = _pick("n.tax_free_commute_benefits", year, "tax_free", ("flat_taxed",))
    add("n.tax_free_commute_benefits", total, src, variant=variant, alternatives=alts, note=_NOTE_COMMUTE_BENEFITS)

    # Werbungskosten (Anlage N)
    w, wb = p.work_expenses, f"{base}.work_expenses"
    add("n.commute_days", w.commute_days, f"{wb}.commute_days", DAYS)
    if w.commute_km:
        km = math.floor(w.commute_km)
        add("n.commute_km", km, f"{wb}.commute_km", KM,
            note="" if km == w.commute_km else "the form asks for full kilometres, rounded down")
    add("n.commute_public_transport_cost", w.commute_public_transport_cost, f"{wb}.commute_public_transport_cost")
    variant, alts = _pick("n.homeoffice_days", year, "other_workplace_available", ("no_other_workplace",))
    add("n.homeoffice_days", w.homeoffice_days, f"{wb}.homeoffice_days", DAYS, variant=variant,
        alternatives=alts, note=_NOTE_HOMEOFFICE if alts else "")
    add("n.work_equipment", w.work_equipment, f"{wb}.work_equipment")
    add("n.training", w.training, f"{wb}.training")
    add("n.union_fees", w.union_fees, f"{wb}.union_fees")
    add("n.travel", w.travel, f"{wb}.travel")
    parts = [(f"{wb}.{k}", getattr(w, k)) for k in ("other", "job_applications", "phone_internet", "moving")]
    total, src = _sum(parts)
    named = [k.rsplit(".", 1)[1].replace("_", " ") for k, a in parts if a]
    add("n.other", total, src, note="" if named == ["other"] else
        f"includes {', '.join(named)}; the form lists these on separate lines above the total")
    add("n.double_household", w.double_household, f"{wb}.double_household",
        note="the costs go on several lines (travel, accommodation, meals, other); there is no total line")
    add("n.employer_reimbursed", w.employer_reimbursed, f"{wb}.employer_reimbursed",
        alternatives=("travel", "meals", "double_household"), note=_NOTE_EMPLOYER_REIMBURSED)

    # Hauptvordruck: wage replacement outside the certificate (Progressionsvorbehalt)
    r = p.wage_replacement
    total, src = _sum([(f"{base}.wage_replacement.{k}", getattr(r, k))
                       for k in ("elterngeld", "alg1", "krankengeld", "mutterschaftsgeld", "other")])
    add("est1a.wage_replacement", total, src)

    # Anlage Vorsorgeaufwand: the employee's certificates summed per person
    for field, concept in (("pension_employee", "va.pension_employee"), ("pension_employer", "va.pension_employer"),
                           ("health_employee", "va.health_employee"), ("care_employee", "va.care_employee"),
                           ("unemployment_employee", "va.unemployment_employee")):
        total, src = _sum([(f"{base}.employments[{j}].{field}", getattr(e, field))
                           for j, e in enumerate(p.employments)])
        add(concept, total, src)
    variant, alts = _pick("va.private_health", year, None, ("care",))
    add("va.private_health", p.private_health, f"{base}.private_health", variant=variant, alternatives=alts,
        note=_NOTE_PRIVATE_HEALTH if alts else "")
    add("va.ruerup", p.ruerup, f"{base}.ruerup")
    add("av.riester", p.riester, f"{base}.riester",
        note="Anlage AV has no line for the amount: your provider reports the contributions")

    # Anlage Sonderausgaben, Außergewöhnliche Belastungen (person columns)
    add("sa.first_education", p.first_education_costs, f"{base}.first_education_costs")
    add("agb.disability_degree", p.disability_degree, f"{base}.disability_degree", GDB)

    # Anlage KAP, one per person
    c, cb = p.capital, f"{base}.capital"
    for field in ("income_with_withholding", "share_gains", "losses_other", "losses_shares"):
        add(f"kap.{field}", getattr(c, field), f"{cb}.{field}", variant="laut_steuerbescheinigung")
    for field in ("sparer_used", "withheld_kest", "withheld_soli", "withheld_church", "foreign_income",
                  "foreign_tax_paid"):
        add(f"kap.{field}", getattr(c, field), f"{cb}.{field}")
    if c.guenstigerpruefung:
        add("kap.guenstigerpruefung", 1, f"{cb}.guenstigerpruefung", FLAG)

    # Anlage EÜR, one per business (the profit also goes on Anlage S or G: see open_items)
    for j, b in enumerate(p.businesses):
        bb, inst = f"{base}.businesses[{j}]", _business_name(j, b.description)
        variant = "kleinunternehmer" if b.kleinunternehmer else "taxable"
        note = "" if b.kleinunternehmer else ("enter net receipts; the VAT charged goes on its own line of the "
                                              "Anlage EÜR")
        add("euer.receipts", b.receipts, f"{bb}.receipts", variant=variant, instance=inst, note=note)
        add("euer.receipts", b.receipts, f"{bb}.receipts", instance=inst,
            note="total of the receipt lines above; check that the form's total matches")
        add("euer.expenses", b.expenses, f"{bb}.expenses", instance=inst,
            note="the Anlage EÜR asks for the expenses by kind on the lines above this total")
        add("euer.profit", b.receipts - b.expenses, f"{bb}.receipts - {bb}.expenses", instance=inst)

    # Anlage V, one per property
    for j, rent in enumerate(p.rentals):
        rb, inst = f"{base}.rentals[{j}]", f"Objekt {j + 1}" + (f": {rent.label}" if rent.label else "")
        variant, alts = _pick("v.rent_income", year, None, ("other_rooms",))
        add("v.rent_income", rent.rent_income, f"{rb}.rent_income", variant=variant, alternatives=alts,
            instance=inst, note=_NOTE_RENT if alts else "")
        add("v.allocations", rent.allocations, f"{rb}.allocations", instance=inst)
        add("v.expenses", rent.expenses, f"{rb}.expenses", instance=inst,
            note="the expenses are entered by kind on the lines that make up this total")
        add("v.result", rent.rent_income + rent.allocations - rent.expenses,
            f"{rb}.rent_income + {rb}.allocations - {rb}.expenses", instance=inst,
            note="steuerkit computes Anlage V only roughly; check every figure")
    return out


def _business_name(j: int, description: str) -> str:
    return f"Betrieb {j + 1}" + (f": {description}" if description else "")


def _child_name(j: int, label: str) -> str:
    return label or f"Kind {j + 1}"


def values_from_return(ret: TaxReturn) -> list[LineValue]:
    """Every value of `ret` that goes on a form, mapped to canonical concepts. Zero values are left out."""
    out: list[LineValue] = []
    if ret.filing == "joint":
        out.append(LineValue("est1a.filing", None, "Zusammenveranlagung", CHOICE, "filing",
                             note="compare with the separate assessment in estimate.md before choosing"))
    for i, p in enumerate(ret.persons):
        out += _person_values(ret, i, p)

    def add(concept: str, value: float, source: str, **kw) -> None:
        if value:
            out.append(LineValue(concept, None, _num(value), EUR, source, **kw))

    # One field for the whole return (not split by person on the form)
    total, src = _sum([(f"persons[{i}].other_insurance", p.other_insurance) for i, p in enumerate(ret.persons)])
    add("va.other_insurance", total, src)
    s = ret.special
    add("sa.church_tax_paid", s.church_tax_paid, "special.church_tax_paid")
    add("sa.church_tax_refunded", s.church_tax_refunded, "special.church_tax_refunded")
    variant, alts = _pick("sa.donations", ret.year, None, ("eu_eea",))
    add("sa.donations", s.donations, "special.donations", variant=variant, alternatives=alts,
        note=_NOTE_DONATIONS if alts else "")
    add("sa.party_donations", s.party_donations, "special.party_donations")
    h = ret.household
    add("hh.minijob", h.minijob, "household.minijob")
    add("hh.services", h.services, "household.services")
    add("hh.craftsmen", h.craftsmen_labour, "household.craftsmen_labour")
    x = ret.extraordinary
    add("agb.illness_costs", x.illness_costs, "extraordinary.illness_costs")
    add("agb.care_costs", x.care_costs, "extraordinary.care_costs")
    add("agb.other", x.other, "extraordinary.other")
    if x.reimbursed:
        # one reimbursement in the model; the form asks for it next to each kind of cost
        kinds = [k for k, v in (("illness", x.illness_costs), ("care", x.care_costs), ("other", x.other)) if v]
        variant = kinds[0] if kinds else None
        add("agb.reimbursed", x.reimbursed, "extraordinary.reimbursed", variant=variant,
            alternatives=tuple(k for k in ("illness", "care", "other") if k != variant),
            note="split the reimbursement across the kinds of cost it covers" if len(kinds) != 1 else "")
    for j, c in enumerate(ret.children):
        inst = _child_name(j, c.label)
        add("kind.childcare", c.childcare_costs, f"children[{j}].childcare_costs", instance=inst)
        add("kind.school_fees", c.school_fees, f"children[{j}].school_fees", instance=inst)
    return out


def open_items(ret: TaxReturn) -> list[OpenItem]:
    """Values that have no canonical concept and so no line: listed with their form, never with a Zeile."""
    out: list[OpenItem] = []
    for i, p in enumerate(ret.persons):
        base = f"persons[{i}]"
        for j, b in enumerate(p.businesses):
            bb = f"{base}.businesses[{j}]"
            form = "Anlage S" if b.kind == "freelance" else "Anlage G"
            label = ("Gewinn aus selbständiger Arbeit (from the Anlage EÜR)" if b.kind == "freelance"
                     else "Gewinn aus Gewerbebetrieb (from the Anlage EÜR)")
            out.append(OpenItem(form, label, _num(b.receipts - b.expenses), EUR, f"{bb}.receipts - {bb}.expenses",
                                person=p.id, instance=_business_name(j, b.description)))
        if p.foreign_exempt_income:
            out.append(OpenItem("Anlage N-AUS / Anlage AUS", "Foreign income exempt under a tax treaty",
                                _num(p.foreign_exempt_income), EUR, f"{base}.foreign_exempt_income", person=p.id,
                                note="raises the rate on your other income (Progressionsvorbehalt)"))
        if p.care_for_pflegegrad:
            out.append(OpenItem("Anlage Außergewöhnliche Belastungen", "Unpaid care at home for a person with "
                                "Pflegegrad (Pflege-Pauschbetrag)", p.care_for_pflegegrad, "Pflegegrad",
                                f"{base}.care_for_pflegegrad", person=p.id))
        if p.loss_carryforward:
            out.append(OpenItem("—", "Loss carried forward from an earlier year (Verlustvortrag)",
                                _num(p.loss_carryforward), EUR, f"{base}.loss_carryforward", person=p.id,
                                note="steuerkit maps no line for it: check how the loss from your "
                                     "Verlustfeststellungsbescheid is taken into account, and that the "
                                     "assessment applies it"))
    for j, c in enumerate(ret.children):
        note = "in school, studies or training" if c.in_education else ""
        out.append(OpenItem("Anlage Kind", "Angaben zum Kind (you type name, birth date and Identifikationsnummer); "
                            "months with Kindergeld in the year", c.kindergeld_months,
                            "months", f"children[{j}].kindergeld_months", instance=_child_name(j, c.label),
                            note=note))
    if ret.single_parent:
        out.append(OpenItem("Anlage Kind", "Entlastungsbetrag für Alleinerziehende (claimed)", "Ja", CHOICE,
                            "single_parent"))
    return out


# ------------------------------------------------------------------------------------------- line lookup

def form_lines(lv: LineValue, year: int) -> list[FormLine]:
    """The verified lines of `year` where `lv` is entered; [] if there is none (or no form data for the year)."""
    return _lines(lv.concept, year, lv.variant, lv.person)


def alternative_lines(lv: LineValue, year: int) -> list[FormLine]:
    """The lines of the variants in `lv.alternatives` (another line that may fit, or share the amount)."""
    return [r for v in lv.alternatives for r in _lines(lv.concept, year, v, lv.person)]


def _lines(concept: str, year: int, variant: str | None, person: str | None) -> list[FormLine]:
    try:
        rows = forms.lookup(concept, year)
    except NoFormData:
        return []
    rows = [r for r in rows if r.variant == variant]  # lookup(variant=None) would not filter
    return [r for r in rows if r.person not in ("A", "B") or r.person == person]


def placed(ret: TaxReturn) -> tuple[list[tuple[FormLine, LineValue]], list[LineValue]]:
    """The values of `ret` split into (line, value) pairs with a verified line and values without one."""
    mapped: list[tuple[FormLine, LineValue]] = []
    unmapped: list[LineValue] = []
    for lv in values_from_return(ret):
        rows = form_lines(lv, ret.year)
        if rows:
            mapped += [(r, lv) for r in rows]
        else:
            unmapped.append(lv)
    return mapped, unmapped


def line_ref(line: FormLine) -> str:
    """'Anlage N, Zeile 5, Kz 110' (or without the Kz where the line has none)."""
    return f"{line.form}, Zeile {line.line}" + (f", Kz {line.kz}" if line.kz else "")


def ref(lv: LineValue, year: int) -> str:
    """Where `lv` goes on the official forms of `year`, or that no line could be verified."""
    rows = form_lines(lv, year)
    alts = alternative_lines(lv, year)
    if not rows:
        if alts:
            return "no single line; one of: " + "; ".join(line_ref(r) for r in alts)
        return f"{form_name(lv.concept)}: no verified line for {year}"
    out = "; ".join(line_ref(r) for r in rows)
    if alts:
        out += " (or " + "; ".join(line_ref(r) for r in alts) + ")"
    return out


def form_name(concept: str) -> str:
    """The form a concept belongs to, from the concept prefix (for values without a line in the year)."""
    return _FORM_NAME_OVERRIDES.get(concept) or FORM_NAMES[concept.split(".", 1)[0]]


# -------------------------------------------------------------------------------------------- formatting

def format_amount_de(x: float) -> str:
    """1234.56 -> '1.234,56' (thousands dot, decimal comma, two decimals)."""
    s = f"{Decimal(str(x)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP):,.2f}"
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def format_de(value: float | int | str, unit: str) -> str:
    """A value as it is typed into a German form: amounts '1.234,56'; days, km, GdB, class as integers."""
    if unit == FLAG:
        return "Ja" if value else "Nein"
    if isinstance(value, str):
        return value
    if unit in INTEGER_UNITS:
        return f"{int(value):,}".replace(",", ".")
    return format_amount_de(value)


# ------------------------------------------------------------------------------------------ shared notes

NOT_ADVICE = ("Not tax advice and no Hilfeleistung in Steuersachen: steuerkit is self-help software that arranges "
              "your own data on your own computer. It does not examine your case. You are responsible for your "
              "return and for checking every value before you send it.")
ESTIMATE_NOTE = ("The estimate is computed from your inputs with the simplifications listed in it; the Finanzamt's "
                 "assessment (Bescheid) is binding.")


# --------------------------------------------------------------------------------------- adapter registry

@runtime_checkable
class Adapter(Protocol):
    """A filing target. `render` writes its files under `out_dir/<name>/` and returns their paths."""

    name: str
    title: str

    def render(self, ret: TaxReturn, out_dir: Path, *, est: Estimate | None = None,
               comparison: dict | None = None) -> list[Path]: ...


class _Registry(Mapping[str, Adapter]):
    """name -> adapter instance; each adapter module is imported on first use, so the adapters can import this one."""

    def __init__(self, targets: dict[str, str]):
        self._targets, self._loaded = targets, {}

    def __getitem__(self, name: str) -> Adapter:
        if name not in self._loaded:
            module, cls = self._targets[name].split(":")
            self._loaded[name] = getattr(importlib.import_module(module), cls)()
        return self._loaded[name]

    def __iter__(self) -> Iterator[str]:
        return iter(self._targets)

    def __len__(self) -> int:
        return len(self._targets)


ADAPTERS: Mapping[str, Adapter] = _Registry({
    "elster": "steuerkit.adapters.elster:ElsterAdapter",
    "generic": "steuerkit.adapters.generic:GenericAdapter",
    "taxfix": "steuerkit.adapters.taxfix.sheet:TaxfixSheetAdapter",
})


def get_adapter(name: str) -> Adapter:
    if name not in ADAPTERS:
        raise ValueError(f"unknown target {name!r}; choose from {', '.join(ADAPTERS)}")
    return ADAPTERS[name]


def render_all(ret: TaxReturn, out_dir: Path, targets: tuple[str, ...] | list[str] = ("elster", "generic", "taxfix"),
               ) -> list[Path]:
    """Render the packages of `targets` under `out_dir`, sharing one estimate (and, if joint, one comparison)."""
    from steuerkit.estimate import compare_filing, estimate

    adapters = [get_adapter(t) for t in targets]
    est = estimate(ret)
    comparison = compare_filing(ret) if ret.filing == "joint" else None
    files: list[Path] = []
    for a in adapters:
        files += a.render(ret, Path(out_dir), est=est, comparison=comparison)
    return files
