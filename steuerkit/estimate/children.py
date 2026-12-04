"""Children: which ones count, Kindergeld and the Freibeträge für Kinder (§ 31, § 32, § 66 EStG)."""
from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal

from steuerkit.model import Child

from .context import ZERO, Ctx, Skip, eur

# 2022 Kindergeld depended on the child's position (§ 66 Abs. 1 EStG 2022): 1st and 2nd, 3rd, 4th and later.
_KINDERGELD_2022_BY_POSITION = (
    "kindergeld_per_child_month_1st_2nd",
    "kindergeld_per_child_month_1st_2nd",
    "kindergeld_per_child_month_3rd",
)
_KINDERGELD_2022_LATER = "kindergeld_per_child_month_4th_plus"


@dataclass
class ChildInfo:
    child: Child
    name: str
    age: int                # age reached in the year (year − birth year)
    counted: bool


@dataclass
class ChildrenResult:
    infos: list[ChildInfo] = field(default_factory=list)
    allowances: Decimal = ZERO      # Kinderfreibetrag + BEA-Freibetrag for this assessment
    kindergeld: Decimal = ZERO      # Kindergeld counted in the Günstigerprüfung for this assessment
    keys: tuple[str, ...] = ()

    @property
    def counted(self) -> list[ChildInfo]:
        return [i for i in self.infos if i.counted]


def classify(ctx: Ctx, children: list[Child]) -> list[ChildInfo]:
    out: list[ChildInfo] = []
    if not children:
        return out
    try:
        basic, edu = int(ctx.v("kind_age_limit_basic")), int(ctx.v("kind_age_limit_education"))
    except Skip:
        return [ChildInfo(c, c.label or f"Child {i + 1}", ctx.year - c.birth_year, False)
                for i, c in enumerate(children)]
    basis = ctx.cite("kind_age_limit_basic", "kind_age_limit_education")
    for i, c in enumerate(children):
        name = c.label or f"Child {i + 1}"
        age = ctx.year - c.birth_year
        counted = c.kindergeld_months > 0
        if age < 0:
            ctx.flag("check", "Children", f"{name}: born after {ctx.year}; left out.")
            counted = False
        elif not counted:
            pass
        elif age > basic and not (c.in_education and age <= edu):
            counted = False
            ctx.flag("check", "Children", f"{name} turns {age} in {ctx.year}: a child of this age counts only "
                     f"while in education and under {edu} (or for other § 32 Abs. 4 reasons); left out.", basis)
        elif age == basic and not c.in_education or age == edu and c.in_education:
            ctx.flag("check", "Children", f"{name} reaches the age limit in {ctx.year}; only the months before "
                     "the birthday count — enter them as kindergeld_months.", basis)
        if c.in_education and age >= basic and counted:
            ctx.flag("info", "Ausbildungsfreibetrag", f"{name} is an adult in education: an Ausbildungsfreibetrag "
                     "(§ 33a Abs. 2 EStG) may apply if the child lives away from home; it is not modelled.",
                     ctx.cite("ausbildungsfreibetrag"))
        out.append(ChildInfo(c, name, age, counted))
    ctx.simplify("Child ages are taken from the birth year only; the months that count are the "
                 "kindergeld_months entered.")
    return out


def _monthly_kindergeld(ctx: Ctx, position: int) -> tuple[Decimal, str]:
    if ctx.has("kindergeld_per_child_month"):
        return ctx.d("kindergeld_per_child_month"), "kindergeld_per_child_month"
    key = (_KINDERGELD_2022_BY_POSITION[position] if position < len(_KINDERGELD_2022_BY_POSITION)
           else _KINDERGELD_2022_LATER)
    return ctx.d(key), key


def compute(ctx: Ctx, infos: list[ChildInfo], *, joint: bool) -> ChildrenResult:
    res = ChildrenResult(infos=infos)
    counted = sorted(res.counted, key=lambda i: i.child.birth_year)   # oldest first (2022 positions)
    if not counted:
        return res
    keys: list[str] = []
    try:
        kfb, bea = ctx.d("kinderfreibetrag_per_parent"), ctx.d("bea_freibetrag_per_parent")
    except Skip:
        kfb = bea = None
    if kfb is not None:
        keys += ["kinderfreibetrag_per_parent", "bea_freibetrag_per_parent"]
    has_tiers = not ctx.has("kindergeld_per_child_month")
    for pos, info in enumerate(counted):
        c = info.child
        whole = joint or c.allowance_share == "full"
        parents = 2 if whole else 1
        if not joint and c.allowance_share == "full":
            ctx.flag("steuerberater", "Child allowance transfer", f"{info.name}: the other parent's Kinderfreibetrag "
                     "and BEA-Freibetrag are taken as transferred to you (Anlage Kind); the conditions "
                     "(§ 32 Abs. 6 Satz 6–11 EStG) are not checked.")
        if kfb is not None:
            amount = (kfb + bea) * parents * c.kindergeld_months / 12
            share = "both parents" if whole else "your half"
            ctx.step(f"Kinderfreibetrag + BEA-Freibetrag ({share}, {c.kindergeld_months} months) — {info.name}",
                     amount, "kinderfreibetrag_per_parent", "bea_freibetrag_per_parent")
            res.allowances += amount
        try:
            monthly, key = _monthly_kindergeld(ctx, pos)
            kg = monthly * c.kindergeld_months
            label = f"Kindergeld ({c.kindergeld_months} months × {eur(monthly)}"
            used = [key]
            if ctx.has("kinderbonus_once"):
                kg += ctx.d("kinderbonus_once")
                used.append("kinderbonus_once")
                label += " + Kinderbonus"
            if not whole:
                kg = kg / 2
                label += ", half"
            ctx.step(f"{label}) — {info.name}", kg, *used)
            res.kindergeld += kg
            keys += [k for k in used if k not in keys]
        except Skip:
            pass
    if has_tiers:
        ctx.simplify("Kindergeld by position (2022): children are ordered by birth year among the children "
                     "on this return; older children outside the return are not counted.")
    res.keys = tuple(keys)
    return res
