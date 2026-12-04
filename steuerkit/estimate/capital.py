"""Capital income (Anlage KAP): loss pots, Sparer-Pauschbetrag, Abgeltungsteuer and withholding credit."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from steuerkit.model import Person

from .context import ONE, ZERO, Ctx, D, Skip, eur, floor_cent

_BASIS_POTS = "§ 20 Abs. 6 EStG (Verlustverrechnung; Aktienverlusttopf Satz 4)"


@dataclass
class CapitalResult:
    present: bool = False
    taxable: Decimal = ZERO            # after loss offset and Sparer-Pauschbetrag (never negative)
    foreign_income: Decimal = ZERO
    foreign_tax_paid: Decimal = ZERO
    withheld_kest: Decimal = ZERO
    withheld_soli: Decimal = ZERO
    withheld_church: Decimal = ZERO
    wants_guenstiger: bool = False
    shares: list[Share] = field(default_factory=list)   # the taxable income attributed to each person
    church_net: Decimal = ZERO         # set by flat_tax / tariff_credit: the church-tax part of their result


@dataclass
class Share:
    """One person's part of the capital income (church tax on it follows the person, § 51a Abs. 2b EStG)."""

    person: Person
    taxable: Decimal = ZERO
    foreign_income: Decimal = ZERO
    foreign_tax_paid: Decimal = ZERO
    withheld_church: Decimal = ZERO


def capital_base(ctx: Ctx, persons: list[Person], joint: bool) -> CapitalResult:
    caps = [(p, p.capital) for p in persons]
    res = CapitalResult()
    if not any(any(getattr(c, f) for f in ("income_with_withholding", "share_gains", "losses_other",
                                           "losses_shares", "withheld_kest", "withheld_soli", "withheld_church",
                                           "foreign_income", "foreign_tax_paid")) for _, c in caps):
        return res
    res.present = True
    res.wants_guenstiger = any(c.guenstigerpruefung for _, c in caps)
    res.withheld_kest = sum((D(c.withheld_kest) for _, c in caps), ZERO)
    res.withheld_soli = sum((D(c.withheld_soli) for _, c in caps), ZERO)
    res.withheld_church = sum((D(c.withheld_church) for _, c in caps), ZERO)
    res.foreign_income = sum((D(c.foreign_income) for _, c in caps), ZERO)
    res.foreign_tax_paid = sum((D(c.foreign_tax_paid) for _, c in caps), ZERO)

    certified = sum((D(c.income_with_withholding) for _, c in caps), ZERO)
    share_gains = sum((D(c.share_gains) for _, c in caps), ZERO)
    losses_shares = sum((D(c.losses_shares) for _, c in caps), ZERO)
    losses_other = sum((D(c.losses_other) for _, c in caps), ZERO)
    if share_gains > certified:
        ctx.flag("check", "Capital income", "share_gains exceed income_with_withholding; the share gains are "
                 "taken to be part of the certified income.")
        share_gains = certified
    who = persons[0].name if len(persons) == 1 else "both spouses"
    if certified:
        ctx.step(f"Capital income per bank certificates (incl. share gains) — {who}", certified, basis="§ 20 EStG")
    if res.foreign_income:
        ctx.step(f"Foreign capital income without German withholding — {who}", res.foreign_income,
                 basis="§ 20 EStG; § 32d Abs. 3 EStG")
        ctx.flag("steuerberater", "Foreign capital income (Anlage KAP)",
                 f"Foreign capital income of {eur(res.foreign_income)}: declare it on Anlage KAP under "
                 "„Kapitalerträge, die nicht dem inländischen Steuerabzug unterlegen haben“ (Ausländische "
                 "Kapitalerträge) and the foreign tax under „Anrechenbare noch nicht angerechnete ausländische "
                 "Steuern“. The foreign tax credit is simplified and treaty rates are not checked.",
                 "§ 32d Abs. 3 und 5 EStG")
    share_net = share_gains - losses_shares
    if losses_shares:
        used = min(losses_shares, share_gains)
        ctx.step("Share losses, offset only against share gains", -used, basis=_BASIS_POTS)
        if share_net < 0:
            ctx.flag("info", "Capital losses", f"Share losses of {eur(-share_net)} remain; the Finanzamt "
                     "carries them forward for share gains of later years.", _BASIS_POTS)
            share_net = ZERO
    total = (certified - share_gains) + res.foreign_income + share_net
    if losses_other:
        used = min(losses_other, total)
        ctx.step("Other capital losses, offset against capital income", -used, basis=_BASIS_POTS)
        if losses_other > total:
            ctx.flag("info", "Capital losses", f"Capital losses of {eur(losses_other - total)} remain; they are "
                     "carried forward against capital income only.", _BASIS_POTS)
        total = max(ZERO, total - losses_other)
    if joint:
        ctx.simplify("Capital income of both spouses is pooled for the loss offset and the joint "
                     "Sparer-Pauschbetrag (half per spouse, the unused part moving to the other spouse, gives the "
                     "same total).")
    ctx.simplify("Capital losses: share losses offset only share gains; other losses offset any capital "
                 "income. Bank loss certificates are taken as entered.")
    key = "sparer_pauschbetrag_joint" if joint else "sparer_pauschbetrag_single"
    keys = (key, "sparer_pauschbetrag_joint_split_rule") if joint else (key,)
    try:
        allowance = ctx.d(key)
        used = min(allowance, total)
        ctx.step(f"Sparer-Pauschbetrag (at most {eur(allowance)}, not beyond the income)", -used, *keys)
        total -= used
    except Skip:
        allowance = None
    res.taxable = total
    ctx.step("Capital income after Sparer-Pauschbetrag", total)
    res.shares = _attribute(ctx, persons, total, allowance if joint else None)
    return res


def _own_net(c) -> Decimal:
    """One person's capital income after their own loss offset, before the Sparer-Pauschbetrag."""
    certified = D(c.income_with_withholding)
    share_gains = min(D(c.share_gains), certified)
    share_net = max(ZERO, share_gains - D(c.losses_shares))
    return max(ZERO, (certified - share_gains) + D(c.foreign_income) + share_net - D(c.losses_other))


def _attribute(ctx: Ctx, persons: list[Person], total: Decimal, joint_allowance: Decimal | None) -> list[Share]:
    """Split the pooled taxable capital income between the spouses (needed for church tax on it)."""
    shares = [Share(p, foreign_income=D(p.capital.foreign_income), foreign_tax_paid=D(p.capital.foreign_tax_paid),
                    withheld_church=D(p.capital.withheld_church)) for p in persons]
    if len(shares) == 1:
        shares[0].taxable = total
        return shares
    nets = [_own_net(p.capital) for p in persons]
    if joint_allowance is not None:
        # § 20 Abs. 9 Satz 3: half per spouse; the part one spouse cannot use moves to the other
        half = joint_allowance / 2
        used = [min(n, half + max(ZERO, half - other)) for n, other in zip(nets, reversed(nets), strict=True)]
        own = [n - u for n, u in zip(nets, used, strict=True)]
    else:
        own = list(nets)
    if sum(own, ZERO) == total:
        for sh, amount in zip(shares, own, strict=True):
            sh.taxable = amount
        return shares
    # losses of one spouse offset the other's income: attribute in proportion to each spouse's own net income
    base = sum(nets, ZERO)
    for sh, n in zip(shares, nets, strict=True):
        sh.taxable = total * n / base if base else ZERO
    if len({p.church_member for p in persons}) > 1:
        ctx.simplify("Capital income with losses offset across spouses: the taxable capital income is attributed "
                     "to each spouse in proportion to their own net capital income (this only matters for the "
                     "church tax on it).")
    return shares


def flat_tax(ctx: Ctx, cap: CapitalResult, land: str) -> Decimal:
    """Abgeltungsteuer, Soli and church tax on the capital income minus what was withheld (negative = refund).

    For church members the tax is reduced by a share of the church tax on it (§ 32d Abs. 1 Satz 3-5 EStG) and the
    church tax is the church-tax rate times that reduced tax (§ 51a Abs. 2b, 2d EStG).
    """
    try:
        rate = ctx.pct("abgeltungsteuer_rate")
    except Skip:
        ctx.flag("steuerberater", "Capital income", "Capital tax not computed; the bank withholding (KapESt, Soli, "
                 "church tax) is taken as final.")
        return ZERO
    members = [sh for sh in cap.shares if sh.person.church_member]
    church_rate = reduction = None
    if any(sh.taxable for sh in members):
        if not land:
            ctx.flag("check", "Church tax on capital income", "Church member with capital income but no "
                     "Bundesland (land) entered: the church-member reduction of the Abgeltungsteuer and the church "
                     "tax on capital income are not computed, and the church tax withheld by the banks is left out "
                     "of the balance (taken as final).")
        else:
            try:
                church_rate = ctx.pct(f"kirchensteuer_rate_{land.lower()}")
                reduction = ctx.pct("abgeltungsteuer_kirchensteuer_minderung_percent")
                ctx.v("kirchensteuer_capital_income_rule")
            except Skip:
                church_rate = reduction = None
                ctx.flag("check", "Church tax on capital income", "The church tax on capital income is not "
                         "computed (a value for it is not verified); the church tax withheld by the banks is left "
                         "out of the balance (taken as final).")
    church_ok = church_rate is not None

    def group(shares: list[Share]) -> tuple[Decimal, Decimal]:
        e = sum((sh.taxable for sh in shares), ZERO)
        q = sum((min(sh.foreign_tax_paid, floor_cent(sh.foreign_income * rate)) for sh in shares), ZERO)
        return e, min(q, floor_cent(e * rate))

    others = [sh for sh in cap.shares if not (church_ok and sh.person.church_member)]
    e_plain, q_plain = group(others)
    e_church, q_church = group(members) if church_ok else (ZERO, ZERO)
    kest = ZERO
    if e_plain or not e_church:
        plain = floor_cent(e_plain * rate)
        ctx.step(f"Abgeltungsteuer ({rate * 100:.0f} % of the capital income"
                 + (" of the non-member" if e_church else "") + ")", plain, "abgeltungsteuer_rate")
        kest += plain
    credit = q_plain + q_church
    if credit:
        ctx.step("Creditable foreign tax (at most the German tax on that income)", -credit,
                 basis="§ 32d Abs. 1 Satz 2, Abs. 5 EStG")
        ctx.simplify("Foreign tax credit: at most the flat-rate German tax on the foreign income, per person "
                     "rather than per source and item.")
    kest -= q_plain
    church = ZERO
    if e_church and church_rate is not None and reduction is not None:
        who = ", ".join(sh.person.name for sh in members if sh.taxable)
        reduced = floor_cent((e_church * rate - q_church) / (ONE + reduction * church_rate))
        ctx.step(f"Abgeltungsteuer for the church member ({who}): ({rate * 100:.0f} % × {eur(e_church)}"
                 + (f" − {eur(q_church)} foreign tax" if q_church else "")
                 + f") ÷ (1 + {(reduction * 100).normalize()} % × {(church_rate * 100).normalize()} % church tax)",
                 reduced,
                 "abgeltungsteuer_rate", "abgeltungsteuer_kirchensteuer_minderung_percent")
        kest += reduced
        church = floor_cent(church_rate * reduced)
        ctx.step(f"Church tax on capital income ({(church_rate * 100).normalize()} % in {land} of the reduced "
                 f"Abgeltungsteuer) — {who}", church, f"kirchensteuer_rate_{land.lower()}",
                 "kirchensteuer_capital_income_rule")
        ctx.simplify("Church tax on capital income: rounded down to cents; Kappung and Kirchgeld are not "
                     "modelled.")
    soli = ctx.soli_flat(kest) if kest > 0 else ZERO
    ctx.step("Solidaritätszuschlag on the Abgeltungsteuer", soli, "soli_capital_income_rule", "soli_rate")
    due = kest + soli + church
    withheld = cap.withheld_kest + cap.withheld_soli
    final = credited_church = ZERO
    for sh in cap.shares:
        if sh.person.church_member and sh.taxable and not church_ok:
            final += sh.withheld_church
        else:
            credited_church += sh.withheld_church
    withheld += credited_church
    cap.church_net = church - credited_church
    if withheld:
        ctx.step("Less capital taxes withheld by the banks (KapESt, Soli, church tax"
                 + (f"; without {eur(final)} church tax taken as final" if final else "") + ")", -withheld,
                 basis="§ 36 Abs. 2 Nr. 2 EStG")
    ctx.step("Capital tax balance (positive = to pay, negative = refund)", due - withheld)
    return due - withheld


def tariff_credit(ctx: Ctx, cap: CapitalResult, church_final: frozenset[str] = frozenset()) -> Decimal:
    """Credits when the capital income is taxed at the personal rate (§ 32d Abs. 6).

    ``church_final``: ids of persons whose church tax is not computed in this estimate; the church tax the banks
    withheld from them is then taken as final instead of credited.
    """
    kept = sum((D(p.capital.withheld_church) for p in (sh.person for sh in cap.shares) if p.id in church_final),
               ZERO)
    credit = cap.withheld_kest + cap.withheld_soli + cap.withheld_church - kept
    cap.church_net = -(cap.withheld_church - kept)
    if cap.foreign_tax_paid:
        try:
            rate = ctx.pct("abgeltungsteuer_rate")
            foreign = min(cap.foreign_tax_paid, floor_cent(cap.foreign_income * rate))
        except Skip:
            foreign = ZERO
        if foreign:
            ctx.simplify("Foreign tax credit under the Günstigerprüfung: capped at the flat-rate tax on the "
                         "foreign income instead of the personal average rate.")
        credit += foreign
    if credit:
        ctx.step("Credit of capital taxes withheld (and foreign tax) against the assessed tax"
                 + (f"; without {eur(kept)} church tax taken as final" if kept else ""), -credit,
                 basis="§ 36 Abs. 2 Nr. 2 EStG; § 32d Abs. 6 EStG")
    return -credit
