"""Einkünfte: employment (Anlage N), wage replacement (§ 32b), business (Anlage S/G) and rental (Anlage V)."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from steuerkit.model import Person

from .context import ZERO, Ctx, D, Skip, eur

_UNION_RULE = "gewerkschaftsbeitraege_neben_pauschbetrag_rule"
_RULE_32B = "progressionsvorbehalt_rule"
_BASIS_32B_FOREIGN = "§ 32b Abs. 1 Satz 1 Nr. 3, Abs. 2 Satz 1 Nr. 2 EStG (Progressionsvorbehalt, DBA)"


@dataclass
class EmploymentResult:
    wages: Decimal = ZERO
    werbungskosten: Decimal = ZERO
    income: Decimal = ZERO
    unused_pauschbetrag: Decimal = ZERO   # part of the Arbeitnehmer-Pauschbetrag not used against wages


def _commute(ctx: Ctx, p: Person, who: str) -> Decimal:
    we = p.work_expenses
    total = ZERO
    if we.commute_days and we.commute_km:
        with ctx.guard():
            low, high = ctx.d("entfernungspauschale_km_1_20"), ctx.d("entfernungspauschale_from_km_21")
            tier = ctx.v("entfernungspauschale_tier_km")     # None: one rate from the first km
            km = D(int(we.commute_km))                       # "für jeden vollen Kilometer"
            near = km if tier is None else min(km, D(tier))
            per_day = near * low + (km - near) * high
            amount = per_day * we.commute_days
            keys = ["entfernungspauschale_km_1_20", "entfernungspauschale_from_km_21",
                    "entfernungspauschale_tier_km"]
            if not we.commute_by_car:
                cap = ctx.d("entfernungspauschale_cap_year")
                keys.append("entfernungspauschale_cap_year")
                if amount > cap:
                    amount = cap
                    ctx.flag("info", "Commute", f"{who}: the Entfernungspauschale is capped at {eur(cap)} "
                             "a year unless you drove your own or a company car (set commute_by_car).",
                             ctx.cite("entfernungspauschale_cap_year"))
            if tier is None:
                label = f"Entfernungspauschale ({we.commute_days} days × {int(km)} km at {low} €/km from the first km)"
            else:
                label = (f"Entfernungspauschale ({we.commute_days} days × {int(km)} km; first "
                         f"{tier} km at {low} €/km, beyond at {high} €/km)")
            ctx.step(f"{label} — {who}", amount, *keys, person=p.id)
            total = amount
            ctx.simplify("Commute: home office days and commute days are assumed not to overlap; the "
                         "Entfernungspauschale cap is applied to the whole amount unless commute_by_car is set.")
    if we.commute_public_transport_cost and we.commute_public_transport_cost > total:
        total = D(we.commute_public_transport_cost)
        ctx.step(f"Actual public transport costs, higher than the Entfernungspauschale — {who}", total,
                 basis="§ 9 Abs. 2 Satz 2 EStG", person=p.id)
    benefits = sum((D(e.tax_free_commute_benefits) for e in p.employments), ZERO)
    if benefits and total:
        cut = min(benefits, total)
        ctx.step(f"Less tax-free / flat-taxed employer commute benefits — {who}", -cut,
                 basis="§ 9 Abs. 1 Satz 3 Nr. 4 Satz 5, § 40 Abs. 2 Satz 3 EStG", person=p.id)
        total -= cut
    return total


def _homeoffice(ctx: Ctx, p: Person, who: str) -> Decimal:
    days = p.work_expenses.homeoffice_days
    if not days:
        return ZERO
    with ctx.guard():
        rate, cap = ctx.d("homeoffice_per_day"), ctx.d("homeoffice_max_year")
        amount = min(rate * days, cap)
        ctx.step(f"Homeoffice ({days} days × {rate} €, at most {eur(cap)}) — {who}", amount,
                 "homeoffice_per_day", "homeoffice_max_year", person=p.id)
        param = ctx.param("homeoffice_per_day")
        if param is not None and "ausschließlich" in param.quote:
            ctx.simplify(f"Homeoffice-Pauschale {ctx.year}: counted for every home office day entered; the law "
                         "requires that you worked exclusively at home on that day and visited no other "
                         "workplace.")
        return amount
    return ZERO


def employment(ctx: Ctx, p: Person) -> EmploymentResult | None:
    """Income from employment of one person; None if there is nothing to declare."""
    we = p.work_expenses
    who = p.name
    wages = sum((D(e.gross_wage) for e in p.employments), ZERO)
    costs_entered = any(
        getattr(we, f) for f in ("commute_days", "commute_public_transport_cost", "homeoffice_days",
                                 "work_equipment", "training", "job_applications", "phone_internet", "travel",
                                 "moving", "double_household", "union_fees", "other"))
    if not p.employments and not costs_entered:
        return None
    res = EmploymentResult(wages=wages)
    if wages:
        ctx.step(f"Gross wages (Lohnsteuerbescheinigung) — {who}", wages, basis="§ 19 EStG", person=p.id)

    union_on_top = ctx.has(_UNION_RULE)
    itemised = _commute(ctx, p, who) + _homeoffice(ctx, p, who)
    other_items = {
        "work equipment": we.work_equipment, "training": we.training, "job applications": we.job_applications,
        "phone/internet": we.phone_internet, "travel": we.travel, "moving": we.moving,
        "double household": we.double_household, "other": we.other,
    }
    if not union_on_top:
        other_items["union fees"] = we.union_fees
    rest = sum((D(v) for v in other_items.values()), ZERO)
    if rest:
        named = ", ".join(k for k, v in other_items.items() if v)
        ctx.step(f"Other work expenses ({named}) — {who}", rest, basis="§ 9 Abs. 1 EStG", person=p.id)
        itemised += rest
    if we.employer_reimbursed:
        cut = min(D(we.employer_reimbursed), itemised)
        ctx.step(f"Less tax-free employer reimbursements — {who}", -cut, basis="§ 3c Abs. 1 EStG", person=p.id)
        itemised -= cut
    if we.double_household:
        ctx.flag("check", "Double household", f"{who}: doppelte Haushaltsführung entered as one amount; the "
                 "conditions (own household, Lebensmittelpunkt) and the monthly accommodation cap are not checked.",
                 ctx.cite("dhh_unterkunft_max_month_domestic"))
        ctx.flag("steuerberater", "Double household", f"{who}: doppelte Haushaltsführung is not modelled in "
                 "detail; have it reviewed.")
    if we.training and not wages:
        ctx.flag("info", "Training costs", f"{who}: training costs are treated as Werbungskosten (second degree "
                 "or training after a completed first one, § 9 Abs. 6 EStG). A first degree outside an "
                 "employment goes under first_education_costs (Sonderausgaben) instead.")

    try:
        pausch = ctx.d("arbeitnehmer_pauschbetrag")
    except Skip:
        pausch = None
    if pausch is None:
        wk = itemised
        ctx.step(f"Werbungskosten (itemised; Pauschbetrag not verified) — {who}", wk, person=p.id)
    else:
        limited = min(pausch, max(wages, ZERO))       # the Pauschbetrag must not create a loss
        if itemised > limited:
            wk = itemised
            ctx.step(f"Werbungskosten (Anlage N, itemised; above the Pauschbetrag of {eur(pausch)}) — {who}",
                     wk, person=p.id, basis="§ 9 EStG")
        else:
            wk = limited
            ctx.step(f"Werbungskosten (Anlage N): Arbeitnehmer-Pauschbetrag, limited to the wages — {who}", wk,
                     "arbeitnehmer_pauschbetrag", person=p.id)
        res.unused_pauschbetrag = max(ZERO, pausch - wk)
    if union_on_top and we.union_fees:
        ctx.step(f"Union fees, deductible on top of the Pauschbetrag — {who}", we.union_fees, _UNION_RULE,
                 person=p.id)
        wk += D(we.union_fees)
    res.werbungskosten = wk
    res.income = wages - wk
    ctx.step(f"Income from employment — {who}", res.income, person=p.id)
    if res.income < 0:
        ctx.flag("info", "Employment loss", f"{who}: the Werbungskosten exceed the wages; the loss "
                 f"{eur(-res.income)} is offset against other income of the year. What remains is by law carried "
                 "back to the previous years first, unless you apply to waive the carry-back (then entirely), and "
                 "is otherwise carried forward.", "§ 10d Abs. 1 und 2 EStG")
    return res


def benefits_total(p: Person) -> Decimal:
    wr = p.wage_replacement
    total = sum((D(x) for x in (wr.elterngeld, wr.alg1, wr.krankengeld, wr.mutterschaftsgeld, wr.other)), ZERO)
    return total + sum((D(e.wage_replacement) for e in p.employments), ZERO)


def progression_income(ctx: Ctx, p: Person, emp: EmploymentResult | None) -> Decimal:
    """Amount added to the zvE to find the § 32b special rate, for one person."""
    who = p.name
    total = ZERO
    benefits = benefits_total(p)
    if benefits:
        ctx.step(f"Wage replacement benefits (Elterngeld, ALG I, Krankengeld, …), tax-free — {who}", benefits,
                 _RULE_32B, basis=ctx.cite(_RULE_32B, extra="§ 32b Abs. 1 Satz 1 Nr. 1 EStG"), person=p.id)
        unused = emp.unused_pauschbetrag if emp is not None else None
        if unused is None:
            try:
                unused = ctx.d("arbeitnehmer_pauschbetrag")
            except Skip:
                unused = ZERO
        cut = min(unused, benefits)
        if cut:
            ctx.step(f"Less unused Arbeitnehmer-Pauschbetrag (§ 32b Abs. 2 Satz 1 Nr. 1) — {who}", -cut,
                     "arbeitnehmer_pauschbetrag", _RULE_32B, person=p.id)
        total += benefits - cut
    if p.foreign_exempt_income:
        ctx.step(f"Foreign income exempt under a tax treaty — {who}", p.foreign_exempt_income, _RULE_32B,
                 basis=ctx.cite(_RULE_32B, extra=_BASIS_32B_FOREIGN), person=p.id)
        total += D(p.foreign_exempt_income)
        ctx.flag("steuerberater", "Foreign income (Anlage N-AUS / AUS)",
                 f"{who}: treaty-exempt foreign income of {eur(p.foreign_exempt_income)} is only used for the "
                 "Progressionsvorbehalt, entered as net Einkünfte. Treaty allocation, the 183-day rule and the "
                 "foreign Werbungskosten are not checked.", _BASIS_32B_FOREIGN)
    return total


def business(ctx: Ctx, p: Person) -> Decimal:
    total = ZERO
    for b in p.businesses:
        name = b.description or ("trade" if b.kind == "trade" else "self-employment")
        profit = D(b.receipts) - D(b.expenses)
        form = "Anlage G" if b.kind == "trade" else "Anlage S"
        ctx.step(f"Profit ({form}, EÜR: receipts − expenses) {name} — {p.name}", profit,
                 basis="§ 4 Abs. 3 EStG; § 15 / § 18 EStG", person=p.id)
        total += profit
        ctx.flag("check", "Business income", f"{p.name}: {name}: profit taken as receipts minus expenses; "
                 "depreciation, private use and the EÜR form details are not checked.")
        if not b.kleinunternehmer:
            ctx.flag("steuerberater", "VAT", f"{p.name}: {name} charges VAT; the VAT return, input tax and "
                     "VAT in the EÜR are not modelled.")
        else:
            with ctx.guard():
                limit = ctx.d("kleinunternehmer_current_year_limit")
                if D(b.receipts) > limit:
                    ctx.flag("check", "Kleinunternehmer", f"{p.name}: {name}: receipts above {eur(limit)} — "
                             "check whether the Kleinunternehmer rule still applies.",
                             ctx.cite("kleinunternehmer_current_year_limit"))
        if b.kind == "trade":
            ctx.flag("steuerberater", "Trade tax", f"{p.name}: {name} is a trade; Gewerbesteuer and its credit "
                     "against income tax (§ 35 EStG) are not modelled.")
    return total


def rental(ctx: Ctx, p: Person) -> Decimal:
    total = ZERO
    for r in p.rentals:
        name = r.label or "property"
        result = D(r.rent_income) + D(r.allocations) - D(r.expenses)
        ctx.step(f"Rental result (Anlage V: rent + allocations − expenses) {name} — {p.name}", result,
                 basis="§ 21 EStG", person=p.id)
        total += result
        ctx.flag("steuerberater", "Rental income", f"{p.name}: {name}: depreciation (AfA), the split of "
                 "Werbungskosten and maintenance spreading are not modelled; the result is a rough figure.")
    return total
