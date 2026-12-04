"""Deterministic estimate of the German income tax (Einkommensteuer) for 2022–2026.

``estimate(ret)`` follows the order of § 2 EStG: Einkünfte -> Summe der Einkünfte -> Gesamtbetrag der
Einkünfte -> Verlustabzug -> Sonderausgaben / außergewöhnliche Belastungen -> Einkommen -> child allowances
(§ 31 Günstigerprüfung) -> zvE -> tariff (§ 32a, § 32b) -> Steuerermäßigungen -> festzusetzende Einkommensteuer,
then Soli, church tax, capital tax (§ 32d) and the balance against what was withheld. Every statutory figure
comes from ``steuerkit.law``; a missing value is flagged and its item skipped. The result is an estimate, not
an assessment.
"""
from __future__ import annotations

from decimal import Decimal

from steuerkit.model import TaxReturn

from .core import Unit, assess
from .render import render_markdown
from .types import Estimate, Flag, Step

__all__ = ["Estimate", "Flag", "Step", "compare_filing", "estimate", "render_markdown"]

_HALF = Decimal(1) / 2


def _total(est: Estimate) -> Decimal:
    return Decimal(str(est.income_tax)) + Decimal(str(est.soli)) + Decimal(str(est.church_tax)) \
        + Decimal(str(est.capital_tax))


def _run(unit: Unit) -> Estimate:
    """Assess; with a § 32d Abs. 6 application, compare flat-rate and personal-rate taxation of capital income."""
    flat = assess(unit)
    if not any(p.capital.guenstigerpruefung for p in unit.persons):
        return flat
    personal = assess(unit, capital_in_tariff=True)
    flat_total, personal_total = _total(flat), _total(personal)
    chosen = personal if personal_total < flat_total else flat
    chosen.steps.append(Step(
        label=(f"Günstigerprüfung for capital income: total tax {flat_total:.2f} € at the flat rate vs. "
               f"{personal_total:.2f} € at the personal rate — "
               + ("personal rate is lower and used" if chosen is personal else "flat rate stays")),
        amount=float(min(flat_total, personal_total)),
        basis="§ 32d Abs. 6 EStG",
    ))
    if unit.joint:
        chosen.simplifications.append("Günstigerprüfung (§ 32d Abs. 6): applied to the capital income of both "
                                      "spouses together, as the law requires for joint returns.")
    return chosen


def _unit(ret: TaxReturn) -> Unit:
    return Unit(year=ret.year, joint=ret.filing == "joint", land=ret.land, persons=list(ret.persons),
                children=list(ret.children), household=ret.household, special=ret.special,
                extraordinary=ret.extraordinary, single_parent=ret.single_parent)


def estimate(ret: TaxReturn) -> Estimate:
    """Estimate the income tax for the return as entered (single or joint)."""
    return _run(_unit(ret))


def compare_filing(ret: TaxReturn) -> dict:
    """Joint assessment (§ 26b) vs. separate assessment (§ 26a) for a married couple.

    Separate: each spouse with their own income and own personal deductions. By § 26a Abs. 2 Satz 1 the shared
    items (Sonderausgaben not tied to a person, außergewöhnliche Belastungen, § 35a, childcare and school fees) go
    to the spouse who bore them; only on a joint application of both spouses (Satz 2) are they deducted half and
    half. The comparison assumes that application and splits them half and half; each spouse gets half the child
    allowances and is compared with half the Kindergeld.
    """
    if ret.filing != "joint":
        raise ValueError("compare_filing needs a joint return")
    joint = estimate(ret)
    separate: list[Estimate] = []
    children = [c.model_copy(update={"allowance_share": "half"}) for c in ret.children]
    for p in ret.persons:
        unit = Unit(year=ret.year, joint=False, land=ret.land, persons=[p], children=children,
                    household=ret.household, special=ret.special, extraordinary=ret.extraordinary,
                    shared_factor=_HALF)
        est = _run(unit)
        est.simplifications.append("Separate assessment (§ 26a Abs. 2 EStG): Sonderausgaben, außergewöhnliche "
                                   "Belastungen and § 35a amounts go to the spouse who bore them; they are deducted "
                                   "half and half only on a joint application („übereinstimmenden Antrag der "
                                   "Ehegatten“). This "
                                   "comparison assumes that joint application and splits the shared items half and "
                                   "half; personal insurance, pension and training costs stay with the person who "
                                   "paid them.")
        separate.append(est)
    joint_total = _total(joint)
    separate_total = sum((_total(e) for e in separate), Decimal(0))
    better = "separate" if separate_total < joint_total else "joint"
    return {"joint": joint, "separate": separate, "better": better,
            "difference": float(abs(joint_total - separate_total))}
