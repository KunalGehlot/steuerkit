"""Result types of the estimator (kept in a leaf module so exporters can import them alone)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

__all__ = ["Estimate", "Flag", "Step"]


@dataclass
class Step:
    """One line of the computation, in the order it was applied."""

    label: str                    # English, e.g. "Werbungskosten (Anlage N) — Person A"
    amount: float
    basis: str = ""               # law.cite(...) text for the rule used; "" for plain sums
    keys: tuple[str, ...] = ()    # law param keys used
    person: str | None = None


@dataclass
class Flag:
    level: Literal["steuerberater", "check", "info"]
    topic: str
    message: str
    basis: str = ""


@dataclass
class Estimate:
    year: int
    filing: str
    steps: list[Step]
    income: dict[str, float]          # "employment", "capital_personal", "business", "rental"
    gde: float                        # Gesamtbetrag der Einkünfte
    einkommen: float
    zve: int
    tariff_tax: int                   # tarifliche Einkommensteuer (incl. Progressionsvorbehalt)
    income_tax: int                   # festzusetzende Einkommensteuer
    soli: float
    church_tax: float
    capital_tax: float                # flat-rate tax, its Soli and church tax on capital income minus withholding
                                      # (negative = refund)
    withheld: float                   # wage tax + Soli + church tax withheld per certificates
    balance: float                    # > 0 = refund expected
    loss_carryforward: float
    child_allowance_used: bool
    simplifications: list[str] = field(default_factory=list)
    flags: list[Flag] = field(default_factory=list)
    church_computed: bool = True      # False: a church member's church tax on the income tax was not computed (left
                                      # to the Finanzamt; glaubensverschiedene Ehe or no Bundesland)
    capital_church: float = 0.0       # church-tax part of capital_tax: church tax on capital income computed here
                                      # minus the church tax withheld by the banks that is credited
