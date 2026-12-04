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


# (i) audit fixes ---------------------------------------------------------------------------------------------
FAMILY = __import__("pathlib").Path(__file__).resolve().parent.parent / "steuerkit/demo/fixtures/personas/family.yaml"


def joint(year, a, b, **rest):
    return TaxReturn.model_validate({"year": year, "filing": "joint", "persons": [{"id": "A", **a}, {"id": "B", **b}],
                                     **rest})


def _flag(est, topic, level=None):
    found = [f for f in est.flags if f.topic == topic and (level is None or f.level == level)]
    assert found, f"no flag {topic!r} ({level})"
    return found[0]


def test_i_m5_church_member_capital_tax_family_persona():
    """§ 32d Abs. 1 S. 3-5: (e − 4q)/(4 + k), written as (25 % · e − q)/(1 + 25 % · k); church tax = k × that."""
    from steuerkit.model import load_return
    ret = load_return(FAMILY)
    y = ret.year
    est = estimate(ret)
    e = Decimal(3200) - V("sparer_pauschbetrag_joint", y)                            # 1,200, all Person A's
    r, s, k = (V("abgeltungsteuer_rate", y) / 100, V("abgeltungsteuer_kirchensteuer_minderung_percent", y) / 100,
               V("kirchensteuer_rate_nw", y) / 100)
    tax = cents((e * r) / (1 + s * k))
    assert tax == cents((e - 0) / (4 + k))                                             # the statute's formula
    church = cents(Decimal(str(tax)) * k)
    soli = cents(Decimal(str(tax)) * V("soli_rate", y) / 100)
    assert (tax, soli, church) == (293.39, 16.13, 26.40)                               # audit: ≈ 293.40, 16.13
    assert step(est, "Abgeltungsteuer for the church member").amount == tax
    assert step(est, "Church tax on capital income").amount == church
    assert step(est, "Solidaritätszuschlag on the Abgeltungsteuer").amount == soli
    withheld = 391 + 21 + 35
    assert est.capital_tax == pytest.approx(tax + soli + church - withheld)            # -111.08
    assert round(35 - church, 2) == 8.60                                               # church tax refunded
    assert not any("taken as final" in f.message for f in est.flags)


def test_i_m5_mixed_couple_church_tax_only_on_the_members_share():
    y = 2024
    est = estimate(joint(y, {"church_member": True, "capital": {"income_with_withholding": 3000,
                                                                "withheld_church": 50}},
                         {"capital": {"income_with_withholding": 1000}}, land="BE"))
    # § 20 Abs. 9 S. 3: half the joint allowance each; B uses 1,000 of it, A the other half -> A taxable 2,000
    half = V("sparer_pauschbetrag_joint", y) / 2
    e_a = Decimal(3000) - half - max(Decimal(0), half - 1000)
    r, k = V("abgeltungsteuer_rate", y) / 100, V("kirchensteuer_rate_be", y) / 100
    tax = cents(e_a * r / (1 + V("abgeltungsteuer_kirchensteuer_minderung_percent", y) / 100 * k))
    assert step(est, "Abgeltungsteuer for the church member (Person A)").amount == tax
    assert step(est, "Church tax on capital income").amount == cents(Decimal(str(tax)) * k)


def test_i_m5_no_land_keeps_bank_church_tax_as_final():
    est = estimate(single(2024, church_member=True, employments=[{"gross_wage": 30000}],
                          capital={"income_with_withholding": 2000, "withheld_kest": 250, "withheld_church": 20}))
    assert "taken as final" in _flag(est, "Church tax on capital income", "check").message
    assert "without 20,00 € church tax taken as final" in step(est, "Less capital taxes withheld").label


def test_i_m4_glaubensverschiedene_ehe_not_computed():
    a = {"church_member": True, "employments": [{"gross_wage": 50000, "wage_tax": 6000, "church_tax": 500}]}
    b = {"employments": [{"gross_wage": 30000, "wage_tax": 3000}]}
    est = estimate(joint(2024, a, b, land="NW"))
    assert est.church_tax == 0
    assert est.withheld == 9000                                                     # A's 500 left out
    f = _flag(est, "Church tax (glaubensverschiedene Ehe)", "steuerberater")
    assert "taken as final" in f.message and "konfessionsverschieden" not in f.message
    assert not any("konfessionsverschieden" in x.topic for x in est.flags)
    by = estimate(joint(2024, a, b, land="BY"))
    assert "der auf diesen Ehegatten entfällt" in _flag(by, "Church tax (glaubensverschiedene Ehe)").message
    # both members: computed, with the same-church assumption disclosed
    both = estimate(joint(2024, a, {**b, "church_member": True}, land="NW"))
    assert both.church_tax > 0 and any("konfessionsverschiedene Ehe" in s for s in both.simplifications)


def test_i_m4_missing_land_leaves_church_withholding_out():
    est = estimate(single(2024, church_member=True, employments=[{"gross_wage": 50000, "church_tax": 400}]))
    assert est.church_tax == 0 and est.withheld == 0


def test_i_m3_employer_subsidy_reduces_private_premiums():
    y = 2024
    emp = {"gross_wage": 80000, "private_health_employer_subsidy": 2400}
    est = estimate(single(y, employments=[emp], private_health=6000))
    assert step(est, "less the employer's tax-free subsidy").amount == 3600
    assert step(est, "Basic health and care insurance").label.startswith("Basic health and care insurance 3.600,00 €")
    none = estimate(single(y, employments=[{"gross_wage": 80000}], private_health=6000))
    assert "Lohnsteuerbescheinigung Nr. 24" in _flag(none, "Private health insurance", "check").message
    over = estimate(single(y, employments=[{**emp, "private_health_employer_subsidy": 7000}], private_health=6000))
    assert step(over, "less the employer's tax-free subsidy").amount == 0


def test_i_m6_carry_back_flag_quotes_the_law():
    est = estimate(single(2024, businesses=[{"receipts": 1000, "expenses": 5000}]))
    f = _flag(est, "Loss carry-back", "check")
    for text in ("vorrangig vor Sonderausgaben, außergewöhnlichen Belastungen und sonstigen Abzugsbeträgen",
                 "insgesamt abzusehen", "without any benefit"):
        assert text in f.message
    assert "§ 10d Abs. 1 Satz 1 und 6" in f.basis


def test_i_filing_duty_flags():
    topic = "Filing is likely mandatory"
    y = 2024
    plain = estimate(single(y, employments=[{"gross_wage": 40000, "tax_class": 1}]))
    assert not any(f.topic == topic for f in plain.flags)
    limit = V("veranlagung_trigger_nebeneinkuenfte_46_2_nr1", y)
    small = estimate(single(y, employments=[{"gross_wage": 40000}],
                            businesses=[{"receipts": float(limit), "expenses": 0}]))
    assert not any(f.topic == topic for f in small.flags)                         # not "more than" the limit
    side = estimate(single(y, employments=[{"gross_wage": 40000}],
                           businesses=[{"receipts": float(limit) + 1, "expenses": 0}]))
    assert "(Nr. 1)" in _flag(side, topic, "info").message
    benefits = estimate(single(y, employments=[{"gross_wage": 40000}], wage_replacement={"alg1": 500}))
    assert "Progressionsvorbehalt" in _flag(benefits, topic).message
    six = estimate(single(y, employments=[{"gross_wage": 40000, "tax_class": 1}, {"gross_wage": 5000, "tax_class": 6}]))
    assert "(Nr. 2)" in _flag(six, topic).message
    five = estimate(joint(y, {"employments": [{"gross_wage": 60000, "tax_class": 3}]},
                          {"employments": [{"gross_wage": 20000, "tax_class": 5}]}))
    assert "(Nr. 3a)" in _flag(five, topic).message
    one_earner = estimate(joint(y, {"employments": [{"gross_wage": 60000, "tax_class": 5}]}, {}))
    assert not any(f.topic == topic for f in one_earner.flags)                    # Nr. 3a needs both wages
    no_wages = estimate(single(y, businesses=[{"receipts": 20000, "expenses": 0}]))
    assert not any(f.topic == topic for f in no_wages.flags)                      # § 46 is for employees


def test_i_disability_marks_and_travel_allowance():
    y = 2024
    base = {"employments": [{"gross_wage": 40000}]}
    # Merkzeichen H without a GdB: 7,400 € Pauschbetrag and the higher travel allowance inside § 33
    h = estimate(single(y, disability_marks=["H"], **base))
    assert step(h, "hilflos, blind or taubblind").amount == float(V("behinderten_pauschbetrag_hilflos_blind", y))
    high = float(V("fahrtkosten_pauschale_behinderung_ag_bl_h", y))
    assert step(h, "Fahrtkostenpauschale (Merkzeichen H)").amount == high
    zb_step = step(h, "Außergewöhnliche Belastungen")
    assert "incl. Fahrtkostenpauschale" in zb_step.label and zb_step.amount < high   # minus zumutbare Belastung
    # Bl with GdB 100: the blind amount instead of (not on top of) the GdB amount
    bl = estimate(single(y, disability_degree=100, disability_marks=["Bl"], **base))
    assert not any("Behinderten-Pauschbetrag (GdB" in s.label for s in bl.steps)
    basic = float(V("fahrtkosten_pauschale_behinderung_basic", y))
    gdb_min = int(V("fahrtkosten_pauschale_behinderung_gdb_min", y))
    gdb_g = int(V("fahrtkosten_pauschale_behinderung_gdb_min_with_g", y))
    assert step(estimate(single(y, disability_degree=gdb_min, **base)), "Fahrtkostenpauschale").amount == basic
    with_g = estimate(single(y, disability_degree=gdb_g, disability_marks=["G"], **base))
    assert step(with_g, "Fahrtkostenpauschale (GdB").amount == basic
    without_g = estimate(single(y, disability_degree=gdb_g, **base))
    assert not any("Fahrtkostenpauschale" in s.label for s in without_g.steps)


def test_i_compare_filing_says_the_split_needs_a_joint_application():
    c = compare_filing(joint(2024, {"employments": [{"gross_wage": 50000}]}, {"employments": [{"gross_wage": 20000}]},
                             special={"donations": 1000}))
    text = " ".join(c["separate"][0].simplifications)
    assert "übereinstimmenden Antrag" in text and "spouse who bore them" in text


def test_i_m4_guenstigerpruefung_keeps_member_church_withholding_final():
    a = {"church_member": True, "employments": [{"gross_wage": 9000}],
         "capital": {"income_with_withholding": 3000, "withheld_kest": 250, "withheld_church": 20,
                     "guenstigerpruefung": True}}
    est = estimate(joint(2024, a, {"employments": [{"gross_wage": 9000}]}, land="NW"))
    assert est.income["capital_personal"] > 0                                     # personal rate chosen
    credit = step(est, "Credit of capital taxes withheld")
    assert credit.amount == -250 and "without 20,00 € church tax taken as final" in credit.label


def _glaubensverschieden(**cap_a):
    emp = {"tax_class": 4, "gross_wage": 50000, "wage_tax": 7500, "pension_employer": 4650,
           "pension_employee": 4650, "health_employee": 4000, "care_employee": 900, "unemployment_employee": 650}
    a = {"church_member": True, "employments": [{**emp, "church_tax": 600}]}
    if cap_a:
        a["capital"] = cap_a
    return joint(2024, a, {"employments": [emp]}, land="BY")


def test_i_compare_filing_with_one_church_member_leaves_church_tax_out_of_both_totals():
    c = compare_filing(_glaubensverschieden())
    j, (sa, sb) = c["joint"], c["separate"]
    # the joint church tax is left to the Finanzamt; A's separate estimate computes it
    assert not j.church_computed and j.church_tax == 0
    assert sa.church_computed and sa.church_tax > 0 and sb.church_tax == 0
    assert c["church_excluded"]

    def no_church(e):
        return Decimal(str(e.income_tax)) + Decimal(str(e.soli)) + Decimal(str(e.capital_tax))
    joint_total, sep_total = no_church(j), no_church(sa) + no_church(sb)
    # separate is lower once A's church tax no longer counts on one side only
    assert sep_total < joint_total < sep_total + Decimal(str(sa.church_tax))
    assert c["better"] == "separate"
    assert c["difference"] == pytest.approx(float(joint_total - sep_total))
    md = render_markdown(j, c)
    assert "| Church tax | not computed | " in md
    assert "Separate assessment gives the lower total tax without church tax" in md
    assert "Church tax is left out of both totals" in md


def test_i_compare_filing_keeps_church_tax_when_both_are_members():
    emp = {"gross_wage": 50000, "church_tax": 300}
    c = compare_filing(joint(2024, {"church_member": True, "employments": [emp]},
                             {"church_member": True, "employments": [emp]}, land="BY"))
    assert c["joint"].church_computed and c["joint"].church_tax > 0 and not c["church_excluded"]
    assert "without church tax" not in render_markdown(c["joint"], c)


def test_i_guenstigerpruefung_with_one_church_member_compares_without_church_tax():
    """Personal rate: the member's bank church tax stays final; flat rate: it is computed. Both sides drop it, so
    the comparison does not move with what the bank withheld as church tax."""
    labels = []
    for church in (0, 56):
        est = estimate(_glaubensverschieden(income_with_withholding=3000, withheld_kest=700, withheld_soli=38.5,
                                            withheld_church=church, guenstigerpruefung=True))
        labels.append(step(est, "Günstigerprüfung for capital income").label)
    assert labels[0] == labels[1]
    assert "church tax left out of both totals" in labels[0]
    plain = estimate(joint(2024, {"employments": [{"gross_wage": 9000}],
                                  "capital": {"income_with_withholding": 3000, "withheld_kest": 700,
                                              "guenstigerpruefung": True}},
                           {"employments": [{"gross_wage": 9000}]}, land="BY"))
    assert "left out" not in step(plain, "Günstigerprüfung for capital income").label


def test_employment_loss_flag_names_the_carry_back_before_the_carry_forward():
    from steuerkit.advise.advisor import SYSTEM_TEMPLATE

    est = estimate(single(2023, employments=[{"gross_wage": 6000}], work_expenses={"training": 15000}))
    msg = _flag(est, "Employment loss").message
    assert "carried back to the previous years first" in msg and "waive the carry-back" in msg
    assert msg.index("carried back") < msg.index("carried forward")
    assert "-> loss carried forward ->" not in SYSTEM_TEMPLATE and "carried back first" in SYSTEM_TEMPLATE


def test_i_compare_filing_with_one_member_and_guenstigerpruefung_ignores_the_bank_church_tax():
    def ret(church):
        a = {"church_member": True, "employments": [{"gross_wage": 9000}],
             "capital": {"income_with_withholding": 3000, "withheld_kest": 700, "withheld_soli": 38.5,
                         "withheld_church": church, "guenstigerpruefung": True}}
        return joint(2024, a, {"employments": [{"gross_wage": 9000}]}, land="NW")
    c0, c56 = compare_filing(ret(0)), compare_filing(ret(56))
    assert c0["joint"].income["capital_personal"] > 0 and c0["church_excluded"]          # personal rate chosen
    assert (c0["better"], c0["difference"]) == (c56["better"], c56["difference"])
