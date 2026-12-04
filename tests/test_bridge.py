"""Ledger -> TaxReturn: every mapping, the study-cost rule, non-EUR facts, unmapped facts and base precedence."""
from __future__ import annotations

from steuerkit.advise.profile import Degree, Profile
from steuerkit.bridge import MAPPING, UNMAPPED_HINTS, return_from_ledger
from steuerkit.ingest.catalog import FIELDS
from steuerkit.ledger import Fact, Ledger, Source
from steuerkit.model import Child, Employment, Person, TaxReturn

YEAR = 2025


def fact(i: str, field: str, value, unit: str | None = "EUR", **kw) -> Fact:
    kw.setdefault("status", "confirmed")
    return Fact(id=i, category="x", field=field, value=value, unit=unit, **kw)


def ledger(*facts: Fact) -> Ledger:
    return Ledger(tax_year=YEAR, facts=list(facts))


def build(*facts: Fact, **kw):
    return return_from_ledger(ledger(*facts), YEAR, **kw)


def test_every_catalog_field_is_mapped_ignored_or_listed():
    from steuerkit.bridge import IGNORED
    covered = set(MAPPING) | IGNORED | set(UNMAPPED_HINTS)
    assert set(FIELDS) <= covered, sorted(set(FIELDS) - covered)


def test_employment_grouped_per_certificate():
    src1, src2 = [Source(file="a.pdf")], [Source(file="b.pdf")]
    ret, items = build(
        fact("D1", "employer_name", "Muster AG", "text", sources=src1),
        fact("D2", "gross_wage", 50000, sources=src1), fact("D3", "income_tax_withheld", 7000, sources=src1),
        fact("D4", "soli_withheld", 100, sources=src1), fact("D5", "church_tax_withheld", 500, sources=src1),
        fact("D6", "pension_insurance_employee", 4650, sources=src1),
        fact("D7", "pension_insurance_employer", 4650, sources=src1),
        fact("D8", "health_insurance_employee", 3650, sources=src1), fact("D9", "care_insurance_employee", 900, sources=src1),
        fact("D10", "unemployment_insurance_employee", 650, sources=src1),
        fact("D11", "wage_replacement_benefits", 800, sources=src1),
        fact("D12", "tax_free_commute_benefit", 300, sources=src1), fact("D13", "flat_taxed_commute_benefit", 200, sources=src1),
        fact("D14", "tax_class", "1", "text", sources=src1),
        fact("D15", "gross_wage", 10000, sources=src2))
    emps = ret.persons[0].employments
    assert len(emps) == 2
    e = emps[0]
    assert (e.employer, e.gross_wage, e.wage_tax, e.soli, e.church_tax) == ("Muster AG", 50000, 7000, 100, 500)
    assert (e.pension_employee, e.pension_employer, e.health_employee, e.care_employee) == (4650, 4650, 3650, 900)
    assert (e.unemployment_employee, e.wage_replacement, e.tax_free_commute_benefits, e.tax_class) == (650, 800, 500, 1)
    assert emps[1].gross_wage == 10000 and emps[1].tax_class is None


def test_work_expenses_and_wage_replacement():
    ret, _ = build(
        fact("D1", "commute_distance_km", 12, "km"), fact("D2", "office_days", 100, "days"),
        fact("D3", "home_office_days", 80, "days"), fact("D4", "public_transport_costs", 600),
        fact("D5", "work_equipment", 900), fact("D6", "training_costs", 200), fact("D7", "professional_literature", 50),
        fact("D8", "union_fees", 90), fact("D9", "application_costs", 40), fact("D10", "job_moving_costs", 700),
        fact("D11", "phone_internet_costs", 120), fact("D12", "business_travel_costs", 300),
        fact("D13", "tax_software_costs", 30),
        fact("D14", "unemployment_benefit", 2000), fact("D15", "parental_allowance", 3000), fact("D16", "sick_pay", 400))
    p = ret.persons[0]
    w = p.work_expenses
    assert (w.commute_km, w.commute_days, w.homeoffice_days, w.commute_public_transport_cost) == (12, 100, 80, 600)
    assert (w.work_equipment, w.training, w.union_fees, w.job_applications) == (900, 250, 90, 40)
    assert (w.moving, w.phone_internet, w.travel, w.other) == (700, 120, 300, 30)
    assert (p.wage_replacement.alg1, p.wage_replacement.elterngeld, p.wage_replacement.krankengeld) == (2000, 3000, 400)


def test_capital_insurance_household_extraordinary_special():
    ret, items = build(
        fact("D1", "capital_income_total", 1500), fact("D2", "capital_gains_tax_withheld", 300),
        fact("D3", "soli_on_capital", 16), fact("D4", "church_tax_on_capital", 24),
        fact("D5", "saver_allowance_used", 1000), fact("D6", "capital_losses", 80),
        fact("D7", "foreign_withholding_tax", 12), fact("D8", "foreign_capital_income", 90),
        fact("D9", "liability_insurance", 60), fact("D10", "accident_insurance", 40), fact("D11", "life_insurance", 100),
        fact("D12", "disability_insurance", 500),
        fact("D13", "household_services_costs", 400), fact("D14", "craftsman_labour_costs", 900),
        fact("D15", "medical_costs", 250), fact("D16", "care_costs", 70),
        fact("D17", "donation", 100), fact("D18", "church_tax_paid_extra", 55))
    p = ret.persons[0]
    c = p.capital
    assert (c.income_with_withholding, c.withheld_kest, c.withheld_soli, c.withheld_church) == (1500, 300, 16, 24)
    assert (c.sparer_used, c.losses_other, c.foreign_tax_paid, c.foreign_income) == (1000, 80, 12, 90)
    assert p.other_insurance == 700
    assert (ret.household.services, ret.household.craftsmen_labour) == (400, 900)
    assert (ret.extraordinary.illness_costs, ret.extraordinary.care_costs) == (250, 70)
    assert (ret.special.donations, ret.special.church_tax_paid) == (100, 55)
    assert any("D6" in i and i.startswith("ask") for i in items)


def test_additional_health_insurance_only_when_basic_cover():
    ret, items = build(fact("D1", "additional_health_insurance", 2400, label="Basistarif Krankenversicherung"),
                       fact("D2", "additional_health_insurance", 300, label="Zahnzusatz"))
    assert ret.persons[0].private_health == 2400
    assert any("D2" in i and i.startswith("unmapped") for i in items) and not any("D1 " in i for i in items)


def test_private_pension_is_an_open_item():
    ret, items = build(fact("D1", "private_pension", 1200))
    assert ret.persons[0].ruerup == 0
    assert any("D1" in i and "Riester" in i for i in items)


def test_study_costs_second_degree_become_training():
    prof = Profile(first_degree=Degree(end="2021-07", completed=True),
                   german_study=Degree(start="2024-10", end="2026-09"))
    ret, items = build(fact("D1", "study_tuition", 3000), fact("D2", "study_materials", 400), profile=prof)
    assert ret.persons[0].work_expenses.training == 3400 and ret.persons[0].first_education_costs == 0
    assert sum("second degree" in i for i in items) == 1


def test_study_costs_otherwise_first_education():
    prof = Profile(first_degree=Degree(completed=False), german_study=Degree(start="2024-10", end="2026-09"))
    for pr in (prof, None):
        ret, items = build(fact("D1", "study_tuition", 3000), fact("D2", "own_education_costs", 500), profile=pr)
        p = ret.persons[0]
        assert p.first_education_costs == 3500 and p.work_expenses.training == 0
        assert any("first_education_costs" in i for i in items)


def test_non_eur_skipped_unconfirmed_ignored():
    ret, items = build(fact("D1", "gross_wage", 5000, "USD"), fact("D2", "donation", 50, status="proposed"),
                       fact("D3", "donation", 70, status="rejected"))
    assert ret.persons[0].employments == [] and ret.special.donations == 0
    assert items == ["convert: D1 gross_wage is in USD: convert to EUR first, then re-run"]


def test_unmapped_facts_become_open_items_with_ids_and_identifiers_are_dropped():
    _, items = build(fact("D1", "support_relatives_abroad", 1800), fact("D2", "visa_residence_fees", 100),
                     fact("D3", "blocked_account_fees", 20), fact("D4", "degree_recognition_costs", 200),
                     fact("D5", "scholarship", 1000), fact("D6", "foreign_employment_income", 3000),
                     fact("D7", "tax_id", "12345678901", "text"), fact("D8", "full_name", "Erika", "text"))
    for i in ("D1", "D2", "D3", "D4", "D5", "D6"):
        assert any(x.startswith("unmapped") and f"{i} " in x for x in items), i
    assert not any("D7" in x or "D8" in x for x in items)


def test_childcare_needs_a_child():
    ret, items = build(fact("D1", "childcare_costs", 1500))
    assert any(i.startswith("ask") and "childcare" in i for i in items) and not ret.children
    base = TaxReturn(year=YEAR, persons=[Person()], children=[Child(birth_year=2022)])
    ret, items = build(fact("D1", "childcare_costs", 1500), base=base)
    assert ret.children[0].childcare_costs == 1500


def test_base_wins_for_scalars_and_ledger_fills_zeros():
    base = TaxReturn(year=YEAR, land="BY", single_parent=True, children=[Child(birth_year=2020)],
                     persons=[Person(church_member=True, work_expenses={"homeoffice_days": 30},
                                     employments=[Employment(employer="Muster AG", gross_wage=40000)])])
    src = [Source(file="a.pdf")]
    ret, _ = build(fact("D1", "employer_name", "Muster AG", "text", sources=src),
                   fact("D2", "gross_wage", 99999, sources=src), fact("D3", "income_tax_withheld", 6000, sources=src),
                   fact("D4", "home_office_days", 200, "days"), fact("D5", "union_fees", 90), base=base)
    p = ret.persons[0]
    assert ret.land == "BY" and ret.single_parent and ret.children[0].birth_year == 2020 and p.church_member
    assert len(p.employments) == 1
    assert (p.employments[0].gross_wage, p.employments[0].wage_tax) == (40000, 6000)
    assert (p.work_expenses.homeoffice_days, p.work_expenses.union_fees) == (30, 90)


def test_joint_marker_and_split_note():
    base = TaxReturn(year=YEAR, filing="joint", persons=[Person(id="A"), Person(id="B")])
    b = fact("D2", "union_fees", 70)
    object.__setattr__(b, "person", "B")  # a marker carried on the fact, if the ledger ever has one
    ret, items = build(fact("D1", "union_fees", 50), b, base=base)
    assert ret.persons[0].work_expenses.union_fees == 50 and ret.persons[1].work_expenses.union_fees == 70
    assert any("check the split" in i for i in items)
