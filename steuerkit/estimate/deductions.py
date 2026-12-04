"""Sonderausgaben (§ 10, § 10b, § 10c), außergewöhnliche Belastungen (§ 33, § 33b) and the
Steuerermäßigungen § 34g and § 35a."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from steuerkit import law
from steuerkit.model import Extraordinary, Household, Person, SpecialExpenses

from .children import ChildInfo
from .context import ONE, ZERO, Ctx, D, Skip, eur

_BASIS_AV = "§ 10 Abs. 1 Nr. 2, Abs. 3 EStG"
_BASIS_SONST = "§ 10 Abs. 1 Nr. 3 und 3a, Abs. 4 EStG"


def _suffix_keys(prefix: str, year: int) -> dict[tuple[int, ...], str]:
    """Keys like ``prefix + "20"`` or ``prefix + "4_5"`` -> {(20,): key, (4, 5): key} for the year."""
    out: dict[tuple[int, ...], str] = {}
    for p in law.all_params():
        if p.year == year and p.key.startswith(prefix):
            rest = p.key[len(prefix):]
            parts = rest.split("_")
            if all(x.isdigit() for x in parts):
                out[tuple(int(x) for x in parts)] = p.key
    return out


# -- Vorsorgeaufwendungen ----------------------------------------------------------------------------------
def vorsorge(ctx: Ctx, persons: list[Person], joint: bool) -> Decimal:
    total = ZERO
    employer = sum((D(e.pension_employer) for p in persons for e in p.employments), ZERO)
    employee = sum((D(e.pension_employee) for p in persons for e in p.employments), ZERO)
    ruerup = sum((D(p.ruerup) for p in persons), ZERO)
    contrib = employer + employee + ruerup
    if contrib:
        with ctx.guard():
            key = "altersvorsorge_hoechstbetrag_joint" if joint else "altersvorsorge_hoechstbetrag_single"
            cap, pct = ctx.d(key), ctx.pct("altersvorsorge_percent")
            capped = min(contrib, cap)
            av = max(ZERO, capped * pct - employer)
            ctx.step(f"Altersvorsorge: pension contributions incl. employer share and Rürup {eur(contrib)}, "
                     f"capped at {eur(cap)}, × {pct * 100} %, minus employer share {eur(employer)}",
                     av, key, "altersvorsorge_percent", basis=ctx.cite(key, "altersvorsorge_percent",
                                                                   extra=_BASIS_AV))
            total += av
    if any(p.riester for p in persons):
        ctx.flag("check", "Riester (§ 10a)", "Riester contributions entered: the comparison of the Zulage with "
                 "the Sonderausgaben deduction is not estimated and nothing is deducted for them here.",
                 ctx.cite("riester_max"))

    basic = ZERO
    other = ZERO
    caps = ZERO
    keys: list[str] = []
    try:
        reduction = ctx.pct("kv_krankengeld_reduction_percent")
        keys.append("kv_krankengeld_reduction_percent")
        for p in persons:
            health = sum((D(e.health_employee) for e in p.employments), ZERO)
            if p.health_with_sick_pay:
                health = health * (ONE - reduction)
            basic += health + sum((D(e.care_employee) for e in p.employments), ZERO) + _private_health(ctx, p)
            other += sum((D(e.unemployment_employee) for e in p.employments), ZERO) + D(p.other_insurance)
            cap_key = "sonstige_vorsorge_cap_employee" if p.employments else "sonstige_vorsorge_cap_self"
            caps += ctx.d(cap_key)
            if cap_key not in keys:
                keys.append(cap_key)
    except Skip:
        return total
    if basic or other:
        deductible = max(basic, min(basic + other, caps))
        ctx.step(f"Basic health and care insurance {eur(basic)} (health share reduced where it includes "
                 f"Krankengeld) plus other Vorsorge {eur(other)}, the latter only within {eur(caps)}; basic "
                 "cover always in full", deductible, *keys, "sonstige_vorsorge_basis_kv_pv_always_deductible",
                 basis=ctx.cite(*keys, "sonstige_vorsorge_basis_kv_pv_always_deductible", extra=_BASIS_SONST))
        total += deductible
        ctx.simplify("Sonstige Vorsorge: the lower cap applies to anyone with an employment, the higher cap to "
                     "everyone else (family-insured spouses also get the lower cap by law).")
    return total


def _private_health(ctx: Ctx, p: Person) -> Decimal:
    """Private basic health / care premiums less the employer's tax-free subsidy to them (§ 10 Abs. 2 S. 1 Nr. 1)."""
    premiums = D(p.private_health)
    subsidy = sum((D(e.private_health_employer_subsidy) for e in p.employments), ZERO)
    rule = "vorsorge_steuerfreie_zuschuesse_rule"
    if subsidy:
        cut = min(subsidy, premiums)
        ctx.step(f"Private health/care insurance {eur(premiums)} less the employer's tax-free subsidy "
                 f"{eur(subsidy)} (not below 0) — {p.name}", premiums - cut, rule, person=p.id)
        if subsidy > premiums:
            ctx.flag("check", "Private health insurance", f"{p.name}: the employer's subsidy ({eur(subsidy)}) is "
                     f"higher than the private premiums entered ({eur(premiums)}); check both amounts.",
                     ctx.cite(rule))
        return premiums - cut
    if premiums and any(e.gross_wage for e in p.employments):
        ctx.flag("check", "Private health insurance", f"{p.name}: private health insurance premiums entered but "
                 "no employer subsidy. Did your employer pay a tax-free subsidy (Lohnsteuerbescheinigung Nr. 24)? "
                 "Enter it as private_health_employer_subsidy: it reduces the deductible premiums.", ctx.cite(rule))
    return premiums


# -- other Sonderausgaben ----------------------------------------------------------------------------------
@dataclass
class OtherSA:
    deductible: Decimal = ZERO
    church_surplus: Decimal = ZERO        # refunds above payments, added to the GdE (§ 10 Abs. 4b Satz 3)
    party_reduction: Decimal = ZERO       # § 34g tax reduction (before limiting to the tax)


def other_sonderausgaben(ctx: Ctx, persons: list[Person], joint: bool, special: SpecialExpenses,
                         children: list[ChildInfo], gde: Decimal, factor: Decimal) -> OtherSA:
    out = OtherSA()
    items = ZERO
    # church tax paid (wage-tax withholding plus payments) minus refunds
    church = (sum((D(e.church_tax) for p in persons for e in p.employments), ZERO)
              + (D(special.church_tax_paid) - D(special.church_tax_refunded)) * factor)
    if church > 0:
        ctx.step("Church tax paid (incl. wage-tax withholding) minus refunds", church, basis="§ 10 Abs. 1 Nr. 4 EStG")
        items += church
    elif church < 0:
        out.church_surplus = -church
        ctx.step("Church tax refunds above payments (Erstattungsüberhang), added back", -church,
                 basis="§ 10 Abs. 4b Satz 3 EStG")

    ids = {p.id for p in persons}
    for info in children:
        c = info.child
        in_household = joint or c.lives_with == "both" or c.lives_with in ids
        if c.childcare_costs and not in_household:
            ctx.flag("info", "Childcare costs", f"{info.name}: childcare costs need the child in your household; "
                     "left out.")
        elif c.childcare_costs:
            with ctx.guard():
                limit = int(ctx.v("kinderbetreuung_child_age_limit"))
                share, cap = ctx.share("kinderbetreuung_share"), ctx.d("kinderbetreuung_cap")
                if info.age > limit:
                    ctx.flag("info", "Childcare costs", f"{info.name} is {info.age} in {ctx.year}: childcare costs "
                             f"count only before the child's {limit}th birthday (or for a disabled child); left out.",
                             ctx.cite("kinderbetreuung_child_age_limit"))
                else:
                    if info.age == limit:
                        ctx.flag("check", "Childcare costs", f"{info.name} turns {limit} in {ctx.year}: only "
                                 "costs up to the birthday count.", ctx.cite("kinderbetreuung_child_age_limit"))
                    amount = min(D(share) * D(c.childcare_costs), cap) * factor
                    ctx.step(f"Kinderbetreuungskosten ({share} of {eur(c.childcare_costs)}, at most {eur(cap)} per "
                             f"child) — {info.name}", amount, "kinderbetreuung_share", "kinderbetreuung_cap",
                             "kinderbetreuung_child_age_limit")
                    items += amount
                    if not joint and factor == ONE:
                        ctx.simplify("Childcare and school fees on a single return: the per-child cap is applied "
                                     "in full (it is shared when both parents pay).")
        if c.school_fees:
            with ctx.guard():
                share, cap = ctx.pct("schulgeld_share"), ctx.d("schulgeld_cap")
                amount = min(share * D(c.school_fees), cap) * factor
                ctx.step(f"Schulgeld ({share * 100} % of {eur(c.school_fees)}, at most {eur(cap)}) — {info.name}",
                         amount, "schulgeld_share", "schulgeld_cap")
                items += amount
    for p in persons:
        if p.first_education_costs:
            with ctx.guard():
                cap = ctx.d("sonderausgaben_erstausbildung_max")
                amount = min(D(p.first_education_costs), cap)
                ctx.step(f"First vocational training / first degree (at most {eur(cap)}) — {p.name}", amount,
                         "sonderausgaben_erstausbildung_max", person=p.id)
                items += amount

    donations = D(special.donations) * factor
    if donations:
        with ctx.guard():
            limit = max(ZERO, ctx.pct("spenden_share_of_gde") * gde)
            amount = min(donations, limit)
            ctx.step(f"Donations (at most {ctx.d('spenden_share_of_gde')} % of the GdE)", amount,
                     "spenden_share_of_gde")
            if donations > limit:
                ctx.flag("info", "Donations", f"Donations above the limit ({eur(donations - limit)}) are carried "
                         "forward by the Finanzamt.", ctx.cite("spenden_share_of_gde"))
            items += amount
            ctx.simplify("Donations: only the GdE-based limit is used (the alternative turnover/wages limit is "
                         "not modelled).")
    party = D(special.party_donations) * factor
    if party:
        sfx = "joint" if joint else "single"
        with ctx.guard():
            rate = ctx.pct("parteispenden_34g_rate")
            max_exp = ctx.d(f"parteispenden_34g_max_expenses_{sfx}")
            max_red = ctx.d(f"parteispenden_34g_max_reduction_{sfx}")
            eligible = min(party, max_exp)
            out.party_reduction = min(rate * eligible, max_red)
            ctx.step(f"Party donations: § 34g tax reduction ({rate * 100:.0f} % of {eur(eligible)}, at most "
                     f"{eur(max_red)}) — applied to the tax below", out.party_reduction, "parteispenden_34g_rate",
                     f"parteispenden_34g_max_expenses_{sfx}", f"parteispenden_34g_max_reduction_{sfx}")
            rest = party - eligible
            if rest > 0:
                cap = ctx.d(f"parteispenden_10b2_cap_{sfx}")
                amount = min(rest, cap)
                ctx.step(f"Party donations beyond § 34g as Sonderausgaben (at most {eur(cap)})", amount,
                         f"parteispenden_10b2_cap_{sfx}")
                items += amount
            ctx.simplify("Party donations are all treated as donations to parties (none to independent "
                         "Wählervereinigungen).")

    key = "sonderausgaben_pauschbetrag_joint" if joint else "sonderausgaben_pauschbetrag_single"
    try:
        pausch = ctx.d(key)
        if items < pausch:
            ctx.step(f"Sonderausgaben-Pauschbetrag (instead of {eur(items)} itemised)", pausch, key)
            items = pausch
        else:
            ctx.step("Other Sonderausgaben (itemised, above the Sonderausgaben-Pauschbetrag)", items, key)
    except Skip:
        if items:
            ctx.step("Other Sonderausgaben (itemised)", items)
    out.deductible = items
    return out


# -- außergewöhnliche Belastungen ------------------------------------------------------------------------
def zumutbare_belastung(ctx: Ctx, gde: Decimal, joint: bool, n_children: int) -> Decimal:
    table = ctx.v("za_belastung_table")
    stepwise = bool(ctx.v("za_belastung_stepwise"))
    pct = table["percent"]
    if n_children == 0:
        row = pct["no_children_splitting" if joint else "no_children_grundtarif"]
    elif n_children <= 2:
        row = pct["children_1_or_2"]
    else:
        row = pct["children_3_plus"]
    brackets = table["brackets_eur"]
    base = max(gde, ZERO)
    if not stepwise:
        for i, b in enumerate(brackets):
            if b["gde_to"] is None or base <= D(b["gde_to"]):
                return base * D(row[i]) / 100
    total = ZERO
    for i, b in enumerate(brackets):
        lo = D(b["gde_from"])
        hi = base if b["gde_to"] is None else min(base, D(b["gde_to"]))
        if hi > lo:
            total += (hi - lo) * D(row[i]) / 100
    return total


def extraordinary(ctx: Ctx, persons: list[Person], joint: bool, ex: Extraordinary, gde: Decimal,
                  n_children: int, factor: Decimal) -> Decimal:
    total = ZERO
    costs = (D(ex.illness_costs) + D(ex.care_costs) + D(ex.other) - D(ex.reimbursed)) * factor
    travel = sum((_disability_travel(ctx, p) for p in persons), ZERO)
    if costs > 0 or travel:
        with ctx.guard():
            zb = zumutbare_belastung(ctx, gde, joint, n_children)
            claimed = max(costs, ZERO) + travel
            amount = max(ZERO, claimed - zb)
            incl = f", incl. Fahrtkostenpauschale {eur(travel)}" if travel else ""
            ctx.step(f"Außergewöhnliche Belastungen {eur(claimed)}{incl} minus zumutbare Belastung {eur(zb)} "
                     f"(stepwise; {n_children} child(ren))", amount, "za_belastung_table", "za_belastung_stepwise")
            total += amount
    for p in persons:
        hilflos = sorted(_HILFLOS_BLIND & set(p.disability_marks))
        if hilflos:
            with ctx.guard():
                key = "behinderten_pauschbetrag_hilflos_blind"
                amount = ctx.d(key)
                ctx.step(f"Behinderten-Pauschbetrag for a person who is hilflos, blind or taubblind (Merkzeichen "
                         f"{', '.join(hilflos)}; instead of the GdB amount) — {p.name}", amount, key, person=p.id)
                total += amount
        elif p.disability_degree:
            steps = _suffix_keys("behinderten_pauschbetrag_gdb_", ctx.year)
            eligible = [k for k in steps if len(k) == 1 and k[0] <= p.disability_degree]
            if not eligible:
                if not steps:
                    ctx.flag("steuerberater", "Value not verified", "behinderten_pauschbetrag_gdb_* has no sourced "
                             f"value for {ctx.year}; the Behinderten-Pauschbetrag was left out.")
            else:
                key = steps[max(eligible)]
                with ctx.guard():
                    amount = ctx.d(key)
                    ctx.step(f"Behinderten-Pauschbetrag (GdB {p.disability_degree}) — {p.name}", amount, key,
                             person=p.id)
                    total += amount
        if p.care_for_pflegegrad:
            steps = _suffix_keys("pflege_pauschbetrag_pg", ctx.year)
            match = [k for k in steps if (k[0] <= p.care_for_pflegegrad <= k[-1])]
            if match:
                key = steps[match[0]]
                with ctx.guard():
                    amount = ctx.d(key)
                    ctx.step(f"Pflege-Pauschbetrag (Pflegegrad {p.care_for_pflegegrad}) — {p.name}", amount, key,
                             person=p.id)
                    total += amount
                ctx.simplify("Pflege-Pauschbetrag: taken in full (it is shared if several people provide the "
                             "care).")
    return total


_HILFLOS_BLIND = {"H", "Bl", "TBl"}          # § 33b Abs. 3 Satz 3: hilflos, blind, taubblind
_TRAVEL_HIGH = {"aG", "Bl", "TBl", "H"}       # § 33 Abs. 2a Satz 2 Nr. 2


def _disability_travel(ctx: Ctx, p: Person) -> Decimal:
    """Behinderungsbedingte Fahrtkostenpauschale (§ 33 Abs. 2a); part of the § 33 costs (Satz 7)."""
    marks = set(p.disability_marks)
    if not marks and not p.disability_degree:
        return ZERO
    try:
        rule = "fahrtkosten_pauschale_behinderung_rule"
        ctx.v(rule)
        high = sorted(_TRAVEL_HIGH & marks)
        if high:
            key, why = "fahrtkosten_pauschale_behinderung_ag_bl_h", f"Merkzeichen {', '.join(high)}"
            keys = (key, rule)
        else:
            gdb_key, gdb_g_key = ("fahrtkosten_pauschale_behinderung_gdb_min",
                                  "fahrtkosten_pauschale_behinderung_gdb_min_with_g")
            gdb = p.disability_degree
            if gdb >= ctx.d(gdb_key):
                why = f"GdB {gdb}"
            elif gdb >= ctx.d(gdb_g_key) and "G" in marks:
                why = f"GdB {gdb} with Merkzeichen G"
            else:
                return ZERO
            key = "fahrtkosten_pauschale_behinderung_basic"
            keys = (key, gdb_key, gdb_g_key, rule)
        amount = ctx.d(key)
    except Skip:
        return ZERO
    ctx.step(f"Behinderungsbedingte Fahrtkostenpauschale ({why}), counted as a cost below — {p.name}", amount,
             *keys, person=p.id)
    return amount


# -- Steuerermäßigungen ----------------------------------------------------------------------------------
def household_reduction(ctx: Ctx, hh: Household, factor: Decimal) -> Decimal:
    total = ZERO
    for amount, cap_key, label in ((hh.minijob, "35a_minijob_cap", "Minijob in the household"),
                                   (hh.services, "35a_dienstleistung_cap", "household services"),
                                   (hh.craftsmen_labour, "35a_handwerker_cap", "craftsmen (labour costs)")):
        if not amount:
            continue
        with ctx.guard():
            rate, cap = ctx.pct("35a_rate"), ctx.d(cap_key)
            red = min(rate * D(amount), cap) * factor
            ctx.step(f"§ 35a reduction: {rate * 100:.0f} % of {eur(amount)} for {label}, at most {eur(cap)}", red,
                     "35a_rate", cap_key)
            total += red
    return total
