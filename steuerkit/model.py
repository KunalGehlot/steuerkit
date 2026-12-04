"""The tool-neutral return: what you enter once, before any filing frontend sees it.

A `TaxReturn` holds one assessment year for one taxpayer (`filing: single`) or a married couple / registered
partners assessed jointly (`filing: joint`). Amounts are euros for the whole year, positive numbers; costs and
deductions are entered as positive amounts too. Fields left at their default mean "nothing to declare".

The estimator (`steuerkit.estimate`) computes from this model, and the adapters (`steuerkit.adapters`) map it to
form lines (Mein ELSTER Anlagen, Zeilen, Kennzahlen) or to a frontend's entry sheet. Nothing here is a legal
category on its own: the docstrings say which schedule a field belongs to, the law lives in `steuerkit.law`.
"""
from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

LANDS = ("BW", "BY", "BE", "BB", "HB", "HH", "HE", "MV", "NI", "NW", "RP", "SL", "SN", "ST", "SH", "TH")


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Employment(_Model):
    """One annual wage-tax certificate (Lohnsteuerbescheinigung) -> Anlage N and Anlage Vorsorgeaufwand."""

    employer: str = ""
    tax_class: int | None = Field(None, ge=1, le=6)
    gross_wage: float = 0
    wage_tax: float = 0
    soli: float = 0
    church_tax: float = 0
    pension_employer: float = 0          # employer's share, statutory pension insurance
    pension_employee: float = 0          # employee's share, statutory pension insurance
    health_employee: float = 0           # employee's statutory health insurance contributions
    care_employee: float = 0             # employee's long-term care insurance contributions
    unemployment_employee: float = 0     # employee's unemployment insurance contributions
    wage_replacement: float = 0          # e.g. Kurzarbeitergeld shown on the certificate (Progressionsvorbehalt)
    tax_free_commute_benefits: float = 0  # tax-free or flat-taxed employer benefits for the commute
    private_health_employer_subsidy: float = 0  # employer's tax-free subsidy to private health/care insurance


class WorkExpenses(_Model):
    """Werbungskosten of one employee (Anlage N). Leave all at 0 to use the Arbeitnehmer-Pauschbetrag."""

    commute_days: int = Field(0, ge=0)
    commute_km: float = Field(0, ge=0)           # shortest road distance home -> first place of work, one way
    commute_public_transport_cost: float = 0     # actual ticket costs, if higher than the distance allowance cap
    commute_by_car: bool = False                 # own or provided car: the annual 4,500 € cap does not apply
    homeoffice_days: int = Field(0, ge=0)        # days worked mainly at home (Tagespauschale)
    work_equipment: float = 0                    # Arbeitsmittel (deductible share)
    training: float = 0                          # Fortbildung; second degree / training after a first one (§ 9 Abs. 6)
    job_applications: float = 0
    phone_internet: float = 0                    # work share
    travel: float = 0                            # business trips, incl. meal allowances already computed
    moving: float = 0                            # job-related move
    double_household: float = 0                  # doppelte Haushaltsführung (flagged for a check)
    union_fees: float = 0
    other: float = 0
    employer_reimbursed: float = 0               # tax-free reimbursements of any of the above


class WageReplacement(_Model):
    """Benefits under the Progressionsvorbehalt (§ 32b EStG), not on a wage-tax certificate."""

    elterngeld: float = 0
    alg1: float = 0                  # Arbeitslosengeld I
    krankengeld: float = 0
    mutterschaftsgeld: float = 0
    other: float = 0


class Capital(_Model):
    """Anlage KAP of one person."""

    income_with_withholding: float = 0   # domestic capital income per bank tax certificates (incl. gains)
    share_gains: float = 0               # of which gains from selling shares
    losses_other: float = 0              # losses not from shares, per certificates
    losses_shares: float = 0             # losses from selling shares, per certificates
    sparer_used: float = 0               # Sparer-Pauschbetrag already used by the banks
    withheld_kest: float = 0             # Kapitalertragsteuer withheld
    withheld_soli: float = 0
    withheld_church: float = 0
    foreign_income: float = 0            # income without German withholding (e.g. a foreign account or broker)
    foreign_tax_paid: float = 0          # creditable foreign withholding tax
    guenstigerpruefung: bool = False     # ask the Finanzamt to tax capital income at the personal rate if lower


class Business(_Model):
    """Self-employment (Anlage S) or a trade (Anlage G), with the profit from an Anlage EÜR."""

    kind: Literal["freelance", "trade"] = "freelance"
    description: str = ""
    receipts: float = 0                  # Betriebseinnahmen
    expenses: float = 0                  # Betriebsausgaben
    kleinunternehmer: bool = True        # no VAT charged (§ 19 UStG)


class Rental(_Model):
    """One let property (Anlage V). Computed only roughly and always flagged for a check."""

    label: str = ""
    rent_income: float = 0
    allocations: float = 0               # Umlagen paid by the tenant
    expenses: float = 0                  # depreciation, interest, maintenance and other costs together


class Person(_Model):
    id: Literal["A", "B"] = "A"
    label: str = ""                      # how the outputs name this person, e.g. "Person A"
    church_member: bool = False
    disability_degree: int = Field(0, ge=0, le=100)
    disability_marks: list[Literal["G", "aG", "Bl", "TBl", "H"]] = Field(default_factory=list)  # Merkzeichen
    care_for_pflegegrad: int = Field(0, ge=0, le=5)   # Pflegegrad of a person you care for unpaid at home
    health_with_sick_pay: bool = True    # statutory health insurance includes Krankengeld (reduces the deduction)
    employments: list[Employment] = Field(default_factory=list)
    work_expenses: WorkExpenses = Field(default_factory=WorkExpenses)
    wage_replacement: WageReplacement = Field(default_factory=WageReplacement)
    capital: Capital = Field(default_factory=Capital)
    businesses: list[Business] = Field(default_factory=list)
    rentals: list[Rental] = Field(default_factory=list)
    first_education_costs: float = 0     # first degree / first vocational training (Sonderausgaben, capped)
    private_health: float = 0            # basic private health and care insurance premiums paid
    other_insurance: float = 0           # liability, accident, term life … (sonstige Vorsorgeaufwendungen)
    ruerup: float = 0                    # Basisrente contributions
    riester: float = 0                   # Riester contributions (Anlage AV; Zulage vs. deduction is not estimated)
    foreign_exempt_income: float = 0     # foreign income exempt under a tax treaty, e.g. wages taxed abroad
                                         # (Anlage N-AUS / AUS): raises the rate via the Progressionsvorbehalt
    loss_carryforward: float = 0         # remaining loss from the last Verlustfeststellungsbescheid

    @property
    def name(self) -> str:
        return self.label or f"Person {self.id}"


class Child(_Model):
    """Anlage Kind. Children of both spouses on a joint return are entered once."""

    label: str = ""
    birth_year: int
    kindergeld_months: int = Field(12, ge=0, le=12)
    in_education: bool = False           # aged 18-24 and in school, studies or training
    childcare_costs: float = 0           # Kinderbetreuungskosten paid
    school_fees: float = 0               # Schulgeld (without boarding and meals)
    lives_with: Literal["both", "A", "B"] = "both"
    allowance_share: Literal["half", "full"] = "half"   # single filing: half the child allowances, or all of them
                                                        # if the other parent's share is transferred to you


class Household(_Model):
    """Anlage Haushaltsnahe Aufwendungen (§ 35a): labour costs only, paid by bank transfer."""

    minijob: float = 0
    services: float = 0                  # haushaltsnahe Dienstleistungen / Beschäftigungsverhältnisse
    craftsmen_labour: float = 0          # Handwerkerleistungen: labour, machine and travel costs


class SpecialExpenses(_Model):
    """Anlage Sonderausgaben items not tied to one person."""

    church_tax_paid: float = 0           # church tax paid in the year beyond wage-tax withholding
    church_tax_refunded: float = 0
    donations: float = 0                 # Zuwendungen to charities
    party_donations: float = 0           # to political parties


class Extraordinary(_Model):
    """Anlage Außergewöhnliche Belastungen (only above the zumutbare Belastung)."""

    illness_costs: float = 0
    care_costs: float = 0
    other: float = 0
    reimbursed: float = 0


class TaxReturn(_Model):
    year: int
    filing: Literal["single", "joint"] = "single"
    land: str = ""                       # Bundesland code (for church tax), e.g. "BE"
    single_parent: bool = False          # claims the Entlastungsbetrag für Alleinerziehende
    persons: list[Person]
    children: list[Child] = Field(default_factory=list)
    household: Household = Field(default_factory=Household)
    special: SpecialExpenses = Field(default_factory=SpecialExpenses)
    extraordinary: Extraordinary = Field(default_factory=Extraordinary)

    @model_validator(mode="after")
    def _check(self) -> "TaxReturn":
        want = 2 if self.filing == "joint" else 1
        if len(self.persons) != want:
            raise ValueError(f"filing {self.filing!r} needs {want} person(s), got {len(self.persons)}")
        if [p.id for p in self.persons] != ["A", "B"][:want]:
            raise ValueError("persons must be listed as A (and B)")
        if self.land and self.land.upper() not in LANDS:
            raise ValueError(f"unknown Bundesland code {self.land!r}; use one of {', '.join(LANDS)}")
        self.land = self.land.upper()
        if self.single_parent and self.filing == "joint":
            raise ValueError("single_parent applies to single filing only")
        return self

    @property
    def church_members(self) -> list[Person]:
        return [p for p in self.persons if p.church_member]


def load_return(path: str | Path) -> TaxReturn:
    """Read a return from YAML (or JSON)."""
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
    return TaxReturn.model_validate(data)


def dump_return(ret: TaxReturn, path: str | Path) -> Path:
    path = Path(path)
    data = ret.model_dump(mode="json", exclude_defaults=True)
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path
