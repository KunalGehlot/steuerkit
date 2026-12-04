"""The assessment itself: from Einkünfte to the balance, for one assessment unit (single or joint)."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from steuerkit.model import Child, Extraordinary, Household, Person, SpecialExpenses

from . import capital as cap_mod
from . import children as child_mod
from . import deductions as ded
from . import income as inc
from .context import ONE, ZERO, Ctx, D, Skip, eur, floor_cent, floor_euro, money
from .types import Estimate

_BASIS_10D = "§ 10d Abs. 2 EStG"
TAX_NOT_COMPUTED = "Tax not computed"


@dataclass
class Unit:
    """Who is assessed together: one person (single / separate assessment) or a married couple (joint)."""

    year: int
    joint: bool
    land: str
    persons: list[Person]
    children: list[Child] = field(default_factory=list)
    household: Household = field(default_factory=Household)
    special: SpecialExpenses = field(default_factory=SpecialExpenses)
    extraordinary: Extraordinary = field(default_factory=Extraordinary)
    single_parent: bool = False
    shared_factor: Decimal = ONE          # 1/2 for each spouse in a separate assessment (§ 26a Abs. 2)

    @property
    def filing(self) -> str:
        return "joint" if self.joint else "single"


class _Tariff:
    """Tariff with the § 32b Progressionsvorbehalt (special rate) where it applies."""

    def __init__(self, ctx: Ctx, joint: bool, progression: Decimal):
        self.ctx, self.joint, self.progression = ctx, joint, progression

    def plain(self, zve: int) -> int:
        return self.ctx.income_tax(zve, splitting=self.joint)

    def __call__(self, zve: int) -> int:
        if zve <= 0:
            return 0
        if not self.progression:
            return self.plain(zve)
        widened = floor_euro(D(zve) + self.progression)
        if widened <= 0:
            return 0
        rate = D(self.plain(widened)) / D(widened)
        return floor_euro(D(zve) * rate)

    def rate(self, zve: int) -> Decimal:
        widened = floor_euro(D(zve) + self.progression)
        return D(self.plain(widened)) / D(widened) if widened > 0 else ZERO


NOT_MODELLED = "Not modelled"


def _general_flags(ctx: Ctx) -> None:
    ctx.flag("info", NOT_MODELLED, "Not modelled: maintenance payments (Unterhalt, § 33a Abs. 1; Realsplitting, "
             "§ 10 Abs. 1a), pensions and Versorgungsbezüge, and the Altersentlastungsbetrag (§ 19 Abs. 2, § 22, "
             "§ 24a EStG) — if this applies to you, have it checked.")
    ctx.simplify("Amounts are kept in cents; the Finanzamt rounds some intermediate amounts to full euros.")


_BY_ART9 = ("„in den Fällen der Zusammenveranlagung zur Einkommensteuer für den umlagepflichtigen Ehegatten aus dem "
            "Teil der gemeinsamen nach Art. 8 Abs. 2 ermittelten Einkommensteuer erhoben, der auf diesen Ehegatten "
            "entfällt“")


def _glaubensverschieden_flag(ctx: Ctx, member: Person, land: str) -> None:
    """Joint return, only one spouse a church member: the church tax is left to the Finanzamt."""
    kept = sum((D(e.church_tax) for e in member.employments), ZERO)
    rule = ("How much of the joint income tax falls on that spouse is set by the Land church-tax law; for example "
            f"Bayern, Art. 9 Abs. 2 Nr. 2 KirchStG: the church tax is {_BY_ART9}.")
    if land == "BY":
        rule += " A besonderes Kirchgeld (Art. 22 KirchStG) is levied where it is higher."
        basis = "Art. 9 Abs. 2, Art. 22 BayKirchStG; § 51a EStG"
    else:
        rule += " Other Länder have their own rules, and a besonderes Kirchgeld may be levied instead."
        basis = "§ 51a EStG; Land Kirchensteuergesetz (e.g. Art. 9 Abs. 2 BayKirchStG)"
    ctx.flag("steuerberater", "Church tax (glaubensverschiedene Ehe)",
             f"Only {member.name} belongs to a church (glaubensverschiedene Ehe). {rule} This is not computed here: "
             f"church tax is shown as 0 and the {eur(kept)} withheld from {member.name}'s wages is left out of the "
             "balance, i.e. taken as final; the Finanzamt may refund part of it or ask for more.", basis)


def _filing_duty_flags(ctx: Ctx, unit: Unit, other_income: Decimal) -> None:
    """§ 46 Abs. 2 EStG: when an employee's assessment is mandatory (only the cases with a sourced rule)."""
    persons = unit.persons
    if not any(e.gross_wage for p in persons for e in p.employments):
        return
    reasons: list[str] = []
    keys: list[str] = []
    limit_key = "veranlagung_trigger_nebeneinkuenfte_46_2_nr1"
    if ctx.has(limit_key):
        limit = ctx.d(limit_key)
        if other_income > limit:
            reasons.append(f"income without wage-tax deduction (business, rental) of {eur(other_income)} is above "
                           f"{eur(limit)} (Nr. 1)")
        progression = sum((inc.benefits_total(p) + D(p.foreign_exempt_income) for p in persons), ZERO)
        if progression > limit:
            reasons.append(f"wage replacement benefits and other income under the Progressionsvorbehalt of "
                           f"{eur(progression)} are above {eur(limit)} (Nr. 1)")
        if reasons:
            keys.append(limit_key)
    nr2, nr3a = "veranlagung_pflicht_46_2_nr2_rule", "veranlagung_pflicht_46_2_nr3a_rule"
    if ctx.has(nr2) and any(e.tax_class == 6 for p in persons for e in p.employments):
        reasons.append("a wage-tax certificate with tax class VI, the usual sign of wages from several employers "
                       "at the same time (Nr. 2)")
        keys.append(nr2)
    if (ctx.has(nr3a) and unit.joint and all(any(e.gross_wage for e in p.employments) for p in persons)
            and any(e.tax_class in (5, 6) for p in persons for e in p.employments)):
        reasons.append("both spouses earned wages and one was taxed under tax class V or VI (Nr. 3a)")
        keys.append(nr3a)
    if reasons:
        ctx.flag("info", "Filing is likely mandatory", "Filing is likely mandatory (§ 46 Abs. 2 EStG): "
                 + "; ".join(reasons) + ".", ctx.cite(*keys))


def assess(unit: Unit, *, capital_in_tariff: bool = False) -> Estimate:
    ctx = Ctx(unit.year, unit.filing)
    joint = unit.joint
    persons = unit.persons
    factor = unit.shared_factor

    # 1-3: Einkünfte ------------------------------------------------------------------------------------
    emp: dict[str, inc.EmploymentResult | None] = {}
    for p in persons:
        emp[p.id] = inc.employment(ctx, p)
    progression = sum((inc.progression_income(ctx, p, emp[p.id]) for p in persons), ZERO)
    employment = sum((r.income for r in emp.values() if r is not None), ZERO)
    business = sum((inc.business(ctx, p) for p in persons), ZERO)
    rental = sum((inc.rental(ctx, p) for p in persons), ZERO)

    # 4: capital income ---------------------------------------------------------------------------------
    cap = cap_mod.capital_base(ctx, persons, joint)
    in_tariff = capital_in_tariff and cap.present
    capital_personal = cap.taxable if in_tariff else ZERO

    summe = employment + business + rental + capital_personal
    ctx.step("Summe der Einkünfte" + (" (incl. capital income, Günstigerprüfung)" if in_tariff else ""), summe,
             basis="§ 2 Abs. 3 EStG")

    # 5: Entlastungsbetrag, GdE -------------------------------------------------------------------------
    infos = child_mod.classify(ctx, unit.children)
    counted = [i for i in infos if i.counted]
    if unit.single_parent:
        ids = {p.id for p in persons}
        home = [i for i in counted if i.child.lives_with == "both" or i.child.lives_with in ids]
        if not home:
            ctx.flag("check", "Single parent", "single_parent is set but no counted child lives with you; the "
                     "Entlastungsbetrag is left out.")
        else:
            with ctx.guard():
                base = ctx.d("entlastungsbetrag_alleinerziehende")
                further = ctx.d("entlastungsbetrag_per_further_child") * (len(home) - 1)
                amount = min(base + further, max(summe, ZERO))
                ctx.step(f"Entlastungsbetrag für Alleinerziehende ({len(home)} child(ren); {eur(base + further)}, "
                         "not beyond the income)", -amount,
                         "entlastungsbetrag_alleinerziehende", "entlastungsbetrag_per_further_child")
                if amount < base + further:
                    ctx.simplify("Entlastungsbetrag: limited to the positive Summe der Einkünfte, so it never creates "
                                 "or increases a loss.")
                summe -= amount
                ctx.simplify("Entlastungsbetrag: granted for the whole year (no monthly reduction, no check of "
                             "other adults in the household).")
    gde = summe
    ctx.step("Gesamtbetrag der Einkünfte", gde, basis="§ 2 Abs. 3 EStG")
    prior = sum((D(p.loss_carryforward) for p in persons), ZERO)
    withheld = sum((D(e.wage_tax) + D(e.soli) + D(e.church_tax) for p in persons for e in p.employments), ZERO)
    church_final: frozenset[str] = frozenset()     # persons whose church tax is not computed (withholding final)
    _general_flags(ctx)
    _filing_duty_flags(ctx, unit, business + rental)

    income = {"employment": money(employment), "capital_personal": money(capital_personal),
              "business": money(business), "rental": money(rental)}

    def capital_tax() -> Decimal:
        if not cap.present:
            return ZERO
        try:
            return (cap_mod.tariff_credit(ctx, cap, church_final) if in_tariff
                    else cap_mod.flat_tax(ctx, cap, unit.land))
        except Skip:
            ctx.flag("steuerberater", "Capital income", "Capital tax not computed; withholding is taken as final.")
            return ZERO

    if gde < 0:
        loss = -gde
        carry = loss + prior
        ctx.step("Loss of the year (negative Gesamtbetrag der Einkünfte)", loss, basis="§ 10d EStG")
        if prior:
            ctx.step("Plus unused loss carried forward from earlier years", prior, basis=_BASIS_10D)
        ctx.step("Loss to be carried forward (Verlustfeststellung)", carry, basis="§ 10d Abs. 4 EStG")
        ctx.flag("info", "Loss year", f"The Finanzamt determines the remaining loss of {eur(carry)} in a "
                 "Verlustfeststellungsbescheid; Sonderausgaben and allowances do not increase it. This estimate "
                 "shows the whole loss as carried forward, i.e. as if you apply to waive the carry-back (see "
                 "'Loss carry-back').", "§ 10d Abs. 1 und 4 EStG")
        cap_key = "verlustruecktrag_max_joint" if joint else "verlustruecktrag_max_single"
        with ctx.guard():
            back_max = ctx.d(cap_key)
            ctx.flag("check", "Loss carry-back", "By law the loss is first carried back (Verlustrücktrag, § 10d "
                     "Abs. 1 EStG): up to " + eur(back_max) + " of it is deducted from the Gesamtbetrag der Einkünfte "
                     "of the previous year, then of the year before, „vorrangig vor Sonderausgaben, "
                     "außergewöhnlichen Belastungen und sonstigen Abzugsbeträgen“. This happens even if those "
                     "years owed no tax (for example a student with earlier part-time income), so the loss can "
                     "be used up there without any benefit. The carry-back is waived only on application, and "
                     "then entirely: „Auf Antrag des Steuerpflichtigen ist von der Anwendung des "
                     "Verlustrücktrags nach den Sätzen 1 und 2 insgesamt abzusehen.“ This estimate assumes that "
                     "application; without it, the loss carried forward shrinks by what the two previous years "
                     "absorb. Decide before filing.", ctx.cite("verlustruecktrag_rule", cap_key))
        ctap = capital_tax()
        balance = withheld - ctap
        ctx.step("Wage tax, Soli and church tax withheld", withheld, basis="§ 36 Abs. 2 Nr. 2 EStG")
        ctx.step("Balance (positive = refund, negative = additional payment)", balance)
        return Estimate(year=unit.year, filing=unit.filing, steps=ctx.steps, income=income, gde=money(gde),
                        einkommen=money(gde), zve=0, tariff_tax=0, income_tax=0, soli=0.0, church_tax=0.0,
                        capital_tax=money(ctap), withheld=money(withheld), balance=money(balance),
                        loss_carryforward=money(carry), child_allowance_used=False,
                        simplifications=ctx.simplifications, flags=ctx.flags, capital_church=money(cap.church_net))

    # 6: Verlustabzug -------------------------------------------------------------------------------------
    used_loss = ZERO
    remaining = prior
    if prior:
        try:
            sockel_key = "verlustvortrag_sockel_joint" if joint else "verlustvortrag_sockel_single"
            sockel = ctx.d(sockel_key)
            pct = ctx.pct("mindestbesteuerung_percent")
            limit = min(gde, sockel) + pct * max(ZERO, gde - sockel)
            used_loss = min(prior, limit)
            ctx.step(f"Verlustabzug: loss carried forward {eur(prior)}, deducted before Sonderausgaben", -used_loss,
                     sockel_key, "mindestbesteuerung_percent")
            remaining = prior - used_loss
        except Skip:
            pass

    # 7: Sonderausgaben ---------------------------------------------------------------------------------------
    sa_vorsorge = ded.vorsorge(ctx, persons, joint)
    other = ded.other_sonderausgaben(ctx, persons, joint, unit.special, infos, gde, factor)
    # 8: außergewöhnliche Belastungen ---------------------------------------------------------------------
    agb = ded.extraordinary(ctx, persons, joint, unit.extraordinary, gde, len(counted), factor)
    einkommen = gde - used_loss - sa_vorsorge - other.deductible - agb + other.church_surplus
    ctx.step("Einkommen (GdE − Verlustabzug − Sonderausgaben − außergewöhnliche Belastungen)", einkommen,
             basis="§ 2 Abs. 4 EStG")
    if einkommen < 0:
        ctx.flag("info", "Unused deductions", f"Deductions exceed the income by {eur(-einkommen)}; Sonderausgaben "
                 "and außergewöhnliche Belastungen are not carried forward.")

    # 9: children, Günstigerprüfung (§ 31) ---------------------------------------------------------------------
    kids = child_mod.compute(ctx, infos, joint=joint)
    tariff = _Tariff(ctx, joint, progression)
    zve_without = floor_euro(max(ZERO, einkommen))
    zve_with = floor_euro(max(ZERO, einkommen - kids.allowances))
    use_allowances = False
    tax_ok = True
    try:
        t_without = tariff(zve_without)
        t_with = tariff(zve_with) if kids.allowances else t_without
    except Skip:
        tax_ok = False
        t_without = t_with = 0
        ctx.flag("steuerberater", TAX_NOT_COMPUTED, f"The income tax tariff for {ctx.year} is not verified, so "
                 "the income tax, Soli, church tax and the balance were not computed; the balance shown is only "
                 "what was withheld.")
    if kids.allowances and tax_ok:
        saving = t_without - t_with
        use_allowances = saving > kids.kindergeld
        verdict = ("the allowances are deducted and the Kindergeld is added to the tax" if use_allowances
                   else "the Kindergeld stays; no allowances deducted")
        ctx.step(f"Günstigerprüfung: tax saving from the child allowances {eur(saving)} vs. Kindergeld "
                 f"{eur(kids.kindergeld)} — {verdict}", saving, "guenstigerpruefung_rule")
        ctx.simplify("Child Günstigerprüfung: all children are compared together, not child by child.")
    zve = zve_with if use_allowances else zve_without
    if use_allowances:
        ctx.step("Less Kinderfreibetrag + BEA-Freibetrag", -kids.allowances, "kinderfreibetrag_per_parent",
                 "bea_freibetrag_per_parent")
    ctx.step("Zu versteuerndes Einkommen (zvE, rounded down to full euro)", zve, basis="§ 2 Abs. 5 EStG")

    # 10: tariff, reductions -------------------------------------------------------------------------------
    tariff_tax = t_with if use_allowances else t_without
    if tax_ok:
        plain_name = "Splittingtarif" if joint else "Grundtarif"
        if progression:
            plain = tariff.plain(zve)
            ctx.step(f"Tax on the zvE without Progressionsvorbehalt ({plain_name})", plain,
                     basis="§ 32a EStG — " + ("Abs. 5" if joint else "Abs. 1"))
            rate = tariff.rate(zve)
            ctx.step(f"Tarifliche Einkommensteuer with Progressionsvorbehalt (special rate "
                     f"{(rate * 100).quantize(D('0.0001'))} % on the zvE; zvE + {eur(progression)} "
                     "for the rate)", tariff_tax, "progressionsvorbehalt_rule")
            ctx.simplify("Progressionsvorbehalt: the special rate is used without intermediate rounding; the "
                         "tax is rounded down to full euro.")
        else:
            ctx.step(f"Tarifliche Einkommensteuer ({plain_name})", tariff_tax,
                     basis="§ 32a EStG — " + ("Abs. 5 (Splitting)" if joint else "Abs. 1"))
    party_red = min(other.party_reduction, D(tariff_tax))
    hh_red_full = ded.household_reduction(ctx, unit.household, factor)
    hh_red = min(hh_red_full, D(tariff_tax) - party_red)
    if party_red or hh_red:
        ctx.step("Steuerermäßigungen used (§ 34g, § 35a; limited to the tax)", -(party_red + hh_red),
                 basis="§ 34g, § 35a EStG")
    if hh_red_full > hh_red or other.party_reduction > party_red:
        ctx.flag("info", "Tax reductions", "Part of the § 34g / § 35a reductions cannot be used because the tax "
                 "is too low; they are lost (no refund, no carry-forward).")
    kg_back = kids.kindergeld if use_allowances else ZERO
    income_tax = floor_euro(max(ZERO, D(tariff_tax) - party_red - hh_red) + kg_back)
    if kg_back:
        ctx.step("Plus Kindergeld (allowances were deducted)", kg_back, "guenstigerpruefung_rule")
    ctx.step("Festzusetzende Einkommensteuer", income_tax, basis="§ 2 Abs. 6 EStG")

    # Soli and church tax: base with the child allowances in all cases (§ 3 Abs. 2 SolZG, § 51a Abs. 2 EStG)
    base = max(ZERO, D(t_with) - min(D(t_with), other.party_reduction + hh_red_full))
    soli = ZERO
    church = ZERO
    if tax_ok:
        if kids.allowances:
            ctx.step("Base for Soli and church tax (income tax with child allowances in all cases)", base,
                     "soli_bmg_rule", "kirchensteuer_bmg_rule")
        with ctx.guard():
            soli = ctx.soli(base, joint=joint)
            ctx.step("Solidaritätszuschlag", soli, "soli_freigrenze_joint" if joint else "soli_freigrenze_single",
                     "soli_rate", "soli_milderungszone_rate")
        members = [p for p in persons if p.church_member]
        computed = False
        if members and not unit.land:
            ctx.flag("check", "Church tax", "Church member but no Bundesland (land) entered; church tax was not "
                     "computed and the church tax withheld from wages is left out of the balance.")
        elif joint and len(members) == 1:
            _glaubensverschieden_flag(ctx, members[0], unit.land)
        elif members:
            with ctx.guard():
                church = floor_cent(ctx.church_tax(base, unit.land))
                key = f"kirchensteuer_rate_{unit.land.lower()}"
                ctx.step(f"Church tax ({ctx.d(key)} % in {unit.land})", church, key, "kirchensteuer_bmg_rule")
                computed = True
            if joint:
                ctx.simplify("Church tax on a joint return with both spouses church members: both are taken to "
                             "belong to the same church. Spouses of two different churches (konfessionsverschiedene "
                             "Ehe) are not modelled; have the church tax checked in that case.")
            ctx.simplify("Church tax: Kappung, Kirchgeld and Land-specific rounding are not modelled; rounded down "
                         "to cents.")
        if members and not computed:
            church_final = frozenset(p.id for p in members)
            kept = sum((D(e.church_tax) for p in members for e in p.employments), ZERO)
            if kept:
                withheld -= kept
                ctx.step("Church tax withheld from wages left out of the balance (church tax not computed; the "
                         "withholding is taken as final)", -kept, basis="§ 51a EStG; Land Kirchensteuergesetz")

    # 11: withheld, balance ---------------------------------------------------------------------------------
    ctap = capital_tax()
    ctx.step("Wage tax, Soli and church tax withheld (Lohnsteuerbescheinigung)", withheld,
             basis="§ 36 Abs. 2 Nr. 2 EStG")
    balance = withheld - (D(income_tax) + soli + church) - ctap
    ctx.step("Balance (positive = refund, negative = additional payment)", balance)
    if remaining:
        ctx.step("Loss still to carry forward", remaining, basis=_BASIS_10D)

    top = ctx.top_zone_from()
    if top is not None:
        per_head = D(zve) / 2 if joint else D(zve)
        if per_head >= top:
            ctx.flag("steuerberater", "Top tax rate", "The zvE reaches the top tariff zone; planning and "
                     "the details of the return are worth a professional review.", "§ 32a Abs. 1 EStG")

    return Estimate(year=unit.year, filing=unit.filing, steps=ctx.steps, income=income, gde=money(gde),
                    einkommen=money(einkommen), zve=zve, tariff_tax=int(tariff_tax), income_tax=income_tax,
                    soli=money(soli), church_tax=money(church), capital_tax=money(ctap),
                    withheld=money(withheld), balance=money(balance), loss_carryforward=money(remaining),
                    child_allowance_used=use_allowances, simplifications=ctx.simplifications, flags=ctx.flags,
                    church_computed=not church_final, capital_church=money(cap.church_net))
