"""Hand-checked estimate cases. Expected values are computed here from `steuerkit.law` values and the
golden-tested tariff, with the arithmetic written out, never from estimator internals."""
from decimal import ROUND_FLOOR, Decimal

import pytest

from steuerkit import law
from steuerkit.estimate import compare_filing, estimate, render_markdown
from steuerkit.law import tariff
from steuerkit.model import TaxReturn


def V(key, year):
    return Decimal(str(law.value(key, year)))


def floor(x):
    return int(Decimal(x).to_integral_value(rounding=ROUND_FLOOR))


def cents(x):
    return float(Decimal(x).quantize(Decimal("0.01"), rounding=ROUND_FLOOR))


def single(year, **person):
    return TaxReturn.model_validate({"year": year, "persons": [{"id": "A", **person}]})


def step(est, text):
    found = [s for s in est.steps if text in s.label]
    assert found, f"no step containing {text!r}"
    return found[0]


# (a) single employee 2024, low costs -> Arbeitnehmer-Pauschbetrag ------------------------------------------
def test_a_single_employee_pauschbetrag():
    y = 2024
    ret = single(y, employments=[{"gross_wage": 40000, "wage_tax": 5500, "soli": 0,
                                  "pension_employee": 3720, "pension_employer": 3720, "health_employee": 3260,
                                  "care_employee": 680, "unemployment_employee": 520}],
                 work_expenses={"work_equipment": 200})
    est = estimate(ret)
    pb = V("arbeitnehmer_pauschbetrag", y)                       # 200 € itemised < Pauschbetrag
    income = 40000 - pb
    # Altersvorsorge: (3720 + 3720) below the cap, × percent, − employer share
    av = min(Decimal(7440), V("altersvorsorge_hoechstbetrag_single", y)) * V("altersvorsorge_percent", y) / 100 - 3720
    # Basic KV/PV: health reduced for Krankengeld, plus care; unemployment only within the employee cap
    basic = Decimal(3260) * (1 - V("kv_krankengeld_reduction_percent", y) / 100) + 680
    other_vorsorge = max(basic, min(basic + 520, V("sonstige_vorsorge_cap_employee", y)))
    sa_pausch = V("sonderausgaben_pauschbetrag_single", y)      # no church tax / donations
    zve = floor(income - av - other_vorsorge - sa_pausch)
    tax = tariff.income_tax(zve, y)
    soli = tariff.soli(tax, y)
    assert est.income["employment"] == float(income)
    assert est.zve == zve and est.tariff_tax == tax and est.income_tax == tax
    assert est.soli == soli
    assert est.balance == pytest.approx(5500 - tax - soli)
    assert "Arbeitnehmer-Pauschbetrag" in step(est, "Werbungskosten").label


# (b) commute 30 km, 220 days, 100 home office days: 2023 (tiers) vs 2026 (first-km rule) ----------------------
@pytest.mark.parametrize("year", [2023, 2026])
def test_b_commute_and_homeoffice(year):
    ret = single(year, employments=[{"gross_wage": 50000}],
                 work_expenses={"commute_days": 220, "commute_km": 30, "homeoffice_days": 100})
    est = estimate(ret)
    low, high = V("entfernungspauschale_km_1_20", year), V("entfernungspauschale_from_km_21", year)
    commute = 220 * (20 * low + 10 * high)                       # 2023: 220 × (6.00 + 3.80) = 2,156
    home = min(100 * V("homeoffice_per_day", year), V("homeoffice_max_year", year))   # 100 × 6 = 600
    wk = commute + home
    assert wk > V("arbeitnehmer_pauschbetrag", year)
    assert est.income["employment"] == float(50000 - wk)
    if year == 2023:
        assert commute == Decimal("2156.00")
    else:
        assert low == high and commute == Decimal(220 * 30) * low   # 0.38 from the first km: 2,508
    zve = floor(50000 - wk - V("sonderausgaben_pauschbetrag_single", year))
    assert est.zve == zve and est.income_tax == tariff.income_tax(zve, year)


def test_b_union_fees_on_top_of_pauschbetrag_from_2026():
    for year, on_top in ((2025, False), (2026, True)):
        est = estimate(single(year, employments=[{"gross_wage": 50000}], work_expenses={"union_fees": 300}))
        pb = V("arbeitnehmer_pauschbetrag", year)
        assert est.income["employment"] == float(50000 - pb - (300 if on_top else 0))


# (c) second degree, no wage, 9,000 € training costs (2024) -> loss ----------------------------------------------
def test_c_second_degree_loss():
    est = estimate(single(2024, work_expenses={"training": 9000}))
    assert est.income["employment"] == -9000
    assert est.gde == -9000 and est.zve == 0 and est.income_tax == 0
    assert est.loss_carryforward == 9000
    assert any(f.topic == "Loss year" and f.level == "info" for f in est.flags)


# (d) 2025: wage 45,000 and a loss carryforward of 9,000 ------------------------------------------------------
def test_d_loss_carryforward_used():
    y = 2025
    est = estimate(single(y, employments=[{"gross_wage": 45000}], loss_carryforward=9000))
    gde = 45000 - V("arbeitnehmer_pauschbetrag", y)
    assert est.gde == float(gde)
    assert step(est, "Verlustabzug").amount == -9000               # far below the Sockelbetrag
    zve = floor(gde - 9000 - V("sonderausgaben_pauschbetrag_single", y))
    assert est.zve == zve and est.income_tax == tariff.income_tax(zve, y)
    assert est.loss_carryforward == 0


# (e) joint couple 2025, two children; Kindergeld vs allowances; § 35a craftsmen 1,500 € ------------------------
def couple_2025(wage_a, wage_b):
    persons = [{"id": "A", "employments": [{"gross_wage": wage_a, "wage_tax": wage_a * 0.2}]},
               {"id": "B", "employments": [{"gross_wage": wage_b, "wage_tax": wage_b * 0.2}] if wage_b else []}]
    return TaxReturn.model_validate({
        "year": 2025, "filing": "joint", "land": "NI", "persons": persons,
        "children": [{"label": "Mia", "birth_year": 2016}, {"label": "Leo", "birth_year": 2020}],
        "household": {"craftsmen_labour": 1500}})


def _e_expected(wages, n_employed):
    y = 2025
    zve = floor(wages - n_employed * V("arbeitnehmer_pauschbetrag", y) - V("sonderausgaben_pauschbetrag_joint", y))
    allowances = 2 * 2 * (V("kinderfreibetrag_per_parent", y) + V("bea_freibetrag_per_parent", y))  # 2 kids × 2 parents
    kindergeld = 2 * 12 * V("kindergeld_per_child_month", y)
    t_no = tariff.income_tax(zve, y, splitting=True)
    t_with = tariff.income_tax(floor(zve - allowances), y, splitting=True)
    craftsmen = min(Decimal(1500) * V("35a_rate", y) / 100, V("35a_handwerker_cap", y))   # 20 % of 1,500 = 300
    return zve, allowances, kindergeld, t_no, t_with, craftsmen


def test_e_low_income_kindergeld_better():
    est = estimate(couple_2025(30000, 0))
    zve, allowances, kg, t_no, t_with, red = _e_expected(30000, 1)
    assert t_no - t_with <= kg
    assert est.child_allowance_used is False
    assert est.zve == zve and est.tariff_tax == t_no
    assert est.income_tax == floor(t_no - red)
    assert step(est, "§ 35a reduction").amount == float(red) == 300


def test_e_high_income_allowances_better():
    est = estimate(couple_2025(150000, 60000))
    zve, allowances, kg, t_no, t_with, red = _e_expected(210000, 2)
    assert t_no - t_with > kg
    assert est.child_allowance_used is True
    assert est.zve == floor(zve - allowances) and est.tariff_tax == t_with
    assert est.income_tax == floor(t_with - red + kg)              # Kindergeld added back
    base = t_with - red                                           # Soli base: with allowances, without Kindergeld
    assert est.soli == tariff.soli(float(base), 2025, joint=True)


# (f) capital income 2,000 € with full withholding vs. the Sparer-Pauschbetrag; Günstigerprüfung ---------------
def test_f_capital_refund_of_overwithheld_kest():
    y = 2024
    rate = V("abgeltungsteuer_rate", y) / 100
    withheld_kest = Decimal(2000) * rate                        # the bank used no Sparer-Pauschbetrag: 500
    withheld_soli = cents(withheld_kest * V("soli_rate", y) / 100)
    est = estimate(single(y, employments=[{"gross_wage": 40000}],
                          capital={"income_with_withholding": 2000, "withheld_kest": float(withheld_kest),
                                   "withheld_soli": withheld_soli}))
    base = 2000 - V("sparer_pauschbetrag_single", y)            # 1,000
    kest = base * rate                                          # 250
    soli = cents(kest * V("soli_rate", y) / 100)                # 13.75
    expected = float(kest) + soli - float(withheld_kest) - withheld_soli
    assert est.capital_tax == pytest.approx(expected)
    assert est.capital_tax < 0                                   # refund
    assert est.income["capital_personal"] == 0


def test_f_guenstigerpruefung_low_earner():
    y = 2024
    est = estimate(single(y, employments=[{"gross_wage": 12000}],
                          capital={"income_with_withholding": 2000, "withheld_kest": 500, "withheld_soli": 27.5,
                                   "guenstigerpruefung": True}))
    capital = 2000 - V("sparer_pauschbetrag_single", y)
    zve = floor(12000 - V("arbeitnehmer_pauschbetrag", y) + capital - V("sonderausgaben_pauschbetrag_single", y))
    assert zve <= V("grundfreibetrag", y)                         # personal rate 0 < flat rate
    assert est.income["capital_personal"] == float(capital)
    assert est.zve == zve and est.income_tax == tariff.income_tax(zve, y) == 0
    assert est.capital_tax == -527.5                             # all withholding credited
    assert "personal rate is lower" in est.steps[-1].label


def test_f_guenstigerpruefung_keeps_flat_rate_for_high_earner():
    est = estimate(single(2024, employments=[{"gross_wage": 90000}],
                          capital={"income_with_withholding": 3000, "guenstigerpruefung": True}))
    assert est.income["capital_personal"] == 0
    assert "flat rate stays" in est.steps[-1].label


# (g) Elterngeld 8,000 €: Progressionsvorbehalt -------------------------------------------------------------
def test_g_progressionsvorbehalt_raises_the_tax():
    y = 2024
    plain = estimate(single(y, employments=[{"gross_wage": 30000}]))
    est = estimate(single(y, employments=[{"gross_wage": 30000}], wage_replacement={"elterngeld": 8000}))
    zve = floor(30000 - V("arbeitnehmer_pauschbetrag", y) - V("sonderausgaben_pauschbetrag_single", y))
    widened = zve + 8000                                         # Pauschbetrag fully used against the wage
    expected = floor(Decimal(zve) * Decimal(tariff.income_tax(widened, y)) / Decimal(widened))
    assert plain.zve == est.zve == zve
    assert plain.income_tax == tariff.income_tax(zve, y)
    assert est.tariff_tax == expected > plain.income_tax
    assert any("without Progressionsvorbehalt" in s.label for s in est.steps)


def test_g_unused_pauschbetrag_reduces_benefits():
    y = 2024
    est = estimate(single(y, wage_replacement={"alg1": 15000}, businesses=[{"receipts": 30000, "expenses": 5000}]))
    zve = floor(25000 - V("sonderausgaben_pauschbetrag_single", y))
    widened = zve + 15000 - V("arbeitnehmer_pauschbetrag", y)  # no wage: whole Pauschbetrag comes off
    expected = floor(Decimal(zve) * Decimal(tariff.income_tax(widened, y)) / Decimal(floor(widened)))
    assert est.tariff_tax == expected


def test_foreign_exempt_income_progressionsvorbehalt():
    y = 2024
    est = estimate(single(y, employments=[{"gross_wage": 30000}], foreign_exempt_income=20000))
    zve = floor(30000 - V("arbeitnehmer_pauschbetrag", y) - V("sonderausgaben_pauschbetrag_single", y))
    widened = zve + 20000
    assert est.zve == zve
    assert est.tariff_tax == floor(Decimal(zve) * Decimal(tariff.income_tax(widened, y)) / Decimal(widened))
    assert any(f.level == "steuerberater" and "N-AUS" in f.topic for f in est.flags)


# (h) compare_filing -------------------------------------------------------------------------------------------
def test_h_separate_better_with_large_benefits():
    y = 2025
    ret = TaxReturn.model_validate({"year": y, "filing": "joint", "persons": [
        {"id": "A", "employments": [{"gross_wage": 40000}]}, {"id": "B", "wage_replacement": {"alg1": 45000}}]})
    c = compare_filing(ret)
    pb = V("arbeitnehmer_pauschbetrag", y)
    # joint: splitting with the special rate; B's whole Pauschbetrag is unused and comes off the benefits
    zve_j = floor(40000 - pb - V("sonderausgaben_pauschbetrag_joint", y))
    widened = zve_j + 45000 - pb
    joint_tax = floor(Decimal(zve_j) * Decimal(tariff.income_tax(widened, y, splitting=True)) / Decimal(floor(widened)))
    # separate: A alone in the Grundtarif; B has no taxable income, so the benefits change nothing
    zve_a = floor(40000 - pb - V("sonderausgaben_pauschbetrag_single", y))
    sep_tax = tariff.income_tax(zve_a, y)
    assert c["joint"].income_tax == joint_tax
    assert [e.income_tax for e in c["separate"]] == [sep_tax, 0]
    soli_j, soli_s = tariff.soli(joint_tax, y, joint=True), tariff.soli(sep_tax, y)
    assert c["better"] == "separate"
    assert c["difference"] == pytest.approx(float(joint_tax + Decimal(str(soli_j)) - sep_tax - Decimal(str(soli_s))))
    assert "Separate assessment gives the lower total tax" in render_markdown(c["joint"], c)


def test_h_joint_better_single_earner():
    y = 2025
    ret = TaxReturn.model_validate({"year": y, "filing": "joint", "persons": [
        {"id": "A", "employments": [{"gross_wage": 80000}]}, {"id": "B"}]})
    c = compare_filing(ret)
    pb = V("arbeitnehmer_pauschbetrag", y)
    joint_tax = tariff.income_tax(floor(80000 - pb - V("sonderausgaben_pauschbetrag_joint", y)), y, splitting=True)
    sep_tax = tariff.income_tax(floor(80000 - pb - V("sonderausgaben_pauschbetrag_single", y)), y)
    assert c["joint"].income_tax == joint_tax and c["separate"][0].income_tax == sep_tax
    assert c["better"] == "joint"
    total_j = joint_tax + tariff.soli(joint_tax, y, joint=True)
    total_s = sep_tax + tariff.soli(sep_tax, y)
    assert c["difference"] == pytest.approx(total_s - total_j)


# (i) church tax 8 % in BY vs 9 % in NW --------------------------------------------------------------------------
@pytest.mark.parametrize("land", ["BY", "NW"])
def test_i_church_tax_rate_by_land(land):
    y = 2024
    ret = TaxReturn.model_validate({"year": y, "land": land, "persons": [
        {"id": "A", "church_member": True, "employments": [{"gross_wage": 50000, "church_tax": 400}]}]})
    est = estimate(ret)
    # church tax withheld is itself a Sonderausgabe (400 € > Pauschbetrag)
    zve = floor(50000 - V("arbeitnehmer_pauschbetrag", y) - 400)
    tax = tariff.income_tax(zve, y)
    rate = V(f"kirchensteuer_rate_{land.lower()}", y)
    assert est.zve == zve
    assert est.church_tax == cents(Decimal(tax) * rate / 100)
    assert rate == (8 if land == "BY" else 9)


# (k) 2022: Homeoffice 5 €/day, Sparer 801, Kindergeld by position + Kinderbonus ---------------------------------
def test_k_2022_case():
    y = 2022
    ret = TaxReturn.model_validate({
        "year": y, "filing": "joint", "persons": [
            {"id": "A", "employments": [{"gross_wage": 35000}], "work_expenses": {"homeoffice_days": 150},
             "capital": {"income_with_withholding": 1500}},
            {"id": "B"}],
        "children": [{"birth_year": 2010}, {"birth_year": 2012}, {"birth_year": 2015}]})
    est = estimate(ret)
    home = min(150 * V("homeoffice_per_day", y), V("homeoffice_max_year", y))   # 150 × 5 = 750 -> cap 600
    assert step(est, "Homeoffice").amount == float(home)
    assert any("exclusively" in s for s in est.simplifications)
    wk = max(home, V("arbeitnehmer_pauschbetrag", y))
    assert est.income["employment"] == float(35000 - wk)
    # joint Sparer-Pauschbetrag 2022 = 1,602: capital 1,500 is fully covered
    assert step(est, "Sparer-Pauschbetrag").amount == -1500
    assert V("sparer_pauschbetrag_single", y) * 2 == V("sparer_pauschbetrag_joint", y) == 1602
    kg = (12 * (2 * V("kindergeld_per_child_month_1st_2nd", y) + V("kindergeld_per_child_month_3rd", y))
          + 3 * V("kinderbonus_once", y))
    total_kg = sum(Decimal(str(s.amount)) for s in est.steps if s.label.startswith("Kindergeld"))
    assert total_kg == kg                                          # 12 × (219 + 219 + 225) + 300
    assert est.child_allowance_used is False


# Deductions: childcare share exactly 2/3, stepwise zumutbare Belastung, Pauschbeträge, party donations -------
def test_deductions_single_parent_2024():
    y = 2024
    ret = TaxReturn.model_validate({
        "year": y, "single_parent": True, "persons": [{
            "id": "A", "disability_degree": 45, "care_for_pflegegrad": 4,
            "employments": [{"gross_wage": 50000}]}],
        "children": [{"birth_year": 2015}, {"birth_year": 2018, "childcare_costs": 3000}],
        "special": {"donations": 500, "party_donations": 2000},
        "extraordinary": {"illness_costs": 5000}})
    est = estimate(ret)
    entl = V("entlastungsbetrag_alleinerziehende", y) + V("entlastungsbetrag_per_further_child", y)
    gde = 50000 - V("arbeitnehmer_pauschbetrag", y) - entl
    assert est.gde == float(gde)
    # childcare: two thirds of 3,000 = exactly 2,000 (the sourced percentage is 66.666667)
    assert step(est, "Kinderbetreuungskosten").amount == 2000
    # zumutbare Belastung, stepwise, row "1 or 2 children"
    table = law.value("za_belastung_table", y)
    p1, p2, _ = (Decimal(x) for x in table["percent"]["children_1_or_2"])
    b1 = Decimal(table["brackets_eur"][0]["gde_to"])
    zb = b1 * p1 / 100 + (gde - b1) * p2 / 100
    assert step(est, "Außergewöhnliche Belastungen").amount == cents(5000 - zb)
    assert step(est, "Behinderten-Pauschbetrag").amount == float(V("behinderten_pauschbetrag_gdb_40", y))
    assert step(est, "Pflege-Pauschbetrag").amount == float(V("pflege_pauschbetrag_pg4_5", y))
    # party donations: § 34g on the first 1,650 (reduction 825), the rest as Sonderausgaben
    eligible = min(Decimal(2000), V("parteispenden_34g_max_expenses_single", y))
    reduction = min(eligible * V("parteispenden_34g_rate", y) / 100, V("parteispenden_34g_max_reduction_single", y))
    assert step(est, "§ 34g tax reduction").amount == float(reduction)
    assert step(est, "Party donations beyond § 34g").amount == float(2000 - eligible)
    assert step(est, "Donations (at most").amount == 500
    # single filer, half share: half allowances vs half Kindergeld
    kg_half = 12 * V("kindergeld_per_child_month", y) / 2
    assert step(est, "Kindergeld").amount == float(kg_half)


def test_entlastungsbetrag_never_creates_a_loss():
    est = estimate(TaxReturn.model_validate({
        "year": 2024, "single_parent": True, "persons": [{"id": "A", "employments": [{"gross_wage": 3000}]}],
        "children": [{"birth_year": 2018}]}))
    income = 3000 - V("arbeitnehmer_pauschbetrag", 2024)       # 1,770 < Entlastungsbetrag
    assert step(est, "Entlastungsbetrag").amount == -float(income)
    assert est.gde == 0 and est.loss_carryforward == 0


def test_k_2022_single_sparer_801():
    y = 2022
    est = estimate(single(y, employments=[{"gross_wage": 30000}], capital={"income_with_withholding": 1500}))
    assert step(est, "Sparer-Pauschbetrag").amount == -float(V("sparer_pauschbetrag_single", y)) == -801
    kest = (1500 - V("sparer_pauschbetrag_single", y)) * V("abgeltungsteuer_rate", y) / 100   # 699 × 25 %
    assert step(est, "Abgeltungsteuer").amount == cents(kest)
