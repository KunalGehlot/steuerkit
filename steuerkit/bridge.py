"""Ledger -> TaxReturn: turn confirmed facts from documents and statements into the tool-neutral return.

Only facts with ``status == "confirmed"`` count, and only in euros (a fact in another currency is skipped and
listed as an open item). Everything the model cannot hold becomes an open item with its fact id; nothing is
silently dropped. Identifiers (Steuer-ID, name, address ...) are never copied.

``base`` is a hand-written return: it wins for the scalar household fields (filing, land, church membership,
children, single parent, disability ...), and ledger amounts only fill amounts that are 0 (or empty) in it.
For a joint return a fact goes to the person named by a ``person``/``owner`` marker on the fact (A or B) if the
ledger has one, otherwise to A with an open item asking you to check the split.

Open items start with a kind: ``convert`` (not in EUR), ``unmapped`` (no model field), ``ask`` (a question the
ledger cannot answer), ``check`` (a rule applied or a value that needs your eye).
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any

from pydantic import BaseModel

from steuerkit.advise.profile import Profile
from steuerkit.ledger import Fact, Ledger
from steuerkit.model import Employment, Person, TaxReturn

# ---------------------------------------------------------------------------------------------------------
# The mapping table: catalog field -> where it lands in the model. One place, easy to read.
# Targets are "<section>.<model field>"; facts of the same field are summed (the commute distance takes the
# largest value). Sections: emp = Employment, work = WorkExpenses, wage = WageReplacement, cap = Capital,
# person = Person, household / special / extra = the return-level blocks.
# ---------------------------------------------------------------------------------------------------------
MAPPING: dict[str, str] = {
    # Lohnsteuerbescheinigung (one Employment per certificate)
    "employer_name": "emp.employer",
    "gross_wage": "emp.gross_wage",
    "income_tax_withheld": "emp.wage_tax",
    "soli_withheld": "emp.soli",
    "church_tax_withheld": "emp.church_tax",
    "wage_replacement_benefits": "emp.wage_replacement",
    "tax_free_commute_benefit": "emp.tax_free_commute_benefits",
    "flat_taxed_commute_benefit": "emp.tax_free_commute_benefits",
    "pension_insurance_employer": "emp.pension_employer",
    "pension_insurance_employee": "emp.pension_employee",
    "health_insurance_employee": "emp.health_employee",
    "care_insurance_employee": "emp.care_employee",
    "unemployment_insurance_employee": "emp.unemployment_employee",
    "tax_class": "emp.tax_class",
    # Werbungskosten
    "commute_distance_km": "work.commute_km",
    "office_days": "work.commute_days",
    "home_office_days": "work.homeoffice_days",
    "public_transport_costs": "work.commute_public_transport_cost",
    "work_equipment": "work.work_equipment",
    "training_costs": "work.training",
    "professional_literature": "work.training",
    "union_fees": "work.union_fees",
    "application_costs": "work.job_applications",
    "job_moving_costs": "work.moving",
    "phone_internet_costs": "work.phone_internet",
    "business_travel_costs": "work.travel",
    "tax_software_costs": "work.other",
    # study costs: the target is chosen by the second-degree rule, see _STUDY
    "study_tuition": "study", "study_materials": "study", "study_travel": "study", "study_relocation": "study",
    "study_loan_interest": "study", "study_application_fees": "study",
    "own_education_costs": "person.first_education_costs",
    # benefits under the Progressionsvorbehalt
    "unemployment_benefit": "wage.alg1",
    "parental_allowance": "wage.elterngeld",
    "sick_pay": "wage.krankengeld",
    # Anlage KAP
    "capital_income_total": "cap.income_with_withholding",
    "capital_gains_tax_withheld": "cap.withheld_kest",
    "soli_on_capital": "cap.withheld_soli",
    "church_tax_on_capital": "cap.withheld_church",
    "saver_allowance_used": "cap.sparer_used",
    "capital_losses": "cap.losses_other",
    "foreign_withholding_tax": "cap.foreign_tax_paid",
    "foreign_capital_income": "cap.foreign_income",
    # insurance
    "liability_insurance": "person.other_insurance",
    "accident_insurance": "person.other_insurance",
    "life_insurance": "person.other_insurance",
    "disability_insurance": "person.other_insurance",
    # § 35a
    "household_services_costs": "household.services",
    "craftsman_labour_costs": "household.craftsmen_labour",
    # außergewöhnliche Belastungen
    "medical_costs": "extra.illness_costs",
    "care_costs": "extra.care_costs",
    # Sonderausgaben
    "donation": "special.donations",
    "church_tax_paid_extra": "special.church_tax_paid",
    "childcare_costs": "child.childcare_costs",
}


# Consumed without a model field and without an open item: identifiers (never copied), and descriptive facts
# that only group or label other facts.
IGNORED = {"full_name", "birth_date", "address", "tax_id", "tax_number", "marital_status", "employment_period",
           "broker_name", "other"}

# No model field: each becomes an open item saying what to do with it.
UNMAPPED_HINTS: dict[str, str] = {
    "tax_free_meal_allowance": "tax-free meal allowances: enter them in the filing tool next to the travel costs",
    "study_home_days": "study days at home: not part of the return; keep them for the proof",
    "visa_residence_fees": "visa and residence-permit fees are disputed; decide whether to claim them",
    "blocked_account_fees": "blocked-account fees are disputed; decide whether to claim them",
    "degree_recognition_costs": "degree recognition and translation costs: enter in the filing tool (training)",
    "scholarship": "a tax-free scholarship reduces the costs it paid for; enter the net costs",
    "support_relatives_abroad": "support for relatives abroad (§ 33a): no field yet, enter it in the filing tool",
    "foreign_employment_income": "foreign wages: Progressionsvorbehalt, no field yet, enter in the filing tool",
    "foreign_tax_withheld": "foreign tax withheld outside capital income: no field yet",
    "private_pension": "Riester or Rürup/Basisrente? Ask which it is, then enter it as ruerup or in Anlage AV",
    "additional_health_insurance": "extra health insurance: only the basic cover counts as private_health; "
                                   "confirm which part is basic cover",
}

_BASIC_MARKERS = ("basis", "basic", "grundversorgung", "pflichtversicherung")


def _num(f: Fact) -> float | None:
    v = f.value
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(str(v).replace(",", ".").strip())
    except ValueError:
        return None


def _person_id(f: Fact, joint: bool) -> str:
    marker = str(getattr(f, "person", None) or getattr(f, "owner", None) or "").strip().upper()
    return "B" if joint and marker in ("B", "2", "PERSON B") else "A"


class _Bridge:
    def __init__(self, year: int, profile: Profile | None, base: TaxReturn | None):
        self.year, self.profile, self.base = year, profile, base
        self.joint = bool(base and base.filing == "joint")
        self.open: list[str] = []
        self.person = {"A": Person(id="A"), "B": Person(id="B")}
        self.groups: dict[tuple[str, str], dict[str, Any]] = defaultdict(dict)  # (person, source) -> Employment
        self.tax_classes: dict[str, int] = {}
        self.ret = TaxReturn(year=year, persons=[Person(id="A")])
        self.childcare = 0.0
        self.split_noted = False

    def note(self, kind: str, text: str) -> None:
        self.open.append(f"{kind}: {text}")

    # ---- study costs: second degree -> Werbungskosten, otherwise Sonderausgaben ----
    def study_target(self) -> str:
        p = self.profile
        if p is not None and p.studying(self.year) and p.second_degree() is True:
            return "work.training"
        return "person.first_education_costs"

    def study_rule_note(self, target: str) -> str:
        if target == "work.training":
            return ("check: study costs booked as work_expenses.training (Werbungskosten): your profile says the "
                    f"{self.year} study is a second degree after a completed first one")
        why = ("your profile says it is a first degree" if self.profile and self.profile.studying(self.year)
               and self.profile.second_degree() is False
               else "the profile does not show a second degree in that year")
        return (f"check: study costs booked as first_education_costs (capped Sonderausgaben, no carryforward): "
                f"{why}; if it is a second degree after a completed first one, move them to work_expenses.training")

    def add(self, section: str, name: str, f: Fact, amount: float, pid: str) -> None:
        person = self.person[pid]
        if section == "person":
            setattr(person, name, getattr(person, name) + amount)
        elif section == "work":
            w = person.work_expenses
            if name == "commute_km":
                if w.commute_km and w.commute_km != amount:
                    self.note("check", f"{f.id} commute distance differs from another fact; the larger one is used")
                w.commute_km = max(w.commute_km, amount)
            elif name in ("commute_days", "homeoffice_days"):
                setattr(w, name, int(getattr(w, name) + round(amount)))
            else:
                setattr(w, name, getattr(w, name) + amount)
        elif section == "wage":
            setattr(person.wage_replacement, name, getattr(person.wage_replacement, name) + amount)
        elif section == "cap":
            setattr(person.capital, name, getattr(person.capital, name) + amount)
        elif section in ("household", "special", "extra"):
            blk = getattr(self.ret, {"extra": "extraordinary"}.get(section, section))
            setattr(blk, name, getattr(blk, name) + amount)
        elif section == "child":
            self.childcare += amount

    def employment(self, f: Fact, name: str, pid: str) -> None:
        key = (pid, f.sources[0].file if f.sources else (f.period or ""))
        g = self.groups[key]
        if name == "employer":
            g["employer"] = str(f.value)
            return
        if name == "tax_class":
            try:
                tc = int(str(f.value).strip()[0])
            except (ValueError, IndexError):
                tc = 0
            if 1 <= tc <= 6:
                self.tax_classes[pid] = tc
            else:
                self.note("check", f"{f.id} tax class {f.value!r} is not a number from 1 to 6; left out")
            return
        n = _num(f)
        if n is None:
            self.note("check", f"{f.id} {f.field} has no numeric value ({f.value!r}); left out")
            return
        g[name] = g.get(name, 0.0) + n

    def run(self, ledger: Ledger) -> None:
        for f in ledger.facts:
            if f.status != "confirmed":
                continue
            self.fact(f)
        for (pid, _src), g in self.groups.items():
            self.person[pid].employments.append(Employment(**g))
        for pid, tc in self.tax_classes.items():
            emps = self.person[pid].employments
            if emps and not any(e.tax_class for e in emps):
                emps[0].tax_class = tc
            elif not emps:
                self.note("check", f"tax class {tc} found but no wage certificate for person {pid}; not entered")

    def fact(self, f: Fact) -> None:
        if f.field in IGNORED:
            return
        if f.foreign_currency():
            self.note("convert", f"{f.id} {f.field} is in {f.foreign_currency()}: convert to EUR first, then re-run")
            return
        pid = _person_id(f, self.joint)
        if self.joint and pid == "A" and not self.split_noted and f.field != "other":
            self.split_noted = True
            self.note("check", "joint return: ledger facts do not say whose they are, so they went to person A "
                               "unless marked; check the split between A and B")
        target = MAPPING.get(f.field)
        if f.field == "additional_health_insurance" and any(
                m in f"{f.label} {f.notes or ''}".lower() for m in _BASIC_MARKERS):
            target = "person.private_health"
        elif f.field in UNMAPPED_HINTS:
            self.note("unmapped", f"{f.id} {f.field} = {f.display_value()}: {UNMAPPED_HINTS[f.field]}")
            return
        if target is None:
            self.note("unmapped", f"{f.id} {f.category}.{f.field} = {f.display_value()}: no model field")
            return
        if target == "study":
            target = self.study_target()
            note = self.study_rule_note(target)
            if note not in self.open:
                self.open.append(note)
        section, name = target.split(".", 1)
        if section == "emp":
            self.employment(f, name, pid)
            return
        n = _num(f)
        if n is None:
            self.note("check", f"{f.id} {f.field} has no numeric value ({f.value!r}); left out")
            return
        if f.field == "capital_losses":
            self.note("ask", f"{f.id} capital losses entered as non-share losses; were they from selling shares? "
                             "Then move them to losses_shares")
        self.add(section, name, f, n, pid)

    # ---- assemble ----
    def build(self) -> TaxReturn:
        base = self.base
        filing = base.filing if base else "single"
        persons = [self.person["A"]] + ([self.person["B"]] if filing == "joint" else [])
        children = list(base.children) if base else []
        if self.childcare:
            if children:
                children[0] = children[0].model_copy(update={"childcare_costs": children[0].childcare_costs
                                                             or self.childcare})
                if len(children) > 1:
                    self.note("check", "childcare costs were put on the first child; split them between children")
            else:
                self.note("ask", f"childcare costs of {self.childcare:.2f} EUR found but the return has no child: "
                                 "add the child (birth year) in the intake, then run the bridge again")
        led = self.ret.model_copy(update={"filing": filing, "persons": persons, "children": children})
        out = led if base is None else _merge(base, led)
        return TaxReturn.model_validate(out.model_dump())


def _empty(v: Any) -> bool:
    return v in (0, 0.0, "", None, False) or v == []


def _fill(base: BaseModel, led: BaseModel) -> BaseModel:
    """A copy of ``base`` whose zero or empty amounts are taken from ``led``."""
    upd: dict[str, Any] = {}
    for name in type(base).model_fields:
        b, ledger_v = getattr(base, name), getattr(led, name)
        if isinstance(b, BaseModel) and isinstance(ledger_v, BaseModel):
            upd[name] = _fill(b, ledger_v)
        elif _empty(b) and not _empty(ledger_v) and not isinstance(ledger_v, list):
            upd[name] = ledger_v
    return base.model_copy(update=upd)


def _merge_employments(base: list[Employment], led: list[Employment]) -> list[Employment]:
    out = list(base)
    for i, e in enumerate(led):
        by_name = [j for j, b in enumerate(out) if e.employer and b.employer.lower() == e.employer.lower()]
        j = by_name[0] if by_name else (i if i < len(base) and not base[i].employer else None)
        if j is None:
            out.append(e)
        else:
            out[j] = _fill(out[j], e)  # type: ignore[assignment]
    return out


# scalar household fields where base always wins, even if the ledger had a value
_BASE_WINS = ("filing", "land", "single_parent")


def _merge(base: TaxReturn, led: TaxReturn) -> TaxReturn:
    persons = []
    for bp, lp in zip(base.persons, led.persons, strict=True):
        merged = _fill(bp, lp)
        merged = merged.model_copy(update={"employments": _merge_employments(bp.employments, lp.employments)})
        persons.append(merged)
    merged_ret = _fill(base, led)
    children = [_fill(b, c) for b, c in zip(base.children, led.children, strict=True)]  # the same children, amounts filled
    return merged_ret.model_copy(update={"persons": persons, "children": children,
                                         **{k: getattr(base, k) for k in _BASE_WINS}})


def return_from_ledger(ledger: Ledger, year: int, *, profile: Profile | None = None,
                       base: TaxReturn | None = None) -> tuple[TaxReturn, list[str]]:
    """Build the return for ``year`` from the ledger's confirmed EUR facts; also return the open items."""
    b = _Bridge(year, profile, base)
    b.run(ledger)
    ret = b.build()
    if base is not None:
        ret = ret.model_copy(update={"year": year})
    return ret, b.open


__all__ = ["MAPPING", "UNMAPPED_HINTS", "return_from_ledger"]
