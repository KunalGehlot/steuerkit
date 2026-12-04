"""Capital income (Anlage KAP): loss pots, Sparer-Pauschbetrag, Abgeltungsteuer and withholding credit."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from steuerkit.model import Person

from .context import ZERO, Ctx, D, Skip, eur, floor_cent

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
    church_member: bool = False         # some person with capital income is a church member
    wants_guenstiger: bool = False


def capital_base(ctx: Ctx, persons: list[Person], joint: bool) -> CapitalResult:
    caps = [(p, p.capital) for p in persons]
    res = CapitalResult()
    if not any(any(getattr(c, f) for f in ("income_with_withholding", "share_gains", "losses_other",
                                           "losses_shares", "withheld_kest", "withheld_soli", "withheld_church",
                                           "foreign_income", "foreign_tax_paid")) for _, c in caps):
        return res
    res.present = True
    res.wants_guenstiger = any(c.guenstigerpruefung for _, c in caps)
    res.church_member = any(p.church_member for p, c in caps if c.income_with_withholding or c.foreign_income)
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
        ctx.flag("steuerberater", "Foreign income (Anlage AUS)",
                 f"Foreign capital income of {eur(res.foreign_income)}: the foreign tax credit is simplified "
                 "and treaty rates are not checked.", "§ 32d Abs. 5 EStG")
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
        pass
    res.taxable = total
    ctx.step("Capital income after Sparer-Pauschbetrag", total)
    return res


def flat_tax(ctx: Ctx, cap: CapitalResult) -> Decimal:
    """Abgeltungsteuer + Soli on the capital income minus what was withheld (negative = refund)."""
    try:
        rate = ctx.pct("abgeltungsteuer_rate")
    except Skip:
        ctx.flag("steuerberater", "Capital income", "Capital tax not computed; withholding is taken as final.")
        return ZERO
    kest = floor_cent(cap.taxable * rate)
    ctx.step(f"Abgeltungsteuer ({rate * 100:.0f} % of the capital income)", kest, "abgeltungsteuer_rate")
    credit = min(cap.foreign_tax_paid, floor_cent(cap.foreign_income * rate), kest)
    if credit:
        ctx.step("Creditable foreign tax (at most the German tax on that income)", -credit,
                 basis="§ 32d Abs. 5 EStG")
        ctx.simplify("Foreign tax credit: at most the flat-rate German tax on the foreign income, per return "
                     "rather than per source and item.")
    kest -= credit
    soli = ctx.soli_flat(kest) if kest > 0 else ZERO
    ctx.step("Solidaritätszuschlag on the Abgeltungsteuer", soli, "soli_capital_income_rule", "soli_rate")
    due = kest + soli
    withheld = cap.withheld_kest + cap.withheld_soli
    if cap.church_member:
        ctx.flag("check", "Church tax on capital income",
                 "Church tax on capital income is not computed (the reduced KapESt formula for church members "
                 "is not modelled); the church tax withheld by the banks is taken as final.",
                 ctx.cite("kirchensteuer_bmg_rule"))
    else:
        withheld += cap.withheld_church
    if withheld:
        ctx.step("Less capital taxes withheld by the banks (KapESt, Soli"
                 + (")" if cap.church_member else ", church tax)"), -withheld, basis="§ 36 Abs. 2 Nr. 2 EStG")
    ctx.step("Capital tax balance (positive = to pay, negative = refund)", due - withheld)
    return due - withheld


def tariff_credit(ctx: Ctx, cap: CapitalResult) -> Decimal:
    """Credits when the capital income is taxed at the personal rate (§ 32d Abs. 6)."""
    credit = cap.withheld_kest + cap.withheld_soli + cap.withheld_church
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
        ctx.step("Credit of capital taxes withheld (and foreign tax) against the assessed tax", -credit,
                 basis="§ 36 Abs. 2 Nr. 2 EStG; § 32d Abs. 6 EStG")
    return -credit
